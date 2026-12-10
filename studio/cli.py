"""Terminal client: every mutation goes through the same localhost API as the UI."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlparse

import httpx


def parser():
    cli = argparse.ArgumentParser(description="공공영상 제작소 0.1 · 실행 중인 로컬 서버의 터미널 클라이언트")
    cli.add_argument("--server", default="http://127.0.0.1:8765")
    cli.add_argument("--json", action="store_true", help="기계가 읽을 수 있는 JSON 출력")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="설치 및 서버 상태")
    commands.add_parser("projects", help="저장된 프로젝트 목록")
    create = commands.add_parser("create", help="프로젝트 생성")
    create.add_argument("--title", required=True)
    upload = commands.add_parser("import", help="로컬 파일 업로드")
    upload.add_argument("id")
    upload.add_argument("files", nargs="+")
    upload.add_argument("--source", default="")
    upload.add_argument("--rights", action="store_true", help="해당 자료의 사용 권한을 확인함")
    upload.add_argument("--official", action="store_true", help="해당 문서의 공식 출처를 확인함")
    run = commands.add_parser("run", help="제작·검수 실행")
    run.add_argument("id")
    run.add_argument("--wait", action="store_true", help="검수 완료/오류/취소까지 대기")
    for name in ["cancel", "review"]:
        command = commands.add_parser(name)
        command.add_argument("id")
    export = commands.add_parser("export", help="검수용 또는 배포용 묶음 저장")
    export.add_argument("id")
    export.add_argument("--kind", choices=["review", "release"], default="review")
    export.add_argument("--output", required=True)
    return cli


def local_server(value):
    parsed = urlparse(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("--server는 이 PC의 http://127.0.0.1:<포트> 주소여야 합니다.")
    return value.rstrip("/")


def execute(args, client):
    session = client.get("/api/session")
    session.raise_for_status()
    headers = {"X-Studio-Token": session.json()["token"]}

    def call(method, path, **kwargs):
        response = client.request(method, "/api" + path, headers=headers, **kwargs)
        return response

    if args.command == "status":
        response = call("GET", "/status")
    elif args.command == "projects":
        response = call("GET", "/projects")
    elif args.command == "create":
        response = call("POST", "/projects", json={"title": args.title})
    elif args.command == "import":
        with ExitStack() as stack:
            files = [("files", (Path(path).name, stack.enter_context(Path(path).open("rb")))) for path in args.files]
            response = call(
                "POST",
                f"/projects/{args.id}/assets",
                files=files,
                data={
                    "source": args.source,
                    "rights": str(args.rights).lower(),
                    "official": str(args.official).lower(),
                },
            )
    elif args.command == "run":
        response = call("POST", f"/projects/{args.id}/run")
        if response.is_success and args.wait:
            last_stage = None
            while response.json()["status"] in {"queued", "running", "cancelling"}:
                if not args.json and response.json()["stage"] != last_stage:
                    last_stage = response.json()["stage"]
                    print(last_stage, file=sys.stderr)
                time.sleep(0.75)
                response = call("GET", f"/projects/{args.id}")
                if not response.is_success:
                    break
            if response.is_success and response.json()["status"] != "reviewed":
                return response.json(), 4
    elif args.command == "cancel":
        response = call("POST", f"/projects/{args.id}/cancel")
    elif args.command == "review":
        response = call("GET", f"/projects/{args.id}")
        if response.is_success:
            project = response.json()
            return {
                "id": project["id"],
                "status": project["status"],
                "stage": project["stage"],
                "review": project.get("review"),
            }, 0
    else:
        target = Path(args.output).resolve()
        if target.exists():
            return {"error": "출력 파일이 이미 있습니다. 다른 --output 경로를 지정하세요."}, 1
        with client.stream(
            "GET", f"/api/projects/{args.id}/export", params={"kind": args.kind}, headers=headers
        ) as stream:
            if not stream.is_success:
                stream.read()
                return {"error": stream.json().get("detail", "내보내기 실패")}, 3 if stream.status_code == 409 else 1
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix(target.suffix + ".part")
            try:
                with temp.open("xb") as file:
                    for chunk in stream.iter_bytes(1024 * 1024):
                        file.write(chunk)
                os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
        return {"output": str(target), "kind": args.kind, "bytes": target.stat().st_size}, 0
    if not response.is_success:
        return {"error": response.json().get("detail", "요청 실패"), "http_status": response.status_code}, 1
    return response.json(), 0


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        base = local_server(args.server)
        with httpx.Client(base_url=base, trust_env=False, timeout=600) as client:
            result, code = execute(args, client)
    except KeyboardInterrupt:
        result, code = {"error": "CLI 대기를 종료했습니다. 실행 작업은 cancel 명령으로 취소하세요."}, 130
    except (OSError, ValueError, httpx.HTTPError) as error:
        result, code = {"error": str(error), "hint": "먼저 python -m studio --no-browser 로 로컬 서버를 실행하세요."}, 1
    print(json.dumps(result, ensure_ascii=False, indent=2 if not args.json else None))
    return code


if __name__ == "__main__":
    sys.exit(main())
