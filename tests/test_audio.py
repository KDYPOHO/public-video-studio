import threading

from studio import media
from studio.store import digest


def test_reverse_phase_warns_without_rewriting_channels(tmp_path):
    cancel = threading.Event()
    source = tmp_path / "inverse.wav"
    media.run(
        [
            media.ffmpeg(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc=0.2*sin(2*PI*440*t)|-0.2*sin(2*PI*440*t):s=16000:d=1",
            "-c:a",
            "pcm_s16le",
            source,
        ],
        cancel,
    )
    original = digest(source)
    result = media.phase_analysis(source, tmp_path, cancel, channels=2)
    assert result["mono_cancellation"] is True
    assert result["mono_ratio"] < 0.05
    assert digest(source) == original


def test_stereo_ambience_different_channels_is_preserved(tmp_path):
    cancel = threading.Event()
    source = tmp_path / "stereo.wav"
    media.run(
        [
            media.ffmpeg(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc=0.2*sin(2*PI*440*t)|0.2*sin(2*PI*730*t):s=16000:d=1",
            "-c:a",
            "pcm_s16le",
            source,
        ],
        cancel,
    )
    original = digest(source)
    result = media.phase_analysis(source, tmp_path, cancel, channels=2)
    assert result["mono_cancellation"] is False
    assert abs(result["balance_db"]) < 0.1
    assert digest(source) == original
