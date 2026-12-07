"""Read native shape data from source-less FLS fixtures exported through the CLI."""
import json
from pathlib import Path
import struct
import subprocess
import sys

import pytest

import core
from fh6_livery_workbench.container_codec import inspect_livery, unwrap_container
from fh6_livery_workbench.header_codec import HeaderMetadata, build_header


@pytest.fixture
def export_project(tmp_path):
    profile = tmp_path / 'profile.json'
    core.dump({'workbenchSource': str(core.ROOT / 'vendor/workbench-src')}, profile)
    seed = tmp_path / 'header'
    seed.write_bytes(build_header(HeaderMetadata(
        name='Synthetic', creator_name='Test', creator_tag=b'SIMTEST1',
        car_id=3839, type_value=1, year=2026, month=1, day=1)))

    def export(doc, label, *, error=None):
        source = tmp_path / (label + '.3so')
        output = tmp_path / label
        core.save(doc, source)
        result = subprocess.run([
            sys.executable, str(core.ROOT / 'scripts/native.py'), '--profile', str(profile),
            'export', '--input', str(source), '--seed-header', str(seed), '--output', str(output),
        ], capture_output=True, text=True, encoding='utf-8', errors='replace')
        assert core.load(source) == doc
        if error is not None:
            assert result.returncode != 0 and error in result.stderr
            assert not output.exists()
            return
        assert result.returncode == 0, result.stderr
        receipt = json.loads((output / 'export-receipt.json').read_text(encoding='utf-8'))
        data = (Path(receipt['ready']) / 'C_livery').read_bytes()
        raw = unwrap_container(data)
        start = inspect_livery(data).gyvl_offset
        length = struct.unpack_from('<I', raw, start - 4)[0]
        return raw[start:start + length]

    return export


def test_fls_leaf_alpha_matches_legacy_native_records(export_project):
    doc = core.blank(3839, 'Alpha fixture')
    shapes = doc['root']['children'][3]['children']
    for i, alpha in enumerate([0, 1, 64, 128, 254, 255]):
        shapes.append(core.shape(101, core.tf(x=i), [37, 89, 151 + i, alpha]))
    geometry = export_project(doc, 'legacy')
    for shape in shapes:
        assert geometry.count(bytes(shape['color'])) == 1
    doc['version'] = 4
    for shape in shapes:
        # Match the rounded float representation seen in FLS project JSON.
        shape['opacity'] = struct.unpack('<f', struct.pack('<f', shape['color'][3] / 255))[0]
    assert export_project(doc, 'roundtrip') == geometry


@pytest.mark.parametrize(('field', 'value', 'on_group', 'error'), [
    ('opacity', 0.25, False, 'Leaf opacity differs'),
    ('opacity', 0.501, False, 'Leaf opacity differs'),
    ('opacity', 0.5, True, 'Group opacity'),
    ('mask', True, False, 'Masks need'),
    ('mask', True, True, 'Masks need'),
])
def test_independent_opacity_and_masks_still_require_supported_export(
        export_project, field, value, on_group, error):
    doc = core.blank(3839, 'Unsupported fixture')
    shape = core.shape(101, core.tf(), [37, 89, 151, 128])
    group = core.group([shape], 'Group')
    doc['root']['children'][3]['children'] = [group]
    node = group if on_group else shape
    node[field] = value
    export_project(doc, 'rejected', error=error)
