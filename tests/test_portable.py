import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from maintenance import portable_start as start
from maintenance.build_portable import unpack_wheel
from maintenance.make_test_video import prepare_example


def test_ffmpeg_first_run_reads_only_pinned_member_and_reuses_verified_file(tmp_path, monkeypatch):
    payload = b'owned test executable'
    wheel = tmp_path / 'runtime/downloads/fixture.whl'
    wheel.parent.mkdir(parents=True)
    with zipfile.ZipFile(wheel, 'w') as z:
        z.writestr('binaries/ffmpeg.exe', payload)
        z.writestr('../escape.txt', 'must not extract')
    metadata = {'filename': wheel.name, 'url': 'https://example.invalid/fixture.whl',
                'sha256': hashlib.sha256(wheel.read_bytes()).hexdigest(),
                'member': 'binaries/ffmpeg.exe', 'binary_sha256': hashlib.sha256(payload).hexdigest()}
    (tmp_path / 'maintenance').mkdir()
    (tmp_path / 'maintenance/ffmpeg-runtime.json').write_text(json.dumps(metadata))
    requested = []
    monkeypatch.setattr(start.installer, 'download', lambda *args: requested.append(args))
    monkeypatch.setenv('IMAGEIO_FFMPEG_EXE', '')
    start.ensure_ffmpeg(tmp_path)
    assert (tmp_path / 'runtime/ffmpeg/ffmpeg.exe').read_bytes() == payload
    assert not (tmp_path / 'escape.txt').exists()
    start.ensure_ffmpeg(tmp_path)
    assert len(requested) == 1  # Second launch works without network.


@pytest.mark.parametrize('member', ['../outside.txt', '/absolute.txt', 'evil.data/scripts/unreviewed.exe'])
def test_wheel_unpack_rejects_escape_and_unreviewed_data(tmp_path, member):
    wheel = tmp_path / 'bad.whl'
    with zipfile.ZipFile(wheel, 'w') as z:
        z.writestr(member, b'bad')
    with pytest.raises(ValueError):
        unpack_wheel(wheel, tmp_path / 'vendor')


def test_wheel_vendor_retains_license_but_defers_ffmpeg_binary(tmp_path):
    wheel = tmp_path / 'example.whl'
    with zipfile.ZipFile(wheel, 'w') as z:
        z.writestr('package/__init__.py', '# own fixture')
        z.writestr('package.dist-info/licenses/LICENSE', 'own license fixture')
        z.writestr('imageio_ffmpeg/binaries/ffmpeg-win.exe', 'not redistributed')
    unpack_wheel(wheel, tmp_path / 'vendor')
    assert (tmp_path / 'vendor/package.dist-info/licenses/LICENSE').is_file()
    assert not (tmp_path / 'vendor/imageio_ffmpeg/binaries/ffmpeg-win.exe').exists()


@pytest.mark.parametrize('record', [{'port': 80, 'nonce': 'a' * 48}, {'port': 8765, 'nonce': '../x'}, {}])
def test_invalid_instance_record_never_becomes_network_target(tmp_path, monkeypatch, record):
    (tmp_path / '.cache').mkdir()
    (tmp_path / '.cache/portable-instance.json').write_text(json.dumps(record))
    monkeypatch.setattr(start.urllib.request, 'build_opener', lambda *args: pytest.fail('Invalid instance must not connect'))
    assert start.existing_instance(tmp_path) is None


def test_portable_socket_is_loopback_and_can_avoid_occupied_port():
    first, port1 = start.server_socket()
    try:
        second, port2 = start.server_socket()
        try:
            assert first.getsockname()[0] == second.getsockname()[0] == '127.0.0.1'
            assert port1 != port2
        finally:
            second.close()
    finally:
        first.close()


def test_example_preserves_existing_folder_and_rejects_outside_private(tmp_path):
    folder = tmp_path / 'private/existing'
    folder.mkdir(parents=True)
    (folder / 'source.txt').write_text('keep')
    with pytest.raises(ValueError, match='이미'):
        prepare_example(folder, root=tmp_path)
    assert (folder / 'source.txt').read_text() == 'keep'
    with pytest.raises(ValueError, match='private'):
        prepare_example(tmp_path / 'outside', root=tmp_path)
    assert not (tmp_path / 'outside').exists()


def test_own_instance_lock_blocks_second_launch_then_releases(tmp_path):
    with start.instance_lock(tmp_path):
        with pytest.raises(RuntimeError, match='이미'):
            with start.instance_lock(tmp_path):
                pass
    with start.instance_lock(tmp_path):
        assert Path(tmp_path / '.cache/portable.lock').is_file()
