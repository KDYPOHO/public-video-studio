import importlib
import json
import threading
import time

import pytest


def module(name):
    assert importlib.util.find_spec("studio") is not None, "studio package must exist"
    assert importlib.util.find_spec(f"studio.{name}") is not None, f"{name} feature must exist"
    return importlib.import_module(f"studio.{name}")


def test_subtitles_keep_dates_amounts_exceptions_and_readable_timing():
    s = module("subtitles")
    text = "신청은 2026년 12월 31일까지이며 지원금은 30만 원입니다. 단, 이미 지원받은 분은 제외됩니다."
    cues = s.make_cues([{"start": 0, "end": 12, "text": text}], 12)
    assert "".join(c["text"].replace("\n", " ").replace(" ", "") for c in cues) == text.replace(" ", "")
    assert any("30만 원" in c["text"] for c in cues)
    assert all(len(c["text"].splitlines()) <= 2 for c in cues)
    assert all(c["end"] <= 12 and c["start"] < c["end"] for c in cues)
    assert all(a["end"] <= b["start"] for a, b in zip(cues, cues[1:]))
    assert "추정" in " ".join(i["message"] for i in s.validate(cues, 12))


def test_caption_validation_reports_overlap_speed_boundary():
    s = module("subtitles")
    issues = s.validate([{"start": 0, "end": 1, "text": "가" * 30}, {"start": 0.5, "end": 4, "text": "자막"}], 3)
    codes = {i["code"] for i in issues}
    assert {"caption_overlap", "caption_speed", "caption_boundary"} <= codes


def test_time_mapping_preserves_conditions_and_removes_only_unspoken_silence():
    s = module("subtitles")
    cues = [{"start": 0, "end": 2, "text": "아닙니다. 정정합니다."}, {"start": 7, "end": 10, "text": "단, 예외입니다."}]
    segments = s.conservative_segments(10, cues, [(2, 7)], [])
    assert segments == [{"start": 0, "end": 2.4}, {"start": 6.6, "end": 10}]
    mapped = s.remap_cues(cues, segments)
    assert mapped[1]["start"] == pytest.approx(2.8)
    assert mapped[1]["text"] == "단, 예외입니다."
    assert s.conservative_segments(10, cues, [(0, 8)], []) == [{"start": 0, "end": 10}]


def test_only_identical_adjacent_complete_sentences_are_duplicate_cuts():
    s = module("subtitles")
    assert hasattr(s, "duplicate_cuts"), "Conservative duplicate detection is required"
    raw = [
        {"start": 0, "end": 2, "text": "안전한 하루 보내세요."},
        {"start": 2.2, "end": 4.2, "text": "안전한 하루 보내세요."},
        {"start": 5, "end": 7, "text": "다음 안내를 시작합니다."},
    ]
    assert s.duplicate_cuts(raw) == [
        {"start": 2.2, "end": 4.2, "reason": "연속 완전 동일 문장", "text": "안전한 하루 보내세요."}
    ]
    raw[2]["text"] = "아닙니다. 정정합니다."
    assert s.duplicate_cuts(raw) == []
    raw[2]["text"] = "단, 예외가 있습니다."
    assert s.duplicate_cuts(raw) == []


def test_official_date_conflict_blocks_release_and_cannot_be_checked_away():
    r = module("review")
    cues = [{"start": 2, "end": 5, "text": "마감은 12월 31일입니다."}]
    assets = [{"kind": "video", "rights": True}, {"kind": "document", "rights": True, "official": True}]
    report = r.rule_review(cues, "마감은 12월 30일입니다.", assets, 6, ai_reviewed=True)
    assert not report["release_allowed"]
    assert any(i["code"] == "fact_unverified" and i["time"] == 2 for i in report["issues"])
    report["acknowledged"] = True
    assert not r.release_allowed(report)


def test_missing_ai_or_rights_always_blocks_release():
    r = module("review")
    report = r.rule_review([], "", [{"kind": "video", "rights": False}], 1, ai_reviewed=False)
    assert {"ai_unreviewed", "rights_missing"} <= {i["code"] for i in report["issues"]}
    assert not r.release_allowed(report)


def test_partial_date_range_end_is_still_checked():
    r = module("review")
    cues = [{"start": 0, "end": 3, "text": "12월 10일부터 21일까지 신청합니다."}]
    report = r.rule_review(cues, "12월 10일부터 20일까지 신청합니다.", [], 3, ai_reviewed=True)
    assert any(i["code"] == "fact_unverified" and "21일" in i["message"] for i in report["issues"])


