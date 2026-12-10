import importlib
import threading


def test_actual_render_two_1080_formats_and_audio(tmp_path):
    assert importlib.util.find_spec("studio") is not None, "render engine must exist"
    from studio import media

    cancel = threading.Event()
    source = tmp_path / "source.mp4"
    media.run(
        [
            media.ffmpeg(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:rate=25:duration=1.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1.5",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-shortest",
            str(source),
        ],
        cancel,
    )
    info = media.probe(source)
    assert info["width"] == 640 and info["audio_channels"] == 1
    assert media.image_quality(source, tmp_path, cancel)["edge_variance"] >= 0
    plan = {
        "segments": [{"start": 0, "end": 1.5}],
        "cues": [{"start": 0.1, "end": 1.4, "text": "공공영상 검증"}],
        "overlays": [],
        "duration": 1.5,
    }
    for orientation, size in [("landscape", (1920, 1080)), ("portrait", (1080, 1920))]:
        out = tmp_path / f"{orientation}.mp4"
        media.render(source, out, plan, orientation, cancel, info=info)
        result = media.probe(out)
        assert (result["width"], result["height"]) == size
        assert result["audio_channels"] == 2
        assert result["fps"] == 25
        if orientation == "portrait":
            import numpy as np
            from PIL import Image

            frame = tmp_path / "portrait-frame.png"
            media.run([media.ffmpeg(), "-y", "-ss", "0.6", "-i", out, "-frames:v", "1", frame], cancel)
            with Image.open(frame) as image:
                assert np.asarray(image.crop((20, 100, 1060, 400))).std() > 18


def test_approved_photo_split_layout_and_motion_render(tmp_path):
    from PIL import Image
    from studio import media

    cancel = threading.Event()
    source = tmp_path / "source.mp4"
    photo = tmp_path / "photo.png"
    Image.new("RGB", (400, 300), "#e6ae55").save(photo)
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
            str(source),
        ],
        cancel,
    )
    plan = {
        "segments": [{"start": 0, "end": 1.5}],
        "cues": [],
        "duration": 1.5,
        "overlays": [{"path": str(photo), "start": 0.1, "end": 1.4, "style": "split", "motion": True}],
    }
    target = tmp_path / "split.mp4"
    media.render(source, target, plan, "landscape", cancel)
    assert media.probe(target)["width"] == 1920
    # Source stays on the left, approved photo occupies the right half during the cue.
    frame = tmp_path / "frame.png"
    media.run([media.ffmpeg(), "-y", "-ss", "0.6", "-i", target, "-frames:v", "1", frame], cancel)
    with Image.open(frame) as image:
        r, g, b = image.getpixel((1400, 500))
        assert r > 180 and g > 100 and b < 130
