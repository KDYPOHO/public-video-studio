import re

CAPTION_LINE_CHARS = 18


def issue(code, message, time=0, severity="warning", evidence=""):
    return {"code": code, "message": message, "time": round(float(time), 3), "severity": severity, "evidence": evidence}


def parse_srt(text):
    cues = []
    stamp = r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
    pattern = re.compile(stamp + r"\s*-->\s*" + stamp)
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        match = pattern.search(block)
        if not match:
            continue
        values = list(map(int, match.groups()))

        def seconds(v):
            return v[0] * 3600 + v[1] * 60 + v[2] + v[3] / 1000

        caption = re.sub(r"<[^>]+>", "", block[match.end() :].strip())
        if caption:
            cues.append(
                {"start": seconds(values[:4]), "end": seconds(values[4:]), "text": caption, "timing": "supplied"}
            )
    if not cues:
        raise ValueError("SRT에서 유효한 자막을 읽지 못했습니다.")
    return cues


def stamp(seconds, ass=False):
    value = max(0, round(seconds * (100 if ass else 1000)))
    unit = 100 if ass else 1000
    h, rem = divmod(value, 3600 * unit)
    m, rem = divmod(rem, 60 * unit)
    s, frac = divmod(rem, unit)
    return f"{h}:{m:02}:{s:02}.{frac:02}" if ass else f"{h:02}:{m:02}:{s:02},{frac:03}"


def to_srt(cues):
    return (
        "\n\n".join(f"{i + 1}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}" for i, c in enumerate(cues))
        + "\n"
    )


def semantic_chunks(text, max_chars=23):
    # Bind dates, numbers and units before line breaking. Never split an eojeol.
    text = re.sub(r"\s+", " ", text).strip()

    def bind(m):
        return m.group(1) + "\u00a0" + m.group(2)

    protected = re.sub(r"(\d+(?:[.,]\d+)?(?:만|억|천)?)\s+(원|명|세|개|개월|년|월|일|시|분|퍼센트|%)", bind, text)
    protected = re.sub(r"(\d+년)\s+(\d+월)", bind, protected)
    protected = re.sub(r"(\d+월)\s+(\d+일)", bind, protected)

    def bind_phrase(match):
        phrase = match.group()
        # Keep common predicate/negation units together without creating new overflow.
        return phrase.replace(" ", "\u00a0") if len(phrase) <= max_chars else phrase

    for pattern in (r"\S+\s+수\s+(?:있|없)\S*", r"\S+기\s+바랍\S*", r"\S+지\s+(?:않|못)\S*"):
        protected = re.sub(pattern, bind_phrase, protected)
    words = protected.split(" ")
    chunks, current = [], ""
    for word in words:
        if current and len(current) + len(word) + 1 > max_chars:
            chunks.append(current.replace("\u00a0", " "))
            current = ""
        current = (current + " " + word).strip()
        if re.search(r"[.!?。？！]$", word) or (len(current) >= 12 and re.search(r"[,;:]$", word)):
            chunks.append(current.replace("\u00a0", " "))
            current = ""
    if current:
        chunks.append(current.replace("\u00a0", " "))
    return chunks


def make_cues(segments, duration):
    cues = []
    for seg in segments:
        start, end = max(0, seg["start"]), min(duration, seg["end"])
        if end <= start or not seg.get("text", "").strip():
            continue
        # Choose sequential lines before aligning words; ASS and SRT share these cues.
        chunks = semantic_chunks(seg["text"], CAPTION_LINE_CHARS)
        total = sum(len(c.replace(" ", "")) for c in chunks)
        words = seg.get("words", [])
        aligned = "".join(w.get("text", "") for w in words).replace(" ", "")
        joined = "".join(chunks).replace(" ", "")
        use_words = bool(words) and aligned == joined and all(w["end"] > w["start"] >= start for w in words)
        offset, cursor = 0, start
        for chunk in chunks:
            length = len(chunk.replace(" ", ""))
            boundary = start + (end - start) * (offset + length) / max(total, 1)
            if use_words:
                cumulative = 0
                hits = []
                for word in words:
                    count = len(word["text"].replace(" ", ""))
                    if cumulative < offset + length and cumulative + count > offset:
                        hits.append(word)
                    cumulative += count
                if hits:
                    cursor = max(cursor, hits[0]["start"])
                    boundary = min(end, hits[-1]["end"])
            if boundary > cursor:
                cues.append(
                    {
                        "start": round(cursor, 3),
                        "end": round(boundary, 3),
                        "text": chunk,
                        "timing": "word" if use_words else seg.get("timing", "estimated"),
                    }
                )
            offset += length
            cursor = boundary
    return cues


def display_lines(text):
    # The narrower portrait layout fits 18 full-width glyphs with outline padding.
    # Explicit line breaks are preserved; ASS must never invent a third line.
    return [chunk for line in text.splitlines() for chunk in semantic_chunks(line, CAPTION_LINE_CHARS)]


