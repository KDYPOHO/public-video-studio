import hashlib
import json

import pytest

from maintenance import vc_runtime as vc


def test_corrupt_local_runtime_is_repaired_before_deploy_without_global_install(tmp_path, monkeypatch):
    payload = b"owned DLL fixture"
    digest = hashlib.sha256(payload).hexdigest()
    (tmp_path / "maintenance").mkdir()
    lock = {"files": {"msvcp140.dll": digest}, "licenses": {"license.rtf": digest}}
    (tmp_path / "maintenance/vc-runtime.json").write_text(json.dumps(lock))
    vendor = tmp_path / "runtime/vc"
    vendor.mkdir(parents=True)
    (vendor / "msvcp140.dll").write_bytes(b"corrupt")
    calls = []
    def prepare(root, metadata):
        calls.append(root)
        for name in [*metadata["files"], *metadata["licenses"]]:
            (root / "runtime/vc" / name).write_bytes(payload)
    monkeypatch.setattr(vc, "prepare", prepare)
    folders = [tmp_path / "runtime/whisper/Release", tmp_path / "runtime/llama"]
    for folder in folders:
        folder.mkdir(parents=True)
        (folder / "tool.exe").write_bytes(b"owned fixture")
    vc.ensure(tmp_path)
    for folder in folders:
        assert (folder / "msvcp140.dll").read_bytes() == payload
    vc.ensure(tmp_path)
    assert calls == [tmp_path]  # Verified cache must work offline.
    (folders[0] / "msvcp140.dll").write_bytes(b"corrupt cached destination")
    vc.ensure(tmp_path)
    assert (folders[0] / "msvcp140.dll").read_bytes() == payload
    assert calls == [tmp_path]
    assert not list(tmp_path.rglob("*.part"))


def test_failed_preparation_never_copies_unverified_dll_to_executable(tmp_path, monkeypatch):
    (tmp_path / "maintenance").mkdir()
    (tmp_path / "maintenance/vc-runtime.json").write_text(json.dumps({
        "files": {"msvcp140.dll": "0" * 64}, "licenses": {}}))
    folder = tmp_path / "runtime/llama"
    folder.mkdir(parents=True)
    (folder / "llama-server.exe").write_bytes(b"owned fixture")
    def bad_prepare(root, lock):
        source = root / "runtime/vc"
        source.mkdir()
        (source / "msvcp140.dll").write_bytes(b"invalid download")
    monkeypatch.setattr(vc, "prepare", bad_prepare)
    with pytest.raises(ValueError, match="checksum"):
        vc.ensure(tmp_path)
    assert not (folder / "msvcp140.dll").exists()


def test_cabinet_slice_must_match_pinned_size_and_header():
    with pytest.raises(ValueError, match="cabinet"):
        vc.cabinet(b"untrusted data", 0, 14)
