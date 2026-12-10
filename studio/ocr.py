"""Sampled local OCR. Confidence never grants factual approval."""

import importlib.util
import os
from pathlib import Path

from . import media

DATA = Path(__file__).resolve().parents[1] / "models" / "tessdata"


def ready():
    return (
        importlib.util.find_spec("tesserocr") is not None
        and (DATA / "kor.traineddata").is_file()
        and (DATA / "eng.traineddata").is_file()
    )


def assess(text, confidences, timestamp):
    scores = [c for c in confidences if c >= 0]
    average = sum(scores) / len(scores) if scores else 0
    return {
        "text": text.strip(),
        "time": round(timestamp, 3),
        "confidence": round(average, 1),
        "reliable": bool(scores) and average >= 80 and min(scores) >= 45,
        "evidence_status": "보조 추출 · 사실 승인 근거로 단독 사용 금지",
    }


def sample(source, times, work, cancel):
    if not ready():
        return {"available": False, "samples": [], "scope": "OCR 모델·런타임 설치 필요"}
    import tesserocr
    from PIL import Image

    results = []
    frame = Path(work) / "ocr-frame.png"
    try:
        # Tesseract's Windows narrow-path API cannot open a Korean absolute path.
        with tesserocr.PyTessBaseAPI(path=os.path.relpath(DATA), lang="kor+eng", psm=tesserocr.PSM.SPARSE_TEXT) as api:
            for timestamp in times:
                if cancel.is_set():
                    raise media.Cancelled()
                media.run(
                    [
                        media.ffmpeg(),
                        "-y",
                        "-hide_banner",
                        "-ss",
                        str(timestamp),
                        "-i",
                        source,
                        "-vf",
                        "scale=1920:1920:force_original_aspect_ratio=decrease",
                        "-frames:v",
                        "1",
                        frame,
                    ],
                    cancel,
                )
                with Image.open(frame) as image:
                    api.SetImage(image)
                    api.SetVariable("user_defined_dpi", "150")
                    text = api.GetUTF8Text()
                    result = assess(text, api.AllWordConfidences(), timestamp)
                results.append(result)
        return {"available": True, "samples": results, "scope": f"{len(times)}개 시점 표본 · 전구간 OCR 아님"}
    finally:
        frame.unlink(missing_ok=True)


def sample_times(cues, duration, limit=8):
    mids = [round((c["start"] + c["end"]) / 2, 2) for c in cues]
    if not mids:
        return [min(0.5, duration / 2)]
    if len(mids) <= limit:
        return mids
    return [mids[round(i * (len(mids) - 1) / (limit - 1))] for i in range(limit)]
