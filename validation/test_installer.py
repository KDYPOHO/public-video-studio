import importlib.util
import hashlib
import io
import zipfile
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
