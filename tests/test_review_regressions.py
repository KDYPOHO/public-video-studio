import threading

import pytest

from studio import adapters, media, ocr, review, subtitles
from studio.pipeline import Jobs
from studio.store import ProjectStore, digest


@pytest.fixture
def pipeline_case(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path)
    p = store.create("리뷰 회귀")
    base = store.path(p["id"]) / "originals"
    for name, kind, data in [
        ("source.mp4", "video", "video"),
        ("source.srt", "subtitle", "1\n00:00:00,000 --> 00:00:02,000\n안내입니다.\n"),
        ("official.txt", "document", "지원금은 15만원입니다. 안내입니다."),
        ("music.wav", "music", "music"),
    ]:
        path = base / name
        path.write_text(data, encoding="utf-8")
        p["assets"].append(
            dict(
                id=name,
                name=name,
                stored_name=name,
                kind=kind,
                sha256=digest(path),
                size=path.stat().st_size,
                rights=True,
                official=kind == "document",
                source="시험",
            )
        )
    p["settings"]["trim_silence"] = False
    store.save(p)
    raw = [
        {"start": 0, "end": 2, "text": "안내입니다."},
        {"start": 5, "end": 8, "text": "단, 추가 접수는 불가능합니다."},
    ]
    captures, renders = [], []

    class LLM:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def produce(self, payload):
            return dict(title="안내", description="안내입니다.", tags=[], overlays=[])

        def review(self, payload):
            captures.append(payload)
            return dict(passed=True, issues=[], summary="시험 경계")

    monkeypatch.setattr(adapters, "installation", lambda: {"asr": {"ready": True}, "llm": {"ready": True}})
    monkeypatch.setattr(adapters, "LocalLLM", LLM)
    monkeypatch.setattr(adapters, "transcribe", lambda *args: raw)
    monkeypatch.setattr(media, "ensure_space", lambda *args: None)
    monkeypatch.setattr(media, "probe", lambda *args: dict(duration=10, width=1920, height=1080, audio_channels=2))
    monkeypatch.setattr(media, "audio_wav", lambda source, target, *args: target.write_bytes(b"wav"))
    monkeypatch.setattr(media, "phase_analysis", lambda *args: {"warning": False})
    monkeypatch.setattr(media, "image_quality", lambda *args: {"edge_variance": 100})
    monkeypatch.setattr(media, "loudness", lambda *args: {"input_i": "-16", "input_tp": "-2"})
    monkeypatch.setattr(media, "cover", lambda source, target, *args: target.write_bytes(b"cover"))

    def render(source, target, *args, music=None, **kwargs):
        renders.append(music)
        target.write_bytes(b"with music" if music else b"without music")
        return {"peak_repairs": []}

    monkeypatch.setattr(media, "render", render)
    monkeypatch.setattr(ocr, "sample", lambda *args: dict(available=True, samples=[], scope="시험"))
    return store, p, captures, renders


def test_audio_repair_history_survives_reusing_render_cache(pipeline_case, monkeypatch):
    store, p, _, renders = pipeline_case
    render = media.render

    def repaired(*args, **kwargs):
        result = render(*args, **kwargs)
        result["peak_repairs"] = [{"attempt": 1, "before_tp": -1.47, "after_tp": "-1.73"}]
        return result

    monkeypatch.setattr(media, "render", repaired)
    jobs = Jobs(store)
    jobs.process(p["id"], threading.Event())
    first = [r for r in store.get(p["id"])["review"]["repairs"] if r.get("stage") == "encoded_audio_peak"]
    assert len(first) == 2
    count = len(renders)
    jobs.process(p["id"], threading.Event())
    assert len(renders) == count
    assert [r for r in store.get(p["id"])["review"]["repairs"] if r.get("stage") == "encoded_audio_peak"] == first


def test_peak_that_still_exceeds_ceiling_remains_a_release_blocker(pipeline_case, monkeypatch):
    store, p, _, _ = pipeline_case
    monkeypatch.setattr(media, "loudness", lambda *unused: {"input_i": "-16", "input_tp": "-1.47"})
    Jobs(store).process(p["id"], threading.Event())
    report = store.get(p["id"])["review"]
    peaks = [i for i in report["issues"] if i["code"] == "true_peak"]
    assert len(peaks) == 2
    assert all(i["severity"] == "blocker" for i in peaks)
    assert report["release_allowed"] is False


@pytest.mark.parametrize("invalid_peak", ["nan", "inf", "-inf", None, "unmeasured"])
def test_invalid_peak_measurement_is_never_accepted(pipeline_case, monkeypatch, invalid_peak):
    store, p, _, _ = pipeline_case
    monkeypatch.setattr(media, "loudness", lambda *unused: {"input_i": "-16", "input_tp": invalid_peak})
    Jobs(store).process(p["id"], threading.Event())
    report = store.get(p["id"])["review"]
    unmeasured = [i for i in report["issues"] if i["code"] == "audio_unmeasured"]
    assert len(unmeasured) == 2
    assert all(i["severity"] == "blocker" for i in unmeasured)


def test_review_includes_uncaptioned_tail_and_original_audio(pipeline_case):
    store, p, captures, _ = pipeline_case
    Jobs(store).process(p["id"], threading.Event())
    for field in ["original_transcript", "output_transcript"]:
        assert any("추가 접수" in c["text"] for payload in captures for c in payload[field])


@pytest.mark.parametrize("text", ["5만원", "5명", "9세", "2월 3일"])
def test_facts_do_not_match_larger_numeric_tokens(text):
    official = "15만원, 15명, 19세, 12월 3일"
    result = review.rule_review([dict(start=0, end=3, text=text)], official, [], 3, True)
    assert any(i["code"] == "fact_unverified" for i in result["issues"])


