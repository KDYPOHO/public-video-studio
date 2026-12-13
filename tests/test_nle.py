import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from studio import nle

INFO = {"width": 1920, "height": 1080, "fps": 29.97, "duration": 12.0, "audio_channels": 2}
PLAN = {"segments": [{"start": 0.0, "end": 3.2}, {"start": 4.5, "end": 9.0}, {"start": 9.0, "end": 9.01}]}


def seconds(value):
    return Fraction(value[:-1]) if value != "0s" else Fraction(0)


def test_frame_rate_maps_ntsc_and_integer_rates():
    assert nle.frame_rate(29.97) == (Fraction(1001, 30000), 30, True)
    assert nle.frame_rate(23.976) == (Fraction(1001, 24000), 24, True)
    assert nle.frame_rate(25) == (Fraction(1, 25), 25, False)


def test_segments_snap_to_frames_and_merge_touching_cuts():
    segs = nle.frame_segments(PLAN, 29.97, 12.0)
    # 9.0-9.01s is shorter than a frame and touches the previous cut, so it merges or drops.
    assert len(segs) == 2
    assert all(end > start for start, end in segs)


def test_fcpxml_is_well_formed_contiguous_and_frame_aligned():
    root = ET.fromstring(nle.fcpxml(PLAN, INFO, "C:/Users/someone/원본 영상.mp4", "주민 안내"))
    assert root.get("version") == "1.10"
    rep = root.find(".//media-rep")
    assert "Users" not in rep.get("src") and rep.get("src").endswith(".mp4")
    frame = Fraction(1001, 30000)
    clips = root.findall(".//spine/asset-clip")
    cursor = Fraction(0)
    for clip in clips:
        assert seconds(clip.get("offset")) == cursor
        for key in ("offset", "start", "duration"):
            assert (seconds(clip.get(key)) / frame).denominator == 1
        cursor += seconds(clip.get("duration"))
    assert seconds(root.find(".//sequence").get("duration")) == cursor
    assert abs(float(cursor) - 7.7) < 0.1


def test_xmeml_links_video_and_audio_and_hides_local_paths():
    root = ET.fromstring(nle.xmeml(PLAN, INFO, r"D:\자료\영상.mp4", "주민 안내"))
    video = root.findall(".//video/track/clipitem")
    audio_tracks = root.findall(".//audio/track")
    assert len(video) == 2 and len(audio_tracks) == 2
    assert root.find(".//pathurl").text.endswith(".mp4") and "D:" not in root.find(".//pathurl").text
    ends = [int(c.find("end").text) for c in video]
    starts = [int(c.find("start").text) for c in video]
    assert starts[1] == ends[0]


def test_edl_lists_each_cut_with_record_times():
    text = nle.edl(PLAN, INFO, "영상.mp4", "주민 안내")
    events = [line for line in text.splitlines() if line[:3].isdigit()]
    assert len(events) == 2
    assert events[0].split()[-2] == "00:00:00:00"


def test_empty_plan_is_refused():
    with pytest.raises(ValueError):
        nle.fcpxml({"segments": []}, INFO, "a.mp4", "x")
