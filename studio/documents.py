from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

MAX_TEXT = 120_000


def read_document(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("문서는 20MB 이하여야 합니다.")
    if suffix == ".txt":
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp949")
    elif suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(path)
        if reader.is_encrypted or len(reader.pages) > 150:
            raise ValueError("암호화 PDF 또는 150쪽 초과 문서입니다. 텍스트 문서로 변환하세요.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif suffix in {".docx", ".hwpx"}:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > 3000 or sum(i.file_size for i in infos) > 60 * 1024 * 1024:
                raise ValueError("압축 해제 크기가 과대한 문서입니다.")
            names = (
                ["word/document.xml"]
                if suffix == ".docx"
                else sorted(n for n in archive.namelist() if n.startswith("Contents/section") and n.endswith(".xml"))
            )
            parts = []
            for name in names:
                raw = archive.read(name)
                if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
                    raise ValueError("외부 개체를 포함한 문서는 지원하지 않습니다.")
                root = ET.fromstring(raw)
                parts.extend("".join(node.itertext()) for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "t")
            text = " ".join(parts)
    else:
        raise ValueError("TXT, 텍스트 PDF, DOCX, HWPX만 지원합니다. HWP·스캔 문서는 변환하세요.")
    text = text.strip()
    if not text:
        raise ValueError("문서가 비어 있거나 텍스트를 읽을 수 없습니다. 스캔 문서는 텍스트로 변환하세요.")
    if len(text) > MAX_TEXT:
        raise ValueError("문서 텍스트가 12만 자를 초과합니다. 관련 부분만 나누어 넣으세요.")
    if "\x00" in text:
        raise ValueError("텍스트 문서에 읽을 수 없는 바이너리 데이터가 있습니다.")
    return text
