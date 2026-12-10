import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from . import subtitles


class Cancelled(Exception):
    pass


def ffmpeg():
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args, cancel=None, timeout=7200, allowed=(0,), cwd=None):
    cancel = cancel or threading.Event()
    if cancel.is_set():
        raise Cancelled("작업을 취소했습니다.")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = subprocess.Popen(
        [str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd, creationflags=flags
    )
    start = time.monotonic()
    try:
        while True:
            if cancel.is_set():
                raise Cancelled("작업을 취소했습니다.")
            if time.monotonic() - start > timeout:
                raise RuntimeError("처리 시간이 제한을 초과했습니다. 입력 또는 모델 상태를 확인하세요.")
            try:
                output, _ = process.communicate(timeout=0.15)
                break
            except subprocess.TimeoutExpired:
                continue
        text = output.decode("utf-8", errors="replace")
        if process.returncode not in allowed:
            raise RuntimeError(f"처리 도구 오류 ({process.returncode}): {text[-4000:]}")
        return text
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)


def probe(path):
    text = run([ffmpeg(), "-hide_banner", "-i", path], timeout=30, allowed=(0, 1))
    duration = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    video = re.search(r"Video: ([^\n]+)", text)
    audio = re.search(r"Audio: ([^\n]+)", text)
    if not duration or not video:
        raise ValueError("재생 가능한 영상과 길이를 확인하지 못했습니다.")
    width_height = re.search(r"\b(\d{2,5})x(\d{2,5})\b", video.group(1))
    fps = re.search(r"([\d.]+) fps", video.group(1))
    if not width_height:
        raise ValueError("영상 해상도를 확인하지 못했습니다.")
    w, h = map(int, width_height.groups())
    rotation = re.search(r"rotation of (-?[\d.]+)", text)
    if rotation and int(float(rotation.group(1))) % 180:
        w, h = h, w
    channels = 0
    if audio:
        desc = audio.group(1)
        channels = (
            1 if "mono" in desc else 2 if "stereo" in desc else 6 if "5.1" in desc else 8 if "7.1" in desc else -1
        )
    d = list(map(float, duration.groups()))
    return {
        "width": w,
        "height": h,
        "fps": float(fps.group(1)) if fps else 30.0,
        "duration": d[0] * 3600 + d[1] * 60 + d[2],
        "audio_channels": channels,
        "video_codec": video.group(1).split(",")[0],
        "audio_codec": audio.group(1).split(",")[0] if audio else None,
    }


def audio_wav(source, target, cancel):
    run(
        [ffmpeg(), "-y", "-hide_banner", "-i", source, "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", target],
        cancel,
    )


def detect_silence(source, cancel):
    log = run(
        [ffmpeg(), "-hide_banner", "-i", source, "-vn", "-af", "silencedetect=noise=-42dB:d=2", "-f", "null", "-"],
        cancel,
    )
    starts = re.findall(r"silence_start: ([\d.]+)", log)
    ends = re.findall(r"silence_end: ([\d.]+)", log)
    return [(float(s), float(e)) for s, e in zip(starts, ends)]


