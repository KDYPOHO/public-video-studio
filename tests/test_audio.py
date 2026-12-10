import threading

import pytest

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


@pytest.mark.parametrize("with_music", [False, True])
def test_render_repairs_post_aac_peak_from_pcm_without_reencoding_video(tmp_path, monkeypatch, with_music):
    source = tmp_path / "source.mp4"
    media.run([
        media.ffmpeg(), "-y", "-f", "lavfi", "-i", "color=c=navy:s=640x360:r=25:d=1.5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5", "-c:v", "libx264", "-c:a", "aac",
        "-shortest", source,
    ])
    music = tmp_path / "music.wav"
    if with_music:
        media.run([media.ffmpeg(), "-y", "-f", "lavfi", "-i", "sine=frequency=730:duration=1.5", music])
    target = tmp_path / "landscape.mp4"
    real_loudness, real_run = media.loudness, media.run
    commands = []

    def encoded_overshoot(path, cancel):
        measured = real_loudness(path, cancel)
        # The codec boundary is controlled; all PCM, AAC, video, and remux work is real.
        if path == target:
            measured["input_tp"] = "-1.47"
        return measured

    def capture(args, *pos, **kwargs):
        commands.append([str(a) for a in args])
        return real_run(args, *pos, **kwargs)

    monkeypatch.setattr(media, "loudness", encoded_overshoot)
    monkeypatch.setattr(media, "run", capture)
    plan = {"segments": [{"start": 0, "end": 1.5}], "cues": [], "overlays": [], "duration": 1.5}
    result = media.render(source, target, plan, "landscape", threading.Event(), music=music if with_music else None)
    assert result.get("peak_repairs"), "Encoded AAC overshoot must trigger correction, not only block export"
    assert result["peak_repairs"][0]["before_tp"] == -1.47
    assert float(real_loudness(target, threading.Event())["input_tp"]) <= -1.5
    remux = [args for args in commands if "copy" in args]
    assert len(remux) == 1
    assert remux[0][remux[0].index("-c:v") + 1] == "copy"
    assert any("trimmed.wav" in a for a in remux[0])
    assert len([args for args in commands if "libx264" in args]) == 1


def test_peak_repair_stops_when_encoder_does_not_converge(tmp_path, monkeypatch):
    target = tmp_path / "output.mp4"
    target.write_bytes(b"original-encoded-output")
    calls = []

    def encoder(args, *unused):
        calls.append(args)
        args[-1].write_bytes(b"corrected-output")

    monkeypatch.setattr(media, "run", encoder)
    monkeypatch.setattr(media, "loudness", lambda *unused: {"input_i": "-16", "input_tp": "-1.47"})
    result = media.repair_encoded_peak(target, tmp_path / "master.wav", {}, 1.5, None, tmp_path,
                                      threading.Event())
    assert len(calls) == len(result["peak_repairs"]) == 2
    assert float(result["encoded_audio_measurement"]["input_tp"]) > -1.5
