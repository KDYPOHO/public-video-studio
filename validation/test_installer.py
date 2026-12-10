import importlib.util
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