def loudness(source, cancel):
    log = run(
        [
            ffmpeg(),
            "-hide_banner",
            "-i",
            source,
            "-vn",
            "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ],
        cancel,
    )
    objects = re.findall(r'\{\s*"input_i"[\s\S]*?\}', log)
    return json.loads(objects[-1]) if objects else {}


def norm_filter(measurement, true_peak=-1.5):
    base = f"loudnorm=I=-16:TP={true_peak}:LRA=11"
    keys = {
        "input_i": "measured_I",
        "input_tp": "measured_TP",
        "input_lra": "measured_LRA",
        "input_thresh": "measured_thresh",
        "target_offset": "offset",
    }
    if measurement and all(str(measurement.get(k, "")).lower() not in {"", "-inf", "inf", "nan"} for k in keys):
        base += "".join(f":{out}={float(measurement[key])}" for key, out in keys.items()) + ":linear=true"
    return base + ":print_format=json"


def phase_analysis(source, work, cancel, channels):
    if channels != 2:
        return {"checked": channels == 1, "mono_cancellation": False}
    import numpy as np

    raw = Path(work) / "phase.f32"
    try:
        run(
            [ffmpeg(), "-y", "-hide_banner", "-i", source, "-vn", "-ar", "8000", "-ac", "2", "-f", "f32le", raw], cancel
        )
        samples = np.fromfile(raw, dtype="<f4").reshape(-1, 2)
        energy = np.mean(samples.astype("float64") ** 2, axis=0)
        mono = np.mean(samples, axis=1)
        ratio = float(np.sqrt(np.mean(mono.astype("float64") ** 2) / max(1e-12, float(np.mean(energy)))))
        balance = float(10 * np.log10((energy[0] + 1e-12) / (energy[1] + 1e-12)))
        return {"checked": True, "mono_cancellation": ratio < 0.2, "mono_ratio": ratio, "balance_db": balance}
    finally:
        raw.unlink(missing_ok=True)


def font_name():
    if os.name == "nt":
        return "Malgun Gothic"
    if Path("/System/Library/Fonts/AppleSDGothicNeo.ttc").exists():
        return "Apple SD Gothic Neo"
    return "Noto Sans CJK KR"


def font_path():
    candidates = [
        Path("C:/Windows/Fonts/malgun.ttf"),
        Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ]
    return next((p for p in candidates if p.exists()), None)


def filter_path(path):
    return str(Path(path).resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def audio_graph(segments, mono=False):
    graph = []
    for i, seg in enumerate(segments):
        graph.append(f"[0:a:0]atrim=start={seg['start']}:end={seg['end']},asetpts=PTS-STARTPTS[a{i}]")
    inputs = "".join(f"[a{i}]" for i in range(len(segments)))
    graph.append(f"{inputs}concat=n={len(segments)}:v=0:a=1" + (",pan=stereo|c0=c0|c1=c0" if mono else "") + "[audio]")
    return graph


def repair_encoded_peak(target, wav, measurement, duration, music, work, cancel):
    """Correct codec overshoot from the PCM master; copy the already encoded video."""
    encoded = loudness(target, cancel)
    repairs, peak_target = [], -1.5
    for attempt in range(1, 3):
        try:
            peak = float(encoded.get("input_tp", "nan"))
        except (TypeError, ValueError):
            break
        if not math.isfinite(peak) or peak <= -1.5:
            break  # Unmeasurable audio is still rejected by the independent pipeline review.
        peak_target = max(-9.0, peak_target - (peak + 1.5) - 0.2)
        args = [ffmpeg(), "-y", "-hide_banner", "-i", target, "-i", wav]
        if music:
            args += ["-stream_loop", "-1", "-i", music]
            graph = (
                f"[2:a]atrim=duration={duration},volume=0.06[bgm];"
                "[1:a][bgm]amix=inputs=2:duration=first:normalize=0[mixed];"
                f"[mixed]{norm_filter({}, peak_target)},aresample=48000[outaudio]"
            )
        else:
            graph = f"[1:a]{norm_filter(measurement, peak_target)},aresample=48000[outaudio]"
        script = work / "peak-repair.txt"
        script.write_text(graph, encoding="utf-8")
        corrected = work / "peak-corrected.mp4"
        args += [
            "-/filter_complex", script, "-map", "0:v:0", "-map", "[outaudio]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-t", str(duration), "-movflags", "+faststart", corrected,
        ]
        run(args, cancel)
        encoded = loudness(corrected, cancel)
        os.replace(corrected, target)
        repairs.append({
            "attempt": attempt, "before_tp": peak, "normalization_tp": round(peak_target, 3),
            "after_tp": encoded.get("input_tp"), "source": "trimmed_pcm", "video": "stream_copy",
        })
    return {"encoded_audio_measurement": encoded, "peak_repairs": repairs}


def render(source, target, plan, orientation, cancel, info=None, music=None):
    info = info or probe(source)
    if info["audio_channels"] not in {1, 2}:
        raise ValueError("모노 또는 스테레오 음성이 필요합니다. 알 수 없는 채널은 임의로 변환하지 않습니다.")
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    w, h = (1920, 1080) if orientation == "landscape" else (1080, 1920)
    with tempfile.TemporaryDirectory(prefix="render-", dir=target.parent) as temporary:
        work = Path(temporary)
        ass_path = work / "captions.ass"
        ass_path.write_text(subtitles.ass(plan["cues"], orientation, font_name()), encoding="utf-8-sig")
        segments = plan["segments"]
        audio = audio_graph(segments, info["audio_channels"] == 1)
        afile = work / "audio.txt"
        afile.write_text(";\n".join(audio), encoding="utf-8")
        wav = work / "trimmed.wav"
        run(
            [
                ffmpeg(),
                "-y",
                "-hide_banner",
                "-i",
                source,
                "-/filter_complex",
                afile,
                "-map",
                "[audio]",
                "-c:a",
                "pcm_s24le",
                wav,
            ],
            cancel,
        )
        measurement = loudness(wav, cancel)
        filters = []
        for i, seg in enumerate(segments):
            filters.append(f"[0:v:0]trim=start={seg['start']}:end={seg['end']},setpts=PTS-STARTPTS[v{i}]")
        inputs = "".join(f"[v{i}]" for i in range(len(segments)))
        filters.append(f"{inputs}concat=n={len(segments)}:v=1:a=0,setsar=1[joined]")
        if orientation == "portrait":
            filters.append("[joined]split=2[bgsource][fgsource]")
            filters.append(
                "[bgsource]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,eq=brightness=-0.15:saturation=0.6,scale=1080:1920[softbg]"
            )
            filters.append("[fgsource]scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos[fitfg]")
            filters.append("[softbg][fitfg]overlay=(W-w)/2:(H-h)/2[base]")
        else:
            filters.append(
                f"[joined]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x101b30[base]"
            )
        args = [ffmpeg(), "-y", "-hide_banner", "-i", source, "-i", wav]
        last = "base"
        overlays = [o for o in plan.get("overlays", [])[:6] if Path(o["path"]).is_file()]
        for index, overlay in enumerate(overlays):
            image_path = Path(overlay["path"])
            input_index = 2 + index
            args += ["-loop", "1", "-i", image_path]
            box_w = int(w * (0.42 if overlay.get("style") == "split" else 0.34)) // 2 * 2
            box_h = int(h * (0.32 if orientation == "landscape" else 0.22)) // 2 * 2
            x, y = "W-w-48", "90"
            enable = f"between(t,{overlay['start']},{overlay['end']})"
            if overlay.get("style") == "split":
                if orientation == "landscape":
                    box_w, box_h = 800, 650
                    source_w, source_h, source_x, source_y = 1020, 780, 20, 130
                    x, y = "W-w-40", "(H-h)/2-25"
                else:
                    box_w, box_h = 880, 520
                    source_w, source_h, source_x, source_y = 1000, 780, 40, 100
                    x, y = "(W-w)/2", "940"
                filters.append(f"[{last}]split=2[splitkeep{index}][splitfeed{index}]")
                filters.append(
                    f"[splitfeed{index}]scale={source_w}:{source_h}:force_original_aspect_ratio=decrease,pad={source_w}:{source_h}:(ow-iw)/2:(oh-ih)/2:color=0x101b30[splitvideo{index}]"
                )
                filters.append(
                    f"[splitkeep{index}]drawbox=x=0:y=0:w=iw:h=ih:color=0x101b30:t=fill:enable='{enable}'[splitbg{index}]"
                )
                filters.append(
                    f"[splitbg{index}][splitvideo{index}]overlay=x={source_x}:y={source_y}:enable='{enable}'[splitbase{index}]"
                )
                last = f"splitbase{index}"
            motion = (
                f",zoompan=z='min(1.025,1+on*0.00015)':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={box_w}x{box_h}:fps={info['fps']}"
                if overlay.get("motion")
                else ""
            )
            filters.append(
                f"[{input_index}:v]scale={box_w}:{box_h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={box_w}:{box_h}:(ow-iw)/2:(oh-ih)/2:color=white{motion},setsar=1[ov{index}]"
            )
            new = f"layer{index}"
            filters.append(f"[{last}][ov{index}]overlay=x={x}:y={y}:enable='{enable}':shortest=1[{new}]")
            last = new
        filters.append(f"[{last}]subtitles=filename='{filter_path(ass_path)}'[video]")
        if music:
            music_index = 2 + len(overlays)
            args += ["-stream_loop", "-1", "-i", music]
            filters.append(f"[{music_index}:a]atrim=duration={plan['duration']},volume=0.06[bgm]")
            filters.append("[1:a][bgm]amix=inputs=2:duration=first:normalize=0[mixed]")
            # Music changes measured loudness: dynamic normalization is honest here.
            filters.append(f"[mixed]{norm_filter({})},aresample=48000[outaudio]")
        else:
            filters.append(f"[1:a]{norm_filter(measurement)},aresample=48000[outaudio]")
        script = work / "filters.txt"
        script.write_text(";\n".join(filters), encoding="utf-8")
        args += [
            "-/filter_complex",
            script,
            "-map",
            "[video]",
            "-map",
            "[outaudio]",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(info["fps"]),
            "-fps_mode",
            "cfr",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-t",
            str(plan["duration"]),
            "-movflags",
            "+faststart",
            target,
        ]
        try:
            run(args, cancel)
            encoded = repair_encoded_peak(target, wav, measurement, plan["duration"], music, work, cancel)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
    return {"audio_measurement": measurement, "two_pass": not bool(music), **encoded}


def cover(source, target, cancel):
    run([ffmpeg(), "-y", "-hide_banner", "-ss", "0.5", "-i", source, "-frames:v", "1", target], cancel)


def image_quality(source, work, cancel):
    from PIL import Image, ImageFilter
    import numpy as np

    frame = Path(work) / "quality.png"
    try:
        run(
            [
                ffmpeg(),
                "-y",
                "-hide_banner",
                "-ss",
                "0.3",
                "-i",
                source,
                "-vf",
                "scale=640:-2",
                "-frames:v",
                "1",
                frame,
            ],
            cancel,
        )
        image = Image.open(frame).convert("L")
        edges = np.asarray(image.filter(ImageFilter.FIND_EDGES), dtype=float)[2:-2, 2:-2]
        return {
            "edge_variance": round(float(edges.var()), 2),
            "note": "단일 프레임의 보조 지표이며 흐림·압축 손상을 확정하지 않습니다.",
        }
    finally:
        frame.unlink(missing_ok=True)


def ensure_space(path, input_size):
    if shutil.disk_usage(path).free < max(1024**3, input_size * 3):
        raise ValueError("저장 공간이 부족합니다. 최소 1GB 및 원본 크기의 3배 이상을 확보하세요.")
