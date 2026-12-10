"""Real Mac AI integration on runner-generated fictional media; never approves publication."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".cache/mac-ai-smoke"
SCRIPT = (
    "이 영상은 실제 정책이 아닌 가상 안내 시험입니다. "
    "가상 마을의 주민 교실 신청은 2026년 12월 20일까지입니다. "
    "만 19세 이상 주민이 신청할 수 있습니다. "
    "단, 정원이 마감되면 추가 접수는 불가능합니다. "
    "일정과 신청 조건을 다시 확인해 주세요."
)


class Unavailable(RuntimeError):
    """Required real runner capability is unavailable, never a successful skip."""


def korean_voices(listing):
    return [
        match.group(1).strip()
        for line in listing.splitlines()
        if (match := re.match(r"^(.+?)\s+ko[_-]KR\s+(?:#|$)", line, re.I))
    ]


def run(command, timeout=90):
    result = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{Path(command[0]).name} exited {result.returncode}: {result.stderr[-1000:]}")
    return result.stdout.strip()


def save_evidence(evidence):
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("MAC_AI_SMOKE_SUMMARY=" + json.dumps(evidence, ensure_ascii=False), flush=True)


def prepare_voice():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise Unavailable(f"Expected macOS ARM64; actual {platform.system()} {platform.machine()}")
    if not shutil.which("say"):
        raise Unavailable("macOS say is unavailable; no substitute or fake speech was generated")
    listing = run(["say", "-v", "?"])
    voices = korean_voices(listing)
    if not voices:
        raise Unavailable("say -v '?' returned no ko_KR voice; Korean speech/AI integration was NOT validated")
    voice = next((v for v in voices if v == "Yuna"), voices[0])
    fixtures = WORK / "fixtures"
    fixtures.mkdir(parents=True, exist_ok=True)
    (fixtures / "script.txt").write_text(SCRIPT, encoding="utf-8")
    audio = fixtures / "narration.aiff"
    # A listed voice is not enough: actual synthesis must succeed and produce an audio file.
    run(["say", "-v", voice, "-r", "165", "-f", str(fixtures / "script.txt"), "-o", str(audio)], timeout=90)
    if not audio.is_file() or audio.stat().st_size < 1000:
        raise Unavailable(f"Korean voice {voice!r} did not produce usable AIFF; integration was NOT validated")
    return {
        "voice": voice,
        "locale": "ko_KR",
        "audio_bytes": audio.stat().st_size,
        "script_sha256": hashlib.sha256(SCRIPT.encode()).hexdigest(),
        "fixture_origin": "generated_on_runner",
    }


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def safe_error(message):
    return re.sub(r"(?i)(bearer\s+|--api-key[ =]+)([^\s\"']+)", r"\1[redacted]", str(message))[:1400]


def verify_project(project):
    report = project.get("review") or {}
    require(project["status"] == "reviewed", "Pipeline did not finish with a review")
    require(project.get("metadata", {}).get("ai_generated") is True, "Real producer LLM did not complete")
    require(report.get("ai_reviewed") is True and bool(report.get("ai_summaries")), "Independent LLM review incomplete")
    require(not report.get("ai_error"), "AI adapter reported a failure; this run is not an integration pass")
    require(report.get("original_hashes_verified") is True, "Original hashes were not verified")
    require(not project.get("playback_confirmed"), "Human playback must never be automatically approved")
    require(report.get("release_allowed") is False, "Release gate was incorrectly opened")
    require(
        any(i["code"] == "playback_required" and i["severity"] == "blocker" for i in report["issues"]),
        "Human-playback blocker is missing",
    )
    for label, expected in [("landscape", (1920, 1080)), ("portrait", (1080, 1920))]:
        measurement = report["measurements"][label]
        info, sound = measurement["media"], measurement["loudness"]
        require((info["width"], info["height"]) == expected, f"Wrong {label} output dimensions")
        require(info["audio_channels"] == 2 and info["duration"] > 5, f"Missing {label} audio/duration")
        require("h264" in info["video_codec"] and "aac" in info["audio_codec"], f"Wrong {label} codecs")
        require(sound and float(sound["input_i"]) < 0, f"Missing {label} loudness measurement")
    for label in ["source", "landscape", "portrait"]:
        result = report.get("screen_ocr", {}).get(label, {})
        require(result.get("available") and result.get("samples"), f"Real {label} OCR did not run")
        require(any(re.search(r"[가-힣]", item["text"]) for item in result["samples"]), f"No Korean {label} OCR text")


def integration(evidence):
    sys.path.insert(0, str(ROOT))
    from PIL import Image, ImageDraw, ImageFont
    from studio import VERSION, adapters, media, ocr
    from studio.pipeline import Jobs, export_bundle
    from studio.store import ProjectStore, digest

    evidence["stage"] = "fixture_and_runtime"
    save_evidence(evidence)
    ai = adapters.installation()
    require(all(config["ready"] for config in ai.values()), "Official ASR/LLM installation is incomplete")
    require(ocr.ready(), "Local OCR runtime/language data are unavailable")
    require(media.font_path() is not None, "Korean font is unavailable on this runner")
    manifest = json.loads((ROOT / "runtime/installation.json").read_text(encoding="utf-8"))
    evidence["installed_runtime"] = {
        "whisper_brew": run(["brew", "list", "--versions", "whisper-cpp"]),
        "llama_tag": manifest["llama_tag"],
        "assets": [{key: asset[key] for key in ["name", "sha256", "size"]} for asset in manifest["assets"]],
        "ocr": json.loads((ROOT / "runtime/ocr-languages.json").read_text(encoding="utf-8")),
    }
    fixtures = WORK / "fixtures"
    still = fixtures / "original.png"
    image = Image.new("RGB", (1920, 1080), "#eef4f7")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(media.font_path()), 78)
    small = ImageFont.truetype(str(media.font_path()), 48)
    draw.rounded_rectangle((100, 140, 1820, 940), radius=45, fill="#ffffff", outline="#1e4260", width=6)
    draw.text((180, 230), "가상 주민 교실 안내", font=font, fill="#173b57")
    draw.text((180, 400), "신청 마감 2026년 12월 20일", font=small, fill="#173b57")
    draw.text((180, 510), "만 19세 이상 주민 · 정원 마감 시 추가 접수 불가", font=small, fill="#173b57")
    draw.text((180, 740), "러너가 직접 만든 합성 시험 · 실제 정책이 아닙니다", font=small, fill="#a72e3a")
    image.save(still)
    source = fixtures / "original.mp4"
    cancel = threading.Event()
    timer = threading.Timer(12 * 60, cancel.set)
    timer.start()
    try:
        media.run(
            [
                media.ffmpeg(),
                "-y",
                "-loop",
                "1",
                "-framerate",
                "25",
                "-i",
                still,
                "-i",
                fixtures / "narration.aiff",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-ac",
                "1",
                "-shortest",
                source,
            ],
            cancel,
            timeout=120,
        )
        require(5 < media.probe(source)["duration"] <= 90, "Unexpected synthesized sample duration")
        official = fixtures / "fictional-evidence.txt"
        official.write_text(
            "CI가 직접 만든 가상 시험의 근거 문서. 실제 모집 또는 기관 자료가 아닙니다.\n" + SCRIPT, encoding="utf-8"
        )
        store = ProjectStore(WORK / "projects")
        project = store.create("Mac 실제 AI 통합 · 가상 안내")
        pid = project["id"]
        base = store.path(pid)
        for path, kind in [(source, "video"), (official, "document")]:
            target = base / "originals" / path.name
            shutil.copyfile(path, target)
            project["assets"].append(
                {
                    "id": kind,
                    "name": path.name,
                    "stored_name": path.name,
                    "kind": kind,
                    "sha256": digest(target),
                    "size": target.stat().st_size,
                    "rights": True,
                    "official": kind == "document",
                    "source": "CI 직접 생성 가상 시험 자료 · 실제 기관 자료 아님",
                }
            )
        store.save(project)
        evidence.update(stage="real_pipeline", project_id=pid, version=VERSION)
        save_evidence(evidence)
        monitoring_done = threading.Event()

        def progress():
            previous = None
            while not monitoring_done.wait(2):
                try:
                    current = store.get(pid)["stage"]
                    if current != previous:
                        print("MAC_AI_STAGE=" + json.dumps({"stage": current}, ensure_ascii=False), flush=True)
                        previous = current
                except (OSError, ValueError):
                    continue

        monitor = threading.Thread(target=progress, daemon=True)
        monitor.start()
        try:
            Jobs(store).process(pid, cancel)
        finally:
            monitoring_done.set()
            monitor.join(timeout=3)
        project = store.get(pid)
        report = project.get("review") or {}
        evidence.update(
            pipeline_status=project["status"],
            producer_completed=project.get("metadata", {}).get("ai_generated", False),
            independent_review_completed=report.get("ai_reviewed", False),
            ai_error=safe_error(report["ai_error"]) if report.get("ai_error") else None,
            human_playback_confirmed=project.get("playback_confirmed", False),
            release_allowed=report.get("release_allowed"),
            issues=[
                {"code": item["code"], "severity": item["severity"], "time": item["time"]}
                for item in report.get("issues", [])
            ],
            measurements=report.get("measurements"),
            ocr={
                label: {"available": value["available"], "sample_count": len(value["samples"])}
                for label, value in report.get("screen_ocr", {}).items()
            },
            model_events=[
                {"message": event["message"], "mode": event["detail"]}
                for event in project["events"]
                if event["message"] == "로컬 언어 모델 준비"
            ],
        )
        verify_project(project)
        # Evidence must include actual source and output ASR caches, never supplied SRT.
        for label, pattern in [("source", "transcript-*.json"), ("output", "rendered-transcript-*.json")]:
            paths = list((base / "cache").glob(pattern))
            require(bool(paths), f"Missing actual {label} ASR cache")
            data = json.loads(paths[0].read_text(encoding="utf-8"))
            text = " ".join(item["text"] for item in data)
            require(len(re.findall(r"[가-힣]", text)) >= 10, f"No usable Korean {label} transcription")
            evidence[label + "_asr"] = {"segments": len(data), "text": text[:1800], "cache_sha256": digest(paths[0])}
        archive = export_bundle(store, pid, "review")
        with zipfile.ZipFile(archive) as bundle:
            expected = {"landscape.mp4", "portrait.mp4", "landscape.srt", "portrait.srt", "review-report.json"}
            require(expected <= set(bundle.namelist()), "Review ZIP is incomplete")
            require(
                not any("originals/" in name or "cache/" in name for name in bundle.namelist()), "ZIP leaked sources"
            )
            require(bundle.testzip() is None, "Review ZIP integrity check failed")
        try:
            export_bundle(store, pid, "release")
        except ValueError:
            evidence["release_export_blocked"] = True
        else:
            raise RuntimeError("Release ZIP was exported without human playback approval")
        evidence.update(
            stage="complete",
            status="passed",
            review_zip_bytes=archive.stat().st_size,
            review_zip_sha256=digest(archive),
            editorial_approval=False,
        )
    finally:
        timer.cancel()
        cancel.set()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preflight", action="store_true", help="Check real Korean say synthesis before model downloads"
    )
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    started = time.monotonic()
    evidence = {
        "schema": 1,
        "status": "running",
        "stage": "korean_voice_preflight",
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "created": datetime.now(timezone.utc).isoformat(),
        "private_assets_used": False,
        "limitations": [
            "Synthetic Korean sample only; not natural speech or human playback validation",
            "AI review blockers remain authoritative; integration success is not editorial approval",
        ],
    }
    code = 0
    try:
        evidence["fixture"] = prepare_voice()
        if args.preflight:
            evidence.update(status="preflight_passed", stage="korean_voice_ready")
        else:
            integration(evidence)
    except Unavailable as error:
        evidence.update(status="unavailable", error=str(error))
        code = 78
    except Exception as error:
        # Do not dump environment, HTTP headers, or llama logs containing ephemeral API credentials.
        evidence.update(status="failed", error_type=type(error).__name__, error=safe_error(error))
        code = 1
    finally:
        evidence["elapsed_seconds"] = round(time.monotonic() - started, 2)
        save_evidence(evidence)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