def test_ai_recheck_evidence_requires_exact_official_and_audio_support():
    r = module("review")
    assert hasattr(r, "exact_recheck_evidence"), "Evidence-based independent recheck must exist"
    issue = {"message": "공식문서에 없는 '추가 접수가 불가능합니다.'가 포함되었습니다.", "evidence": ""}
    text = "정원이 마감되면 추가 접수가 불가능합니다."
    assert r.exact_recheck_evidence([issue], text, text, text) == ["추가 접수가 불가능합니다."]
    assert r.exact_recheck_evidence([issue], text, text, "추가 접수가 가능합니다.") == []
    assert r.exact_recheck_evidence([issue], "", text, text) == []


def test_store_rejects_traversal_and_restores_interrupted_job(tmp_path):
    s = module("store")
    store = s.ProjectStore(tmp_path)
    p = store.create("검증")
    with pytest.raises(ValueError):
        store.path("../escape")
    with pytest.raises(ValueError):
        store.artifact(p["id"], "../manifest.json")
    p["status"] = "running"
    store.save(p)
    (store.path(p["id"]) / "originals" / "source.mp4").write_bytes(b"original")
    (store.path(p["id"]) / "cache" / "confirmed.json").write_text("{}")
    (store.path(p["id"]) / "work" / "partial.mp4").write_bytes(b"partial")
    store.restore()
    assert store.get(p["id"])["status"] == "interrupted"
    assert (store.path(p["id"]) / "originals" / "source.mp4").read_bytes() == b"original"
    assert (store.path(p["id"]) / "cache" / "confirmed.json").exists()
    assert not (store.path(p["id"]) / "work" / "partial.mp4").exists()
    assert json.loads((store.path(p["id"]) / "manifest.json").read_text(encoding="utf-8"))["title"] == "검증"


def test_cancellation_terminates_actual_child_process():
    m = module("media")
    import sys

    cancel = threading.Event()
    timer = threading.Timer(0.3, cancel.set)
    timer.start()
    before = time.monotonic()
    with pytest.raises(m.Cancelled):
        m.run([sys.executable, "-c", "import time; time.sleep(30)"], cancel)
    timer.cancel()
    assert time.monotonic() - before < 5


def test_documents_reject_empty_and_zip_bombs(tmp_path):
    d = module("documents")
    p = tmp_path / "empty.txt"
    p.write_text("  ", encoding="utf-8")
    with pytest.raises(ValueError, match="비어"):
        d.read_document(p)
    p.write_text("공식자료: 2026년 12월 31일", encoding="utf-8")
    assert "12월 31일" in d.read_document(p)
    import zipfile

    archive = tmp_path / "expanded.docx"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b" " * (61 * 1024 * 1024))
    with pytest.raises(ValueError, match="과대한"):
        d.read_document(archive)


def test_srt_parse_roundtrip_keeps_milliseconds():
    s = module("subtitles")
    cues = s.parse_srt("1\n00:00:01,234 --> 00:00:03,567\n안내입니다.\n")
    assert cues[0]["start"] == 1.234
    assert s.parse_srt(s.to_srt(cues))[0]["end"] == 3.567


def test_asr_full_json_reads_word_offsets():
    a = module("adapters")
    raw = {
        "transcription": [
            {
                "offsets": {"from": 0, "to": 2000},
                "text": " 안녕하세요.",
                "tokens": [
                    {"text": " 안녕", "offsets": {"from": 100, "to": 700}},
                    {"text": "하세요.", "offsets": {"from": 700, "to": 1900}},
                ],
            }
        ]
    }
    result = a.parse_whisper(raw)
    assert result[0]["words"][0]["start"] == 0.1
    assert result[0]["text"] == "안녕하세요."


def test_zero_duration_korean_subword_stays_in_word_alignment():
    a = module("adapters")
    raw = {
        "transcription": [
            {
                "offsets": {"from": 0, "to": 2000},
                "text": " 영상은 안내입니다.",
                "tokens": [
                    {"text": " 영상", "offsets": {"from": 100, "to": 100}},
                    {"text": "은", "offsets": {"from": 100, "to": 500}},
                    {"text": " 안내", "offsets": {"from": 600, "to": 1200}},
                    {"text": "입니다.", "offsets": {"from": 1200, "to": 1900}},
                ],
            }
        ]
    }
    result = a.parse_whisper(raw)
    assert result[0]["words"][0]["text"].strip() == "영상은"
    cues = module("subtitles").make_cues(result, 2)
    assert cues[0]["timing"] == "word"


def test_ocr_low_confidence_facts_are_not_accepted_as_evidence():
    ocr = module("ocr")
    result = ocr.assess("신청 마감 12월 31일", [32, 44], 3.5)
    assert result["reliable"] is False
    assert result["time"] == 3.5
    assert result["text"] == "신청 마감 12월 31일"
