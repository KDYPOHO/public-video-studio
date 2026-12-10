from contextlib import asynccontextmanager
import hashlib
import hmac
import os
from pathlib import Path
import secrets
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import VERSION, adapters, media, ocr, review, subtitles
from .documents import read_document
from .pipeline import Jobs, export_bundle
from .store import ProjectStore, atomic_json

ROOT = Path(__file__).resolve().parents[1]
KINDS = {
    ".mp4": "video",
    ".mov": "video",
    ".txt": "document",
    ".pdf": "document",
    ".docx": "document",
    ".hwpx": "document",
    ".jpg": "photo",
    ".jpeg": "photo",
    ".png": "photo",
    ".srt": "subtitle",
    ".wav": "music",
    ".mp3": "music",
    ".m4a": "music",
    ".aac": "music",
}
LIMITS = {
    "video": 2 * 1024**3,
    "document": 20 * 1024**2,
    "photo": 25 * 1024**2,
    "subtitle": 2 * 1024**2,
    "music": 100 * 1024**2,
}
PUBLIC_FILES = {
    "landscape.mp4",
    "portrait.mp4",
    "landscape.srt",
    "portrait.srt",
    "cover.png",
    "publish-copy.json",
    "publish-copy.txt",
    "review-report.json",
}


class Title(BaseModel):
    title: str = Field(default="새 안내 영상", max_length=120)


class AssetEdit(BaseModel):
    source: str = Field(default="", max_length=1000)
    rights: bool = False
    official: bool = False


class Settings(BaseModel):
    trim_silence: bool = True
    music: bool = False


class Cue(BaseModel):
    start: float = Field(ge=0, le=600, allow_inf_nan=False)
    end: float = Field(gt=0, le=600, allow_inf_nan=False)
    text: str = Field(min_length=1, max_length=300)


class Captions(BaseModel):
    cues: list[Cue] = Field(min_length=1, max_length=2000)


class Exclusion(BaseModel):
    start: float = Field(ge=0, le=600, allow_inf_nan=False)
    end: float = Field(gt=0, le=600, allow_inf_nan=False)


class Playback(BaseModel):
    landscape: bool
    portrait: bool
    fingerprint: str


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        maximum = 2300 * 1024 * 1024 if scope.get("path", "").endswith("/assets") else 2 * 1024 * 1024
        headers = dict(scope["headers"])
        try:
            length = int(headers.get(b"content-length", b"0"))
        except ValueError:
            length = maximum + 1
        if length > maximum:
            return await JSONResponse({"detail": "요청 크기가 허용 한도를 초과합니다."}, status_code=413)(
                scope, receive, send
            )
        total = 0

        async def limited_receive():
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > maximum:
                raise HTTPException(413, "업로드 한도를 초과합니다.")
            return message

        return await self.app(scope, limited_receive, send)


