import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import traceback
import zipfile

from . import VERSION, adapters, media, nle, ocr, review, subtitles
from .documents import read_document
from .store import atomic_json, digest, now


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def cache_json(folder, name, key, compute):
    path = folder / f"{name}-{key[:20]}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    result = compute()
    atomic_json(path, result)
    return result


def review_windows(raw, output_raw, cues, kept, duration, seconds=45):
    """Cover all output audio, including speech outside supplied caption ranges."""
    start = 0.0
    while start < duration:
        end = min(duration, start + seconds)
        original = []
        offset = 0.0
        for segment in kept:
            length = segment["end"] - segment["start"]
            left, right = max(start, offset), min(end, offset + length)
            if left < right:
                source_left = segment["start"] + left - offset
                source_right = segment["start"] + right - offset
                for item in raw:
                    if item["start"] < source_right and item["end"] > source_left:
                        original.append(
                            {
                                "start": max(item["start"], source_left) - segment["start"] + offset,
                                "end": min(item["end"], source_right) - segment["start"] + offset,
                                "source_start": item["start"],
                                "source_end": item["end"],
                                "text": item["text"],
                            }
                        )
            offset += length
        yield {
            "start": start,
            "end": end,
            "original_transcript": original,
            "output_transcript": [
                {k: item[k] for k in ["start", "end", "text"]}
                for item in output_raw
                if item["start"] < end and item["end"] > start
            ],
            "captions": [cue for cue in cues if cue["start"] < end and cue["end"] > start],
        }
        start = end


def retained_source_ocr(result, kept):
    samples, excluded = [], []
    for sample in result["samples"]:
        offset = 0.0
        for segment in kept:
            if segment["start"] <= sample["time"] < segment["end"]:
                samples.append(
                    {
                        **sample,
                        "source_time": sample["time"],
                        "time": round(offset + sample["time"] - segment["start"], 3),
                    }
                )
                break
            offset += segment["end"] - segment["start"]
        else:
            excluded.append(sample)
    return {
        **result,
        "samples": samples,
        "excluded_samples": excluded,
        "time_basis": "samples.time은 출력 초, source_time과 excluded_samples.time은 원본 초",
    }