def validate(cues, duration):
    issues = []
    last_end = 0
    estimated = False
    for c in cues:
        start, end = c["start"], c["end"]
        if start < 0 or end > duration + 0.08 or end <= start:
            issues.append(issue("caption_boundary", "자막 시간이 영상 범위를 벗어납니다.", start, "blocker"))
        if start < last_end - 0.01:
            issues.append(issue("caption_overlap", "자막 표시 시간이 겹칩니다.", start, "blocker"))
        length = len(re.sub(r"\s", "", c["text"]))
        if length / max(0.01, end - start) > 12:
            issues.append(issue("caption_speed", "자막 읽기 속도가 빠릅니다(초당 12자 초과).", start))
        if end - start < 0.7:
            issues.append(issue("caption_short", "자막 표시 시간이 0.7초보다 짧습니다.", start))
        lines = display_lines(c["text"])
        if len(lines) > 2 or any(len(line) > CAPTION_LINE_CHARS for line in lines):
            issues.append(
                issue(
                    "caption_length", "자막은 안전폭 안에서 최대 두 줄입니다. 문장을 나누어 주세요.", start, "blocker"
                )
            )
        estimated |= c.get("timing", "estimated") == "estimated"
        last_end = max(last_end, end)
    if estimated:
        issues.append(issue("caption_estimated", "일부 자막은 문장 길이로 추정한 시간입니다. 음성 동기를 확인하세요."))
    return issues


def overlaps(start, end, ranges):
    return any(item["start"] < end and item["end"] > start for item in ranges)


def expand_exclusions(exclusions, utterances):
    expanded = []
    for item in exclusions:
        start, end = item["start"], item["end"]
        while True:
            hits = [c for c in utterances if c["start"] < end and c["end"] > start]
            bounds = (min([start] + [c["start"] for c in hits]), max([end] + [c["end"] for c in hits]))
            if bounds == (start, end):
                break
            start, end = bounds
        expanded.append({"start": start, "end": end})
    return expanded


def conservative_segments(duration, cues, silences, exclusions, preserved_ranges=(), duplicates=()):
    for item in preserved_ranges:
        if not 0 <= item["start"] < item["end"] <= duration:
            raise ValueError("보존 구간의 원본 시간 범위를 확인하세요.")
        if overlaps(item["start"], item["end"], exclusions):
            raise ValueError("보존 구간과 명시적 제외 구간이 겹칩니다. 둘 중 하나를 수정하세요.")
    cuts = []
    for start, end in silences:
        if end - start >= 2 and not any(c["start"] < end and c["end"] > start for c in cues):
            cuts.append((max(0, start + 0.4), min(duration, end - 0.4)))
    cuts.extend((max(0, x["start"]), min(duration, x["end"])) for x in duplicates)
    cuts = [(start, end) for start, end in cuts if not overlaps(start, end, preserved_ranges)]
    cuts.extend((max(0, x["start"]), min(duration, x["end"])) for x in exclusions)
    merged = []
    for start, end in sorted(cuts):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    kept, cursor = [], 0
    for start, end in merged:
        if start > cursor:
            kept.append({"start": round(cursor, 3), "end": round(start, 3)})
        cursor = end
    if cursor < duration:
        kept.append({"start": round(cursor, 3), "end": round(duration, 3)})
    if not kept:
        raise ValueError("모든 구간을 제외할 수 없습니다.")
    return kept


def duplicate_cuts(segments):
    cuts = []
    protected = re.compile(r"않|아니|못|불가|제외|예외|다만|단[, ]|정정|취소|하지만|반면|또는|경우|조건|대신|일부|\d")
    for index in range(1, len(segments)):
        previous, current = segments[index - 1], segments[index]
        text = current["text"].strip()
        context = " ".join(x["text"] for x in segments[max(0, index - 2) : index + 2])
        if (
            len(text) >= 8
            and re.search(r"[.!?]$", text)
            and re.sub(r"\s+", "", text) == re.sub(r"\s+", "", previous["text"])
            and not protected.search(context)
            and -0.05 <= current["start"] - previous["end"] <= 1.5
            and current["end"] - current["start"] >= 0.8
        ):
            cuts.append(
                {"start": current["start"], "end": current["end"], "reason": "연속 완전 동일 문장", "text": text}
            )
    return cuts


def remap_cues(cues, segments):
    mapped, offset = [], 0.0
    for seg in segments:
        for c in cues:
            # A partial caption could conceal a negation or condition: only whole cues survive.
            if c["start"] >= seg["start"] - 0.01 and c["end"] <= seg["end"] + 0.01:
                mapped.append(
                    {
                        **c,
                        "source_start": c["start"],
                        "source_end": c["end"],
                        "start": round(offset + c["start"] - seg["start"], 3),
                        "end": round(offset + c["end"] - seg["start"], 3),
                    }
                )
        offset += seg["end"] - seg["start"]
    return mapped


def ass(cues, orientation, font="Malgun Gothic"):
    w, h = (1920, 1080) if orientation == "landscape" else (1080, 1920)
    size, margin = (54, 74) if orientation == "landscape" else (48, 290)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},&H00FFFFFF,&H00FFFFFF,&H60101525,&H60101525,-1,0,0,0,100,100,0,0,3,12,0,2,85,85,{margin},1
Style: Credit,{font},22,&HA0FFFFFF,&H00FFFFFF,&H90000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,9,42,42,38,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 1,0:00:00.00,9:59:59.00,Credit,,0,0,0,,강동엽
"""
    for c in cues:
        lines = display_lines(c["text"])
        if len(lines) > 2 or any(len(line) > CAPTION_LINE_CHARS for line in lines):
            raise ValueError("자막은 안전폭 안에서 최대 두 줄이어야 합니다.")
        text = "\n".join(lines).replace("\\", "＼").replace("{", "｛").replace("}", "｝").replace("\n", "\\N")
        text = re.sub(r"(\d+(?:년|월|일|만 원|원|%))", r"{\\c&H9BDCFF&}\1{\\c&HFFFFFF&}", text)
        header += f"Dialogue: 2,{stamp(c['start'], True)},{stamp(c['end'], True)},Default,,0,0,0,,{text}\n"
    return header