def create_app(project_root=None):
    store = ProjectStore(project_root or ROOT / "private" / "projects")
    jobs = Jobs(store)
    token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        store.acquire_owner()
        try:
            store.restore()
            yield
        finally:
            jobs.close()
            store.release_owner()

    app = FastAPI(title="공공영상 제작소", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.store, app.state.jobs = store, jobs
    app.add_middleware(BodyLimit)

    @app.middleware("http")
    async def local_security(request, call_next):
        hostname = request.url.hostname
        if hostname not in {"localhost", "127.0.0.1", "::1"}:
            return JSONResponse({"detail": "이 PC의 localhost에서만 열 수 있습니다."}, status_code=403)
        origin = request.headers.get("origin")
        if origin:
            parsed = urlparse(origin)
            if parsed.scheme != request.url.scheme or parsed.netloc != request.url.netloc:
                return JSONResponse({"detail": "외부 출처의 요청을 허용하지 않습니다."}, status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "외부 사이트의 요청을 허용하지 않습니다."}, status_code=403)
        if request.url.path.startswith("/api/") and request.url.path != "/api/session":
            supplied = request.headers.get("x-studio-token") or request.cookies.get("studio_session", "")
            if not hmac.compare_digest(supplied, token):
                return JSONResponse({"detail": "세션이 만료되었습니다. 화면을 새로고침하세요."}, status_code=401)
            if request.method not in {"GET", "HEAD"} and not hmac.compare_digest(
                request.headers.get("x-studio-token", ""), token
            ):
                return JSONResponse({"detail": "요청 토큰이 필요합니다."}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ValueError)
    async def value_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(FileNotFoundError)
    async def not_found(request, error):
        return JSONResponse({"detail": "프로젝트 또는 파일을 찾을 수 없습니다."}, status_code=404)

    def editable(pid):
        if jobs.active(pid):
            raise HTTPException(409, "작업을 취소하거나 완료된 뒤 수정하세요.")
        return store.get(pid)

    def invalidate(p):
        p.update(status="draft", stage="입력이 변경되었습니다. 다시 실행하세요.", review=None, playback_confirmed=False)
        store.save(p)

    @app.get("/api/session")
    def session():
        response = JSONResponse({"token": token})
        response.set_cookie("studio_session", token, httponly=True, samesite="strict", path="/api")
        return response

    @app.get("/api/status")
    def status():
        return {
            "version": VERSION,
            "models": adapters.installation(),
            "external_inference": False,
            "platform": os.name,
            "font_ready": media.font_path() is not None,
            "ocr_ready": ocr.ready(),
            "installation_guide": "docs/설치및사용.md",
            "support": "Windows 검증 진행 · Apple Silicon Mac 미검증",
        }

    @app.get("/api/projects")
    def projects():
        return [
            {"id": p["id"], "title": p["title"], "status": p["status"], "updated": p["updated"]} for p in store.list()
        ]

    @app.post("/api/projects")
    def create(body: Title):
        return store.create(body.title)

    @app.get("/api/projects/{pid}")
    def project(pid: str):
        return store.get(pid)

    @app.post("/api/projects/{pid}/assets")
    async def upload(pid: str, request: Request):
        p = editable(pid)
        form = await request.form(max_files=20, max_fields=10, max_part_size=20 * 1024 * 1024)
        files = form.getlist("files")
        if not files or len(files) + len(p["assets"]) > 20:
            raise HTTPException(400, "파일은 1~20개까지 넣을 수 있습니다.")
        source = str(form.get("source", "")).strip()[:1000]
        rights, official = form.get("rights") == "true", form.get("official") == "true"
        added, saved_paths = [], []
        try:
            for upload_file in files:
                name = upload_file.filename or ""
                if not name or "/" in name or "\\" in name or any(ord(c) < 32 for c in name):
                    raise ValueError("파일 이름에 허용하지 않은 문자가 있습니다.")
                ext = Path(name).suffix.lower()
                kind = KINDS.get(ext)
                if not kind:
                    raise ValueError(f"지원하지 않는 파일 형식입니다: {ext}. HWP·스캔은 텍스트 문서로 변환하세요.")
                if kind in {"video", "subtitle", "music"} and any(a["kind"] == kind for a in p["assets"] + added):
                    raise ValueError(f"{kind} 파일은 한 개만 넣을 수 있습니다. 기존 입력을 먼저 제거하세요.")
                aid = uuid4().hex
                target = store.path(pid) / "originals" / (aid + ext)
                temp = target.with_suffix(ext + ".upload")
                saved_paths.append(temp)
                h, size = hashlib.sha256(), 0
                with temp.open("wb") as out:
                    while chunk := await upload_file.read(1024 * 1024):
                        size += len(chunk)
                        if size > LIMITS[kind]:
                            raise ValueError(f"{name}: {LIMITS[kind] // 1024**2}MB 한도를 초과합니다.")
                        h.update(chunk)
                        out.write(chunk)
                if not size:
                    raise ValueError(f"{name}: 빈 파일입니다.")
                os.replace(temp, target)
                saved_paths.append(target)
                details = {}
                if kind == "video":
                    details = media.probe(target)
                    if details["duration"] > 600.1:
                        raise ValueError("영상은 10분 이하여야 합니다.")
                elif kind == "document":
                    details["text_characters"] = len(read_document(target))
                elif kind == "photo":
                    from PIL import Image

                    with Image.open(target) as img:
                        if img.width * img.height > 60_000_000:
                            raise ValueError("사진이 6천만 화소를 초과합니다.")
                        details.update(width=img.width, height=img.height)
                        img.verify()
                elif kind == "subtitle":
                    details["cue_count"] = len(subtitles.parse_srt(target.read_text(encoding="utf-8-sig")))
                asset = {
                    "id": aid,
                    "name": name,
                    "stored_name": target.name,
                    "kind": kind,
                    "size": size,
                    "sha256": h.hexdigest(),
                    "source": source,
                    "rights": rights,
                    "official": official if kind == "document" else False,
                    **details,
                    "file_access": {"readable": os.access(target, os.R_OK), "storage": "local private/projects"},
                }
                if os.name != "nt":
                    target.chmod(0o600)
                added.append(asset)
            p["assets"].extend(added)
            invalidate(p)
            return p
        except Exception:
            for path in saved_paths:
                path.unlink(missing_ok=True)
            raise
        finally:
            await form.close()

    @app.patch("/api/projects/{pid}/assets/{aid}")
    def asset_edit(pid: str, aid: str, body: AssetEdit):
        p = editable(pid)
        asset = next((a for a in p["assets"] if a["id"] == aid), None)
        if not asset:
            raise HTTPException(404, "입력 자료를 찾을 수 없습니다.")
        if body.official and not body.source.strip():
            raise ValueError("공식 자료의 발행기관·문서명 등 출처를 적어 주세요.")
        asset.update(body.model_dump())
        invalidate(p)
        return p

    @app.delete("/api/projects/{pid}/assets/{aid}")
    def asset_remove(pid: str, aid: str):
        p = editable(pid)
        asset = next((a for a in p["assets"] if a["id"] == aid), None)
        if not asset:
            raise HTTPException(404, "입력 자료를 찾을 수 없습니다.")
        p.setdefault("archived_assets", []).append(asset)
        p["assets"].remove(asset)
        p.pop("caption_override", None)
        if asset["kind"] == "video":
            for field in ["media", "source_cues", "source_transcript"]:
                p.pop(field, None)
            p["exclusions"], p["preserved_ranges"] = [], []
        invalidate(p)
        return p

    @app.put("/api/projects/{pid}/settings")
    def settings(pid: str, body: Settings):
        p = editable(pid)
        p["settings"] = body.model_dump()
        invalidate(p)
        return p

    @app.post("/api/projects/{pid}/run")
    def start(pid: str):
        jobs.start(pid)
        return store.get(pid)

    @app.post("/api/projects/{pid}/cancel")
    def cancel(pid: str):
        jobs.cancel(pid)
        return store.get(pid)

    @app.put("/api/projects/{pid}/subtitles")
    def captions(pid: str, body: Captions):
        p = editable(pid)
        cues = [dict(c.model_dump(), timing="supplied") for c in body.cues]
        duration = p.get("media", {}).get("duration", 600)
        errors = [i for i in subtitles.validate(cues, duration) if i["severity"] == "blocker"]
        if errors:
            raise ValueError("; ".join(i["message"] for i in errors[:4]))
        p["caption_override"] = cues
        invalidate(p)
        return p

    def original_range(p, body):
        video = next((a for a in p["assets"] if a["kind"] == "video"), {})
        duration = p.get("media", {}).get("duration", video.get("duration", 0))
        if body.end <= body.start or body.end > duration:
            raise ValueError("원본 시간 범위를 확인하세요.")

    def expanded_exclusions(p, items):
        return subtitles.expand_exclusions(items, p.get("source_transcript", []) + p.get("source_cues", []))

    @app.post("/api/projects/{pid}/preserve")
    def preserve(pid: str, body: Exclusion):
        p = editable(pid)
        original_range(p, body)
        if subtitles.overlaps(body.start, body.end, expanded_exclusions(p, p["exclusions"])):
            raise ValueError("보존 구간과 명시적 제외 구간이 겹칩니다. 제외 구간을 먼저 수정하세요.")
        p.setdefault("preserved_ranges", []).append(body.model_dump())
        invalidate(p)
        return p

    @app.delete("/api/projects/{pid}/preserve")
    def clear_preserved(pid: str):
        p = editable(pid)
        p["preserved_ranges"] = []
        invalidate(p)
        return p

    @app.post("/api/projects/{pid}/exclude")
    def exclude(pid: str, body: Exclusion):
        p = editable(pid)
        original_range(p, body)
        expanded = expanded_exclusions(p, [body.model_dump()])
        if any(subtitles.overlaps(x["start"], x["end"], p.get("preserved_ranges", [])) for x in expanded):
            raise ValueError("보존 구간과 명시적 제외 구간이 겹칩니다. 보존 구간을 먼저 수정하세요.")
        p["exclusions"].append(body.model_dump())
        invalidate(p)
        return p

    @app.delete("/api/projects/{pid}/exclude")
    def clear_exclusions(pid: str):
        p = editable(pid)
        p["exclusions"] = []
        invalidate(p)
        return p

    @app.post("/api/projects/{pid}/playback")
    def playback(pid: str, body: Playback):
        p = editable(pid)
        if not p.get("review") or body.fingerprint != p.get("render_fingerprint"):
            raise HTTPException(409, "현재 검수본을 재생한 뒤 확인하세요.")
        if not body.landscape or not body.portrait:
            raise ValueError("가로·세로 영상과 음향을 모두 재생 확인해야 합니다.")
        report = p["review"]
        report["issues"] = [i for i in report["issues"] if i["code"] != "playback_required"]
        report["release_allowed"] = review.release_allowed(report)
        p["playback_confirmed"] = True
        atomic_json(store.path(pid) / "output" / "review-report.json", report)
        store.save(p)
        return p

    @app.get("/api/projects/{pid}/files/{name}")
    def artifact(pid: str, name: str):
        if name not in PUBLIC_FILES:
            raise HTTPException(404, "노출하지 않는 파일입니다.")
        path = store.artifact(pid, name)
        if not path.is_file():
            raise HTTPException(404, "아직 결과물이 없습니다.")
        return FileResponse(path)

    @app.get("/api/projects/{pid}/export")
    def export(pid: str, kind: str = "review"):
        if kind not in {"review", "release"}:
            raise HTTPException(400, "내보내기 종류가 올바르지 않습니다.")
        if jobs.active(pid):
            raise HTTPException(409, "실행이 끝난 뒤 내보내세요.")
        try:
            path = export_bundle(store, pid, kind)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return FileResponse(path, filename=f"public-video-{pid[:8]}-{kind}.zip", media_type="application/zip")

    dist = ROOT / "app" / "dist"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="static")

    @app.get("/")
    def index():
        if (dist / "index.html").is_file():
            return FileResponse(dist / "index.html")
        return JSONResponse(
            {"detail": "UI 빌드가 필요합니다. app에서 npm install 후 npm run build를 실행하세요."}, status_code=503
        )

    return app
