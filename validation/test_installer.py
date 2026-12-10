import importlib.util
import hashlib
import io
import zipfile
from urllib.error import HTTPError
from pathlib import Path

import pytest


def installer():
    spec = importlib.util.spec_from_file_location('ai_installer', Path(__file__).parents[1] / 'maintenance' / 'install_local_ai.py')
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_wrong_checksum_never_counts_as_installed(tmp_path):
    module = installer()
    file = tmp_path / 'model.bin'
    file.write_bytes(b'corrupted model')
    with pytest.raises(ValueError, match='checksum'):
        module.verify_sha256(file, '0' * 64)


def test_archive_cannot_write_outside_runtime_folder(tmp_path):
    module = installer()
    archive = tmp_path / 'bad.zip'
    with zipfile.ZipFile(archive, 'w') as out:
        out.writestr('../escaped.exe', b'bad')
    with pytest.raises(ValueError, match='archive'):
        module.extract_safe(archive, tmp_path / 'runtime')
    assert not (tmp_path / 'escaped.exe').exists()


def test_valid_runtime_archive_extracts_and_keeps_nested_files(tmp_path):
    module = installer()
    archive = tmp_path / 'good.zip'
    with zipfile.ZipFile(archive, 'w') as out:
        out.writestr('Release/whisper-cli.exe', b'example executable')
    module.extract_safe(archive, tmp_path / 'runtime')
    assert (tmp_path / 'runtime/Release/whisper-cli.exe').read_bytes() == b'example executable'


def test_ocr_setup_uses_pinned_data_without_unauthenticated_github_api(tmp_path, monkeypatch):
    module = installer()
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    payload = b'owned language-data test fixture'
    records = {language: {'sha256': hashlib.sha256(payload).hexdigest(), 'size': len(payload)}
               for language in ('kor', 'eng')}
    monkeypatch.setattr(module, 'OCR_FILES', records, raising=False)
    requested = []

    def open_data(request, timeout):
        requested.append(request.full_url)
        assert request.full_url.startswith('https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/')
        return io.BytesIO(payload)

    monkeypatch.setattr(module.urllib.request, 'urlopen', open_data)
    result = module.install_ocr()
    assert len(requested) == 2
    assert [item['name'] for item in result] == ['kor.traineddata', 'eng.traineddata']
    assert (tmp_path / 'models/tessdata/kor.traineddata').read_bytes() == payload
    assert (tmp_path / 'runtime/ocr-languages.json').is_file()


class DownloadResponse(io.BytesIO):
    def __init__(self, body, status=200):
        super().__init__(body)
        self.status = status
        self.headers = {'Content-Length': str(len(body))}


def test_completed_partial_is_verified_and_promoted_without_network(tmp_path, monkeypatch):
    module = installer()
    target = tmp_path / 'model.bin'
    partial = tmp_path / 'model.bin.part'
    payload = b'complete verified model'
    partial.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(module.urllib.request, 'urlopen',
                        lambda *a, **k: pytest.fail('Complete checked partial must work offline'))
    assert module.download('https://example.test/model', target, digest) == digest
    assert target.read_bytes() == payload
    assert not partial.exists()


def test_invalid_partial_416_restarts_without_range_and_keeps_original(tmp_path, monkeypatch):
    module = installer()
    target = tmp_path / 'model.bin'
    stale = b'oversized stale partial model'
    (tmp_path / 'model.bin.part').write_bytes(stale)
    payload = b'correct model'
    ranges = []

    def response(request, timeout):
        ranges.append(request.get_header('Range'))
        if len(ranges) == 1:
            raise HTTPError(request.full_url, 416, 'Range Not Satisfiable', {}, None)
        return DownloadResponse(payload)

    monkeypatch.setattr(module.urllib.request, 'urlopen', response)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    module.download('https://example.test/model', target, hashlib.sha256(payload).hexdigest())
    assert ranges == [f'bytes={len(stale)}-', None]
    assert target.read_bytes() == payload
    assert [p.read_bytes() for p in tmp_path.glob('model.bin.part.invalid-*')] == [stale]


