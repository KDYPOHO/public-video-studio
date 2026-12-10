import re

import pytest

from studio import subtitles


@pytest.mark.parametrize("word_timing", [False, True])
def test_automatic_captions_reveal_one_line_with_shared_ass_srt_cues(word_timing):
    text = "신청하신 분들은 안내 문자를 확인해 주세요."
    segment = {"start": 0, "end": 6, "text": text}
    if word_timing:
        segment["words"] = [{"text": word, "start": i, "end": i + 1} for i, word in enumerate(text.split())]
    cues = subtitles.make_cues([segment], 6)
    assert [cue["text"] for cue in cues] == ["신청하신 분들은 안내 문자를", "확인해 주세요."]
    assert "".join(cue["text"].replace(" ", "") for cue in cues) == text.replace(" ", "")
    assert all(a["end"] <= b["start"] for a, b in zip(cues, cues[1:]))
    if word_timing:
        assert [(c["start"], c["end"]) for c in cues] == [(0, 4), (4, 6)]
        assert all(c["timing"] == "word" for c in cues)
    else:
        assert any(i["code"] == "caption_estimated" for i in subtitles.validate(cues, 6))
    srt_cues = subtitles.parse_srt(subtitles.to_srt(cues))
    for orientation in ("landscape", "portrait"):
        events = [
            line.split(",", 9)
            for line in subtitles.ass(cues, orientation).splitlines()
            if line.startswith("Dialogue: 2,")
        ]
        assert len(events) == len(srt_cues)
        for event, cue in zip(events, srt_cues):
            assert r"\N" not in event[9]
            assert re.sub(r"\{[^}]*\}", "", event[9]) == cue["text"]
            assert event[1] == subtitles.stamp(cue["start"], True)
            assert event[2] == subtitles.stamp(cue["end"], True)


def test_one_line_chunks_preserve_dates_units_and_reject_unsplittable_overflow():
    text = "신청은 2026년 12월 31일까지이며 지원금은 30만 원입니다. 단, 이미 지원받은 분은 제외됩니다."
    cues = subtitles.make_cues([{"start": 0, "end": 16, "text": text}], 16)
    assert "".join(c["text"].replace(" ", "") for c in cues) == text.replace(" ", "")
    assert any("30만 원" in c["text"] for c in cues)
    assert all(len(subtitles.display_lines(c["text"])) == 1 for c in cues)
    oversized = subtitles.make_cues([{"start": 0, "end": 5, "text": "가" * 30}], 5)
    assert any(i["code"] == "caption_length" for i in subtitles.validate(oversized, 5))
    with pytest.raises(ValueError):
        subtitles.ass(oversized, "portrait")