class Jobs:
    def __init__(self, store):
        self.store = store
        self.jobs = {}
        self.lock = threading.Lock()
        self.resource = threading.Semaphore(1)

    def active(self, pid):
        with self.lock:
            return pid in self.jobs

    def start(self, pid):
        with self.lock:
            if pid in self.jobs:
                raise ValueError("이미 실행 중인 프로젝트입니다.")
            p = self.store.get(pid)
            if not any(a["kind"] == "video" for a in p["assets"]):
                raise ValueError("먼저 영상을 넣으세요.")
            p.update(status="queued", stage="실행 대기", review=None, playback_confirmed=False)
            self.store.save(p)
            event = threading.Event()
            self.jobs[pid] = event
            threading.Thread(target=self._worker, args=(pid, event), daemon=True).start()

    def cancel(self, pid):
        with self.lock:
            event = self.jobs.get(pid)
            if event:
                event.set()
                p = self.store.get(pid)
                p.update(status="cancelling", stage="현재 도구를 종료하고 있습니다.")
                self.store.save(p)

    def close(self):
        with self.lock:
            for event in self.jobs.values():
                event.set()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with self.lock:
                if not self.jobs:
                    break
            time.sleep(0.1)

    def _worker(self, pid, cancel):
        acquired = False
        try:
            while not acquired:
                if cancel.is_set():
                    raise media.Cancelled()
                acquired = self.resource.acquire(timeout=0.2)
            self.process(pid, cancel)
        except media.Cancelled:
            p = self.store.get(pid)
            p.update(status="cancelled", stage="취소됨 · 원본과 완료된 단계는 보존했습니다.")
            self.store.save(p)
        except Exception as error:
            p = self.store.get(pid)
            p.update(status="error", stage="처리를 완료하지 못했습니다.", error=str(error)[-4500:])
            p["events"].append({"time": now(), "message": "오류", "detail": str(error)[-4500:]})
            self.store.save(p)
            (self.store.path(pid) / "cache" / "last-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        finally:
            for item in (self.store.path(pid) / "work").glob("*"):
                if item.is_file():
                    item.unlink(missing_ok=True)
            if acquired:
                self.resource.release()
            with self.lock:
                self.jobs.pop(pid, None)

    def process(self, pid, cancel):
        p = self.store.get(pid)
        base = self.store.path(pid)
        work, cache, output = base / "work", base / "cache", base / "output"
        p.update(status="running", error=None)

        def log(message, detail=""):
            if cancel.is_set():
                raise media.Cancelled()
            p["stage"] = message
            p["events"].append({"time": now(), "message": message, "detail": detail})
            self.store.save(p)

        def original(asset):
            return base / "originals" / asset["stored_name"]

        log("원본·권한·공식 자료 검사")
        video = next(a for a in p["assets"] if a["kind"] == "video")
        source = original(video)
        for asset in p["assets"]:
            if digest(original(asset)) != asset["sha256"]:
                raise ValueError(f"원본 해시가 변경되었습니다: {asset['name']}")
        media.ensure_space(base, video["size"])
        info = media.probe(source)
        if info["duration"] > 600.1:
            raise ValueError("첫 버전은 10분 이내 영상 한 편을 지원합니다.")
        if info["audio_channels"] not in {1, 2}:
            raise ValueError("모노 또는 스테레오 음성이 있는 영상이 필요합니다.")
        p["media"] = info
        official_parts = []
        for asset in p["assets"]:
            if asset["kind"] == "document":
                text = read_document(original(asset))
                if asset.get("official") and asset.get("source", "").strip():
                    official_parts.append(f"[{asset['name']} / {asset['source']}]\n{text}")
        official = "\n\n".join(official_parts)
        ai = adapters.installation()
        engine_id = fingerprint({f.name: digest(f) for f in Path(__file__).parent.glob("*.py")})
        key = fingerprint(
            {
                "assets": [(a["sha256"], a["kind"]) for a in p["assets"]],
                "engine": VERSION,
                "engine_code": engine_id,
                "models": ai,
                "ocr": [(f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in ocr.DATA.glob("*.traineddata")],
            }
        )
        wav = cache / f"audio-{video['sha256'][:20]}.wav"
        if not wav.is_file():
            temp = work / "audio.wav"
            log("원본 음성 준비")
            media.audio_wav(source, temp, cancel)
            os.replace(temp, wav)
        srt_asset = next((a for a in p["assets"] if a["kind"] == "subtitle"), None)
        if ai["asr"]["ready"]:
            log("한국어 음성 전사 · whisper.cpp")
            raw = cache_json(
                cache, "transcript", key, lambda: adapters.transcribe(wav, work / "recognition", cancel, log)
            )
        elif srt_asset:
            log("음성 모델 없음 · 제공된 SRT로 검수본 제작", "독립 AI 검수가 없으므로 배포는 차단됩니다.")
            raw = subtitles.parse_srt(original(srt_asset).read_text(encoding="utf-8-sig"))
        else:
            raise ValueError("한국어 음성 모델이 없습니다. 모델을 설치하거나 SRT를 넣어 검수본을 제작하세요.")
        if p.get("caption_override"):
            cues = p["caption_override"]
        elif srt_asset:
            cues = subtitles.parse_srt(original(srt_asset).read_text(encoding="utf-8-sig"))
        else:
            cues = subtitles.make_cues(raw, info["duration"])
        bad = [i for i in subtitles.validate(cues, info["duration"]) if i["severity"] == "blocker"]
        if bad:
            raise ValueError("입력 자막 시간 오류: " + "; ".join(i["message"] for i in bad[:4]))
        p["source_cues"] = cues
        p["source_transcript"] = raw
        log("보수적 구간 편집·자막 품질 검사")
        silences = (
            cache_json(cache, "silences", key, lambda: media.detect_silence(source, cancel))
            if p["settings"].get("trim_silence")
            else []
        )
        # Supplied captions may omit speech. Protect and expand against the full transcript too.
        exclusions = subtitles.expand_exclusions(p.get("exclusions", []), raw + cues)
        preserved = p.get("preserved_ranges", [])
        duplicates = subtitles.duplicate_cuts(raw) if not p.get("caption_override") else []
        duplicates = [cut for cut in duplicates if not subtitles.overlaps(cut["start"], cut["end"], preserved)]
        kept = subtitles.conservative_segments(
            info["duration"], raw + cues, silences, exclusions, preserved, duplicates
        )
        mapped = subtitles.remap_cues(cues, kept)
        duration = round(sum(seg["end"] - seg["start"] for seg in kept), 3)
        plan = {
            "version": 1,
            "segments": kept,
            "cues": mapped,
            "duration": duration,
            "overlays": [],
            "audio": {"target_lufs": -16, "true_peak": -1.5},
            "exclusions": exclusions,
            "duplicates_removed": duplicates,
            "preserved_ranges": preserved,
        }
        # Only display-time repairs are automatic. Facts and speech are never rewritten.
        repair_log = []
        for attempt in range(2):
            changed = 0
            for i, cue in enumerate(plan["cues"]):
                limit = plan["cues"][i + 1]["start"] if i + 1 < len(plan["cues"]) else duration
                desired = max(0.8, len(cue["text"].replace(" ", "")) / 10)
                end = min(limit, cue["start"] + desired)
                if end > cue["end"] + 0.05:
                    cue["end"] = round(end, 3)
                    changed += 1
            if not changed:
                break
            repair_log.append({"attempt": attempt + 1, "caption_extensions": changed})
        metadata = {
            "title": p["title"],
            "description": "공식 자료와 검수 결과를 확인한 뒤 게시하세요.",
            "tags": ["#공공안내", "#생활정보"],
            "alternatives": [],
            "ai_generated": False,
        }
        ai_error = None
        if ai["llm"]["ready"] and ai["asr"]["ready"]:
            log("AI 제작 판단 · 승인 자료와 원문 대조")
            try:
                with adapters.LocalLLM(cancel, work, log) as llm:
                    proposal = llm.produce(
                        {
                            "cues": mapped[:180],
                            "official": official[:7000],
                            "assets": [
                                {"id": a["id"], "name": a["name"], "kind": a["kind"], "source": a["source"]}
                                for a in p["assets"]
                                if a.get("rights") and a["kind"] in {"photo", "document"}
                            ],
                        }
                    )
                metadata.update({k: proposal[k] for k in ["title", "description", "tags"]}, ai_generated=True)
                for item in proposal["overlays"][:3]:
                    asset = next((a for a in p["assets"] if a["id"] == item["asset_id"] and a.get("rights")), None)
                    index = item["cue_index"]
                    if not asset or not 0 <= index < len(mapped):
                        continue
                    cue = mapped[index]
                    if asset["kind"] == "photo":
                        path = original(asset)
                    elif asset["kind"] == "document" and asset.get("official"):
                        # Cards quote a complete official evidence line, never a cut-off subtitle.
                        critical = review.facts(cue["text"])
                        evidence_lines = re.split(r"\n+|(?<=[.!?])\s+", read_document(original(asset)))
                        evidence = next(
                            (
                                line.strip()
                                for line in evidence_lines
                                if 8 <= len(line.strip()) <= 110
                                and critical
                                and any(review.fact_supported(fact, line) for fact in critical)
                            ),
                            None,
                        )
                        if not evidence:
                            continue
                        path = cache / f"card-{asset['id']}-{index}.png"
                        self.make_card(evidence, path)
                    else:
                        continue
                    plan["overlays"].append(
                        {
                            "path": str(path),
                            "asset_id": asset["id"],
                            "start": cue["start"],
                            "end": min(duration, max(cue["end"], cue["start"] + 2)),
                            "style": item["style"],
                            "motion": asset["kind"] == "photo",
                        }
                    )
            except media.Cancelled:
                raise
            except Exception as error:
                ai_error = str(error)[-1400:]
                log("AI 제작 판단 실패 · 보수적 검수본을 계속 생성", ai_error)
        atomic_json(output / "edit-plan.json", plan)
        p["plan"] = plan
        phase = cache_json(
            cache, "phase", key, lambda: media.phase_analysis(source, work, cancel, info["audio_channels"])
        )
        quality = cache_json(cache, "quality", key, lambda: media.image_quality(source, work, cancel))
        music_asset = next((a for a in p["assets"] if a["kind"] == "music" and a.get("rights")), None)
        music = original(music_asset) if music_asset and p["settings"].get("music") else None
        render_key = fingerprint(
            {
                "input": key,
                "plan": plan,
                "settings": p["settings"],
                "effective_music": music_asset["sha256"] if music else None,
            }
        )
        measurements = {}
        for orientation, name in [("landscape", "가로"), ("portrait", "세로")]:
            log(f"{name} 1080p 렌더링 · 자막·음향·표기 적용")
            target = output / f"{orientation}.mp4"
            marker = cache / f"{orientation}-render.json"
            previous = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
            if not (previous.get("key") == render_key and target.is_file()):
                temp = work / f"{orientation}.mp4"
                rendered = media.render(source, temp, plan, orientation, cancel, info=info, music=music)
                os.replace(temp, target)
                previous = {"key": render_key, "audio_peak_repairs": rendered.get("peak_repairs", [])}
                atomic_json(marker, previous)
            if previous.get("audio_peak_repairs"):
                repair_log.append({
                    "stage": "encoded_audio_peak", "orientation": orientation,
                    "attempts": previous["audio_peak_repairs"],
                })
            measurements[orientation] = {
                "media": media.probe(target),
                "loudness": cache_json(
                    cache, f"{orientation}-loudness", render_key, lambda: media.loudness(target, cancel)
                ),
            }
            (output / f"{orientation}.srt").write_text(subtitles.to_srt(mapped), encoding="utf-8-sig")
        log("출력물 독립 검수 · 음성 재전사·공식 근거·측정 대조")
        log("화면 글자 로컬 OCR · 원본·가로·세로 표본 대조")
        screen_text = {}
        for label, path, sample_cues, sample_duration in [
            ("source", source, cues, info["duration"]),
            ("landscape", output / "landscape.mp4", mapped, duration),
            ("portrait", output / "portrait.mp4", mapped, duration),
        ]:
            ocr_key = key if label == "source" else render_key
            try:
                screen_text[label] = cache_json(
                    cache,
                    label + "-ocr",
                    ocr_key,
                    lambda path=path, sample_cues=sample_cues, sample_duration=sample_duration: ocr.sample(
                        path, ocr.sample_times(sample_cues, sample_duration), work, cancel
                    ),
                )
            except media.Cancelled:
                raise
            except Exception as error:
                screen_text[label] = {"available": False, "samples": [], "scope": str(error)[-600:]}
        screen_text["source"] = retained_source_ocr(screen_text["source"], kept)
        ai_reviewed = False
        independent_issues, summaries = [], []
        if ai["asr"]["ready"] and ai["llm"]["ready"] and not ai_error:
            try:
                rendered_wav = work / "rendered.wav"
                media.audio_wav(output / "landscape.mp4", rendered_wav, cancel)
                output_raw = cache_json(
                    cache,
                    "rendered-transcript",
                    render_key,
                    lambda: adapters.transcribe(rendered_wav, work / "review-transcript", cancel, log),
                )
                review_attempts = 0
                with adapters.LocalLLM(cancel, work, log) as llm:
                    for window in review_windows(raw, output_raw, mapped, kept, duration):
                        if cancel.is_set():
                            raise media.Cancelled()
                        start, end = window["start"], window["end"]
                        payload = {
                            **window,
                            "official_documents": official[:7000],
                            "measurements": measurements,
                            "publish_copy": metadata,
                            "editing": {
                                "segments": kept,
                                "exclusions": exclusions,
                                "duplicates_removed": duplicates,
                                "preserved_ranges": preserved,
                            },
                            "screen_text": {
                                label: {
                                    "scope": result["scope"],
                                    "samples": [
                                        sample for sample in result["samples"] if start <= sample["time"] <= end
                                    ][:8],
                                }
                                for label, result in screen_text.items()
                            },
                            "visual_limit": "모델은 직접 화면을 보지 못합니다. OCR은 표본이며 낮은 신뢰도 추출을 사실로 단정하지 마세요.",
                        }
                        result = llm.review(payload)
                        while not result["passed"] and review_attempts < 2:
                            exact = review.exact_recheck_evidence(
                                result["issues"],
                                official,
                                " ".join(x["text"] for x in raw),
                                " ".join(x["text"] for x in output_raw),
                            )
                            if not exact:
                                break
                            review_attempts += 1
                            log(f"공식 근거 교차 확인 후 독립 재검수 {review_attempts}/2", "\n".join(exact))
                            repair_log.append(
                                {
                                    "stage": "independent_review",
                                    "attempt": review_attempts,
                                    "previous_issues": result["issues"],
                                    "exact_official_and_audio_evidence": exact,
                                }
                            )
                            result = llm.review(
                                {
                                    **payload,
                                    "prior_review_to_check": result,
                                    "exact_matches_in_official_original_and_output": exact,
                                }
                            )
                        summaries.append(result["summary"])
                        independent_issues.extend(
                            subtitles.issue(
                                "ai_review",
                                i["message"],
                                max(0, min(duration, i["time"])),
                                i["severity"],
                                i["evidence"],
                            )
                            for i in result["issues"]
                        )
                        if not result["passed"] and not any(i["severity"] == "blocker" for i in result["issues"]):
                            independent_issues.append(
                                subtitles.issue(
                                    "ai_uncertain",
                                    "AI 검수가 내용을 승인하지 못했습니다.",
                                    start,
                                    "blocker",
                                    result["summary"],
                                )
                            )
                ai_reviewed = True
            except media.Cancelled:
                raise
            except Exception as error:
                ai_error = str(error)[-1400:]
                log("독립 AI 검수 미완료 · 배포 차단", ai_error)
        report = review.rule_review(mapped, official, p["assets"], duration, ai_reviewed)
        report.update(
            measurements=measurements,
            source_quality=quality,
            audio_phase=phase,
            ai_summaries=summaries,
            repairs=repair_log,
            ai_error=ai_error,
            fingerprint=render_key,
            original_hashes_verified=True,
            screen_ocr=screen_text,
            created=now(),
        )
        report["issues"].extend(independent_issues)
        for label, result in screen_text.items():
            if not result["available"]:
                report["issues"].append(
                    subtitles.issue(
                        "ocr_unavailable", f"{label}: OCR 보조 검사 미완료. 설치 상태와 전구간 화면을 확인하세요."
                    )
                )
            for sample in result["samples"]:
                for fact in review.facts(sample["text"]):
                    if not review.fact_supported(fact, official):
                        report["issues"].append(
                            subtitles.issue(
                                "screen_fact",
                                f"{label} 화면에서 공식 근거와 다른 숫자·날짜 추출: {fact}",
                                sample["time"],
                                "blocker" if sample["reliable"] else "warning",
                                f"OCR 신뢰도 {sample['confidence']} · {sample['evidence_status']}",
                            )
                        )
        for fact in review.facts(metadata["title"] + " " + metadata["description"]):
            if not review.fact_supported(fact, official):
                report["issues"].append(
                    subtitles.issue("copy_fact", f"게시 문구의 공식 근거가 부족합니다: {fact}", 0, "blocker")
                )
        if len(official) > 7000 or len(mapped) > 180:
            report["issues"].append(
                subtitles.issue(
                    "context_limit",
                    "AI 문맥 한도를 넘는 자료가 있습니다. 핵심 공식 문서로 줄여 다시 실행하세요.",
                    0,
                    "blocker",
                )
            )
        if min(info["width"], info["height"]) < 1080:
            report["issues"].append(
                subtitles.issue(
                    "source_resolution", "원본이 1080p 미만입니다. 1080p 출력은 확대 변환이며 세부 복원이 아닙니다."
                )
            )
        if quality["edge_variance"] < 80:
            report["issues"].append(
                subtitles.issue(
                    "soft_source", "원본이 흐리거나 단순한 화면일 수 있습니다. 압축·선명도를 직접 확인하세요."
                )
            )
        for asset in p["assets"]:
            if asset["kind"] == "photo" and asset.get("width", 9999) < 1000:
                report["issues"].append(subtitles.issue("small_photo", f"작은 사진 확대 주의: {asset['name']}"))
        if phase.get("mono_cancellation"):
            report["issues"].append(
                subtitles.issue(
                    "mono_cancellation",
                    "모노 합산 시 소리가 크게 상쇄됩니다. 원본 오디오 수정이 필요합니다.",
                    0,
                    "blocker",
                )
            )
        if abs(phase.get("balance_db", 0)) > 12:
            report["issues"].append(
                subtitles.issue("audio_balance", "좌우 음량 차이가 큽니다. 스테레오 관계는 보존했습니다.")
            )
        for orientation, measurement in measurements.items():
            audio = measurement["loudness"]
            try:
                integrated = float((audio or {}).get("input_i", "nan"))
                true_peak = float((audio or {}).get("input_tp", "nan"))
                measured = math.isfinite(integrated) and math.isfinite(true_peak)
            except (TypeError, ValueError):
                measured = False
            if not measured:
                report["issues"].append(
                    subtitles.issue("audio_unmeasured", f"{orientation}: 음량을 검증하지 못했습니다.", 0, "blocker")
                )
            else:
                if abs(integrated + 16) > 1:
                    report["issues"].append(
                        subtitles.issue(
                            "loudness", f"{orientation}: 음량 {audio['input_i']} LUFS, 목표 -16 LUFS와 차이가 있습니다."
                        )
                    )
                if true_peak > -1.5:
                    report["issues"].append(
                        subtitles.issue(
                            "true_peak",
                            f"{orientation}: 최대 true peak {audio['input_tp']} dBTP, 목표 초과.",
                            0,
                            "blocker",
                        )
                    )
        report["issues"].append(
            subtitles.issue(
                "playback_required", "가로·세로 영상과 소리를 실제 재생한 뒤 재생 확인을 완료하세요.", 0, "blocker"
            )
        )
        report["release_allowed"] = review.release_allowed(report)
        media.cover(output / "landscape.mp4", work / "cover.png", cancel)
        os.replace(work / "cover.png", output / "cover.png")
        atomic_json(output / "publish-copy.json", metadata)
        atomic_json(output / "review-report.json", report)
        (output / "publish-copy.txt").write_text(
            metadata["title"] + "\n\n" + metadata["description"] + "\n\n" + " ".join(metadata["tags"]),
            encoding="utf-8-sig",
        )
        with (output / "sources.csv").open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["자료명", "종류", "출처", "권한확인", "공식자료", "SHA256"])
            for asset in p["assets"]:
                writer.writerow(
                    [
                        self.csv_cell(asset["name"]),
                        asset["kind"],
                        self.csv_cell(asset["source"]),
                        asset["rights"],
                        asset.get("official", False),
                        asset["sha256"],
                    ]
                )
        atomic_json(
            output / "edit-log.json",
            {
                "events": p["events"],
                "repairs": repair_log,
                "exclusions": exclusions,
                "duplicates_removed": duplicates,
                "preserved_ranges": preserved,
                "engine": VERSION,
            },
        )
        p.update(
            status="reviewed",
            stage="검수본 준비 완료",
            review=report,
            plan=plan,
            metadata=metadata,
            render_fingerprint=render_key,
        )
        self.store.save(p)

    @staticmethod
    def csv_cell(value):
        return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value

    @staticmethod
    def make_card(text, path):
        from PIL import Image, ImageDraw, ImageFont

        image = Image.new("RGB", (760, 440), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(str(media.font_path()), 42) if media.font_path() else ImageFont.load_default()
        small = ImageFont.truetype(str(media.font_path()), 25) if media.font_path() else ImageFont.load_default()
        draw.rectangle((0, 0, 12, 440), fill="#cf3343")
        draw.text((40, 38), "공식 자료 안내", font=small, fill="#536174")
        lines = subtitles.semantic_chunks(text, 14)
        if len(lines) > 4:
            font = ImageFont.truetype(str(media.font_path()), 30) if media.font_path() else ImageFont.load_default()
            lines = subtitles.semantic_chunks(text, 20)
        draw.multiline_text((40, 100), "\n".join(lines), font=font, fill="#12233e", spacing=12)
        image.save(path)


def export_bundle(store, pid, kind):
    p = store.get(pid)
    if p["status"] != "reviewed" or not p.get("review"):
        raise ValueError("완료된 검수본이 없습니다.")
    if kind == "release" and not review.release_allowed(p["review"]):
        raise ValueError("중요 미확인 항목이 남아 있어 배포용 내보내기가 차단되었습니다.")
    base = store.path(pid) / "output"
    names = [
        "landscape.mp4",
        "portrait.mp4",
        "landscape.srt",
        "portrait.srt",
        "cover.png",
        "publish-copy.txt",
        "publish-copy.json",
        "sources.csv",
        "edit-plan.json",
        "edit-log.json",
        "review-report.json",
    ]
    target = base / f"{kind}-bundle.zip"
    temp = target.with_suffix(".tmp")
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in names:
            if (base / name).is_file():
                # Do not leak local absolute asset paths into shared edit plans.
                if name == "edit-plan.json":
                    plan = json.loads((base / name).read_text(encoding="utf-8"))
                    for overlay in plan.get("overlays", []):
                        overlay.pop("path", None)
                    archive.writestr(name, json.dumps(plan, ensure_ascii=False, indent=2))
                else:
                    archive.write(base / name, name)
        # Cut list for Final Cut Pro, Premiere Pro and DaVinci Resolve. Names only, never local paths.
        plan = p.get("plan")
        video = next((a for a in p.get("assets", []) if a["kind"] == "video"), None)
        if plan and video and p.get("media"):
            for name, text in nle.files(plan, p["media"], video["name"], p.get("title")).items():
                archive.writestr(f"편집파일/{name}", text)
        archive.writestr(
            "READ-ME.txt",
            "검수용 묶음 · 미확인 항목이 있어 게시 승인이 아닙니다."
            if kind == "review"
            else "배포 준비 묶음 · 최종 게시 책임은 담당자에게 있습니다. 개인정보와 사용 범위를 확인하세요.",
        )
    os.replace(temp, target)
    return target
