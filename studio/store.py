import hashlib
import json
import os
from pathlib import Path
import re
import threading
from datetime import datetime, timezone
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    path = Path(path)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class ProjectStore:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.owner = None

    def acquire_owner(self):
        handle = (self.root / ".studio.lock").open("a+b")
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            handle.close()
            raise RuntimeError("이 자료 폴더를 사용하는 서버가 이미 실행 중입니다. 기존 창을 사용하세요.") from error
        self.owner = handle

    def release_owner(self):
        if self.owner:
            self.owner.close()
            self.owner = None

    def path(self, pid):
        if not re.fullmatch(r"[a-f0-9]{32}", pid):
            raise ValueError("잘못된 프로젝트 식별자입니다.")
        path = (self.root / pid).resolve()
        if path.parent != self.root:
            raise ValueError("허용하지 않은 경로입니다.")
        return path

    def create(self, title):
        p = {
            "id": uuid4().hex,
            "title": title[:120] or "새 프로젝트",
            "created": now(),
            "updated": now(),
            "status": "draft",
            "stage": "입력 대기",
            "assets": [],
            "events": [],
            "settings": {"trim_silence": True, "music": False},
            "exclusions": [],
            "preserved_ranges": [],
            "review": None,
        }
        base = self.path(p["id"])
        for name in ["originals", "cache", "output", "work"]:
            (base / name).mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            base.chmod(0o700)
        self.save(p)
        return p

    def save(self, p):
        with self.lock:
            p["updated"] = now()
            atomic_json(self.path(p["id"]) / "manifest.json", p)

    def get(self, pid):
        with self.lock:
            return json.loads((self.path(pid) / "manifest.json").read_text(encoding="utf-8"))

    def list(self):
        result = []
        for path in self.root.glob("*/manifest.json"):
            try:
                result.append(self.get(path.parent.name))
            except (ValueError, OSError):
                continue
        return sorted(result, key=lambda p: p["updated"], reverse=True)

    def restore(self):
        for p in self.list():
            if p["status"] in {"running", "queued", "cancelling"}:
                p.update(status="interrupted", stage="이전 실행이 중단되었습니다. 다시 실행할 수 있습니다.")
                self.save(p)
            # Work artifacts are disposable; confirmed cache and original inputs remain.
            for file in (self.path(p["id"]) / "work").glob("*"):
                if file.is_file():
                    file.unlink(missing_ok=True)

    def artifact(self, pid, name):
        if not re.fullmatch(r"[A-Za-z0-9_\-]+\.(mp4|srt|png|jpg|json|csv|txt|zip|md)", name):
            raise ValueError("허용하지 않은 결과물 이름입니다.")
        base = (self.path(pid) / "output").resolve()
        candidate = (base / name).resolve()
        if candidate.parent != base:
            raise ValueError("결과물 경로가 올바르지 않습니다.")
        return candidate
