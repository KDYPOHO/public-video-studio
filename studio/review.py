import re

from .subtitles import issue, validate

FACT = re.compile(
    r"(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일|\d{4}[./-]\d{1,2}[./-]\d{1,2}|\d+(?:[,.]\d+)?\s*(?:억|만|천)?\s*(?:원|명|세|%|개월|시간|년|월|일)"
)


def facts(text):
    return {re.sub(r"\s", "", m.group()) for m in FACT.finditer(text)}


def fact_supported(fact, official_text):
    """Compare complete values; a leading digit must never disappear in a substring match."""
    values = facts(official_text)
    # Captions/OCR may show a complete date component, but never a digit suffix.
    for value in list(values):
        date = re.fullmatch(r"(?:(\d{4})년)?(\d{1,2})월(\d{1,2})일", value)
        if date:
            year, month, day = date.groups()
            values.update({f"{month}월", f"{day}일", f"{month}월{day}일"})
            if year:
                values.add(f"{year}년")
    return fact in values


def exact_recheck_evidence(issues, official, original, output):
    texts = [re.sub(r"\s", "", text) for text in [official, original, output]]
    matches = []
    for item in issues:
        quoted = re.findall(r"['\"‘’“”]([^'\"‘’“”]{8,160})['\"‘’“”]", item["message"] + " " + item.get("evidence", ""))
        for quote in quoted:
            if all(re.sub(r"\s", "", quote) in text for text in texts) and quote not in matches:
                matches.append(quote)
    return matches


def release_allowed(report):
    return bool(report.get("ai_reviewed")) and not any(i["severity"] == "blocker" for i in report.get("issues", []))


def rule_review(cues, official_text, assets, duration, ai_reviewed=False):
    issues = validate(cues, duration)
    for c in cues:
        for fact in facts(c["text"]):
            if not fact_supported(fact, official_text):
                issues.append(
                    issue(
                        "fact_unverified",
                        f"공식 근거에서 확인되지 않은 정보: {fact}",
                        c["start"],
                        "blocker",
                        "자막 수정·공식 증빙 추가·문제 구간 제외 후 재검수하세요.",
                    )
                )
    for asset in assets:
        if not asset.get("rights"):
            issues.append(issue("rights_missing", f"사용 권한 미확인: {asset.get('name', '입력 자료')}", 0, "blocker"))
        if asset.get("kind") == "document" and not asset.get("official"):
            issues.append(issue("source_unofficial", f"공식 출처 미확인: {asset.get('name', '문서')}", 0, "blocker"))
    if not official_text.strip():
        issues.append(issue("official_missing", "대상·신청조건·예외를 대조할 공식 자료가 없습니다.", 0, "blocker"))
    if not ai_reviewed:
        issues.append(
            issue("ai_unreviewed", "독립 AI 검수가 완료되지 않았습니다. 검수본만 내보낼 수 있습니다.", 0, "blocker")
        )
    report = {
        "ai_reviewed": ai_reviewed,
        "issues": issues,
        "limitations": [
            "동일 음성인식 모델의 재검사는 같은 오류를 반복할 수 있습니다.",
            "화면 글자 OCR은 표본 보조 검사입니다. 누락과 오인식이 있어 담당자의 전구간 화면 확인이 필요합니다.",
        ],
    }
    report["release_allowed"] = release_allowed(report)
    return report
