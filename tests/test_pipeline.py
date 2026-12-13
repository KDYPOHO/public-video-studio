import threading
import zipfile

import pytest

from studio import media
from studio.pipeline import Jobs, export_bundle
from studio.store import ProjectStore, digest


def test_srt_fallback_produces_review_bundle_but_never_release_without_ai(tmp_path, monkeypatch):
    # Model availability is an external boundary; every store/render/export is real.
    from studio import adapters

    monkeypatch.setattr(adapters, "installation", lambda: {"asr": {"ready": False}, "llm": {"ready": False}})
    store = ProjectStore(tmp_path)
    p = store.create("SRT 검수 경로")
    base = store.path(p["id"]) / "originals"
    source = base / "source.mp4"
    media.run(
        [
            media.ffmpeg(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=navy:s=640x360:r=25:d=1.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1.5",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-shortest",
            source,
        ]
    )
    (base / "source.srt").write_text("1\n00:00:00,100 --> 00:00:01,400\n안내입니다.\n", encoding="utf-8")
    (base / "official.txt").write_text("안내입니다. 가상 시험 자료입니다.", encoding="utf-8")
    for index, (name, kind) in enumerate(
        [("source.mp4", "video"), ("source.srt", "subtitle"), ("official.txt", "document")]
    ):
        path = base / name
        p["assets"].append(
            {
                "id": str(index),
                "name": name,
                "stored_name": name,
                "kind": kind,
                "sha256": digest(path),
                "size": path.stat().st_size,
                "rights": True,
                "official": kind == "document",
                "source": "직접 만든 시험 자료",
            }
        )
    store.save(p)
    original_hash = digest(source)
    Jobs(store).process(p["id"], threading.Event())
    result = store.get(p["id"])
    assert result["status"] == "reviewed"
    assert result["review"]["ai_reviewed"] is False
    assert result["review"]["release_allowed"] is False
    assert digest(source) == original_hash
    archive = export_bundle(store, p["id"], "review")
    with zipfile.ZipFile(archive) as z:
        assert {
            "landscape.mp4",
            "portrait.mp4",
            "landscape.srt",
            "portrait.srt",
            "cover.png",
            "sources.csv",
            "review-report.json",
            "편집파일/project.fcpxml",
            "편집파일/premiere-resolve.xml",
            "편집파일/cuts.edl",
        } <= set(z.namelist())
        assert "originals" not in z.read("편집파일/project.fcpxml").decode("utf-8")
        assert "검수용" in z.read("READ-ME.txt").decode("utf-8")
        assert "originals" not in "\n".join(z.namelist())
    with pytest.raises(ValueError, match="차단"):
        export_bundle(store, p["id"], "release")