def test_checksum_failure_retries_fresh_and_preserves_invalid_download(tmp_path, monkeypatch):
    module = installer()
    target = tmp_path / 'model.bin'
    payload = b'valid model'
    bad = b'wrong model'
    ranges = []

    def response(request, timeout):
        ranges.append(request.get_header('Range'))
        return DownloadResponse(bad if len(ranges) == 1 else payload)

    monkeypatch.setattr(module.urllib.request, 'urlopen', response)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    module.download('https://example.test/model', target, hashlib.sha256(payload).hexdigest(), len(payload))
    assert ranges == [None, None]
    assert target.read_bytes() == payload
    assert [p.read_bytes() for p in tmp_path.glob('model.bin.part.invalid-*')] == [bad]


def test_repeated_bad_downloads_stop_after_four_attempts_and_keep_files(tmp_path, monkeypatch):
    module = installer()
    target = tmp_path / 'model.bin'
    original = b'old original'
    target.write_bytes(original)
    requests = []

    def response(request, timeout):
        requests.append(request.get_header('Range'))
        return DownloadResponse(b'bad')

    monkeypatch.setattr(module.urllib.request, 'urlopen', response)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    with pytest.raises(ValueError, match='checksum'):
        module.download('https://example.test/model', target, '0' * 64)
    assert requests == [None] * 4
    assert not target.exists()
    assert [p.read_bytes() for p in tmp_path.glob('model.bin.invalid-*')] == [original]
    assert len(list(tmp_path.glob('model.bin.part.invalid-*'))) == 4


def test_incomplete_valid_prefix_still_resumes_with_range(tmp_path, monkeypatch):
    module = installer()
    target = tmp_path / 'model.bin'
    payload = b'complete model'
    (tmp_path / 'model.bin.part').write_bytes(payload[:5])
    ranges = []

    def response(request, timeout):
        ranges.append(request.get_header('Range'))
        return DownloadResponse(payload[5:], 206)

    monkeypatch.setattr(module.urllib.request, 'urlopen', response)
    module.download('https://example.test/model', target, hashlib.sha256(payload).hexdigest(), len(payload))
    assert ranges == ['bytes=5-']
    assert target.read_bytes() == payload


def test_repeated_416_is_bounded_and_preserves_rejected_partial(tmp_path, monkeypatch):
    module = installer()
    target = tmp_path / 'model.bin'
    (tmp_path / 'model.bin.part').write_bytes(b'stale')
    ranges = []

    def response(request, timeout):
        ranges.append(request.get_header('Range'))
        raise HTTPError(request.full_url, 416, 'Range Not Satisfiable', {}, None)

    monkeypatch.setattr(module.urllib.request, 'urlopen', response)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    with pytest.raises(HTTPError) as caught:
        module.download('https://example.test/model', target, '0' * 64)
    assert caught.value.code == 416
    assert ranges == ['bytes=5-', None, None, None]
    assert not target.exists()
    assert [p.read_bytes() for p in tmp_path.glob('model.bin.part.invalid-*')] == [b'stale']


def test_network_failure_preserves_resumable_prefix(tmp_path, monkeypatch):
    module = installer()
    partial = tmp_path / 'model.bin.part'
    partial.write_bytes(b'prefix')
    calls = []

    def response(request, timeout):
        calls.append(request.get_header('Range'))
        raise TimeoutError('offline')

    monkeypatch.setattr(module.urllib.request, 'urlopen', response)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    with pytest.raises(TimeoutError):
        module.download('https://example.test/model', tmp_path / 'model.bin', '0' * 64)
    assert calls == ['bytes=6-'] * 4
    assert partial.read_bytes() == b'prefix'
    assert not list(tmp_path.glob('*.invalid-*'))