def test_complete_date_components_remain_supported_without_digit_suffix_matches():
    official = "신청일은 2026년 12월 31일입니다. 지원은 15만 원입니다."
    for value in ["2026년", "12월", "31일", "12월31일", "2026년12월31일", "15만원"]:
        assert review.fact_supported(value, official)
    for value in ["26년", "2월", "1일", "2월31일", "5만원"]:
        assert not review.fact_supported(value, official)


def test_excluded_source_ocr_is_not_a_release_blocker(pipeline_case, monkeypatch):
    store, p, captures, _ = pipeline_case
    p["exclusions"] = [dict(start=5, end=9)]
    store.save(p)

    def sample(source, *args):
        samples = [ocr.assess("5만원", [99], 6), ocr.assess("15만원", [99], 9.5)] if source.name == "source.mp4" else []
        return dict(available=True, samples=samples, scope="시험")

    monkeypatch.setattr(ocr, "sample", sample)
    Jobs(store).process(p["id"], threading.Event())
    result = store.get(p["id"])["review"]
    assert not any(i["code"] == "screen_fact" for i in result["issues"])
    samples = [s for payload in captures for s in payload["screen_text"]["source"]["samples"]]
    assert all(s["text"] != "5만원" for s in samples)
    assert samples[0]["time"] == 5.5
    assert samples[0]["source_time"] == 9.5


@pytest.mark.parametrize("text", ["첫째\n둘째\n셋째", "아주 긴 안내 자막입니다. " * 8])
def test_caption_three_lines_or_implicit_overflow_blocks(text):
    cue = dict(start=0, end=20, text=text)
    assert any(i["code"] == "caption_length" and i["severity"] == "blocker" for i in subtitles.validate([cue], 20))
    with pytest.raises(ValueError):
        subtitles.ass([cue], "portrait")


def test_music_rights_change_invalidates_render_cache(pipeline_case):
    store, p, _, renders = pipeline_case
    p["settings"]["music"] = True
    p["assets"][-1]["rights"] = False
    store.save(p)
    jobs = Jobs(store)
    jobs.process(p["id"], threading.Event())
    p = store.get(p["id"])
    p["assets"][-1]["rights"] = True
    store.save(p)
    jobs.process(p["id"], threading.Event())
    assert len(renders) == 4
    assert renders[:2] == [None, None]
    assert all(renders[2:])


def test_screen_and_publish_facts_use_complete_values(pipeline_case, monkeypatch):
    store, p, _, _ = pipeline_case
    monkeypatch.setattr(
        ocr, "sample", lambda *args: dict(available=True, samples=[ocr.assess("5만원", [99], 1)], scope="시험")
    )
    monkeypatch.setattr(
        adapters.LocalLLM,
        "produce",
        lambda *args: dict(title="5만원 지원", description="안내입니다.", tags=[], overlays=[]),
    )
    Jobs(store).process(p["id"], threading.Event())
    codes = {i["code"] for i in store.get(p["id"])["review"]["issues"]}
    assert {"screen_fact", "copy_fact"} <= codes


def test_all_audio_windows_include_head_gap_tail_and_crossing_speech():
    from studio.pipeline import review_windows

    raw = [
        dict(start=0, end=3, text="머리"),
        dict(start=44, end=47, text="경계 예외"),
        dict(start=95, end=99, text="꼬리"),
    ]
    windows = list(review_windows(raw, raw, [dict(start=10, end=12, text="자막만")], [dict(start=0, end=100)], 100))
    assert [(w["start"], w["end"]) for w in windows] == [(0, 45), (45, 90), (90, 100)]
    for field in ["original_transcript", "output_transcript"]:
        assert {c["text"] for w in windows for c in w[field]} == {"머리", "경계 예외", "꼬리"}


def test_video_only_produces_review_without_srt_or_official_and_preserves_unapproved_rights(pipeline_case):
    store, p, _, _ = pipeline_case
    p["assets"] = p["assets"][:1]
    p["assets"][0]["rights"] = False
    store.save(p)
    Jobs(store).process(p["id"], threading.Event())
    result = store.get(p["id"])
    assert result["status"] == "reviewed"
    assert result["review"]["ai_reviewed"] is True
    assert result["review"]["release_allowed"] is False
    assert {"rights_missing", "official_missing"} <= {i["code"] for i in result["review"]["issues"]}
    assert result["assets"][0]["rights"] is False


def test_preserved_ranges_prevent_automatic_silence_and_duplicate_removal():
    kept = subtitles.conservative_segments(
        12, [], [(2, 8)], [], preserved_ranges=[dict(start=3, end=4)], duplicates=[dict(start=9, end=11)]
    )
    assert kept == [dict(start=0, end=9), dict(start=11, end=12)]
    assert subtitles.conservative_segments(
        12, [], [(2, 8)], [], preserved_ranges=[dict(start=3, end=10)], duplicates=[dict(start=9, end=11)]
    ) == [dict(start=0, end=12)]
    with pytest.raises(ValueError, match="보존"):
        subtitles.conservative_segments(12, [], [], [dict(start=2, end=5)], preserved_ranges=[dict(start=3, end=4)])


def test_full_transcript_protects_speech_missing_from_supplied_srt(pipeline_case, monkeypatch):
    store, p, _, _ = pipeline_case
    p["settings"]["trim_silence"] = True
    store.save(p)
    monkeypatch.setattr(media, "detect_silence", lambda *args: [(3, 9)])
    Jobs(store).process(p["id"], threading.Event())
    assert store.get(p["id"])["plan"]["segments"] == [dict(start=0, end=10)]
