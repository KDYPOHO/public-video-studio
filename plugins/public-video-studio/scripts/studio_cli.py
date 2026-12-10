#!/usr/bin/env python3
"""Standalone stdlib client for the public-video-studio localhost API."""

import argparse
from datetime import datetime
from http.client import HTTPException
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


SERVER = 'http://127.0.0.1:8765'
LOCAL_REVIEW_URL = SERVER + '/'
LOCAL_REVIEW_HINT = '상세 내용·원문·출처·파일명은 로컬 웹 화면에서 해당 프로젝트를 선택해 확인하세요.'
STAGES = {
    'draft': '입력 대기', 'queued': '실행 대기', 'running': '제작·검수 진행 중',
    'cancelling': '취소 진행 중', 'cancelled': '취소됨', 'interrupted': '실행 중단',
    'error': '처리 오류', 'failed': '처리 실패', 'reviewed': '검수본 준비', 'unknown': '상태 확인 필요',
}
ISSUE_CODES = frozenset({
    'fact_unverified', 'rights_missing', 'source_unofficial', 'official_missing', 'ai_unreviewed',
    'ai_review', 'ai_uncertain', 'ocr_unavailable', 'screen_fact', 'copy_fact', 'context_limit',
    'source_resolution', 'soft_source', 'small_photo', 'mono_cancellation', 'audio_balance',
    'audio_unmeasured', 'loudness', 'true_peak', 'playback_required', 'caption_boundary',
    'caption_overlap', 'caption_speed', 'caption_short', 'caption_length', 'caption_estimated',
})
SETUP_HINT = (
    '앱 저장소가 없으면 git clone https://github.com/KDYPOHO/public-video-studio.git 로 받은 뒤 '
    '그 clone 폴더의 docs/설치및사용.md를 따라 설치하세요. 설치한 clone 폴더에서 해당 앱의 '
    'Python 환경으로 python -m studio --no-browser 를 실행하세요. '
    '플러그인 캐시는 앱 설치 경로가 아닙니다. 패키지 내 references/setup.md도 참고하세요.'
)


class StudioError(Exception):
    def __init__(self, message, code=1, http_status=None, hint=None):
        super().__init__(message)
        self.code, self.http_status, self.hint = code, http_status, hint


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error includes unrecognized values, which may be private.
        raise StudioError('명령 형식을 확인하세요. studio_cli.py --help 에서 사용법을 볼 수 있습니다.', code=2)


def mapping(value):
    return value if isinstance(value, dict) else {}


def sequence(value):
    return value if isinstance(value, list) else []


def known(value, options, fallback='unknown'):
    return value if isinstance(value, str) and value in options else fallback


def project_id(value):
    return value if isinstance(value, str) and re.fullmatch(r'[a-f0-9]{32}', value) else None


def updated_time(value):
    if not isinstance(value, str) or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})', value):
        return None
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00')).isoformat()
    except ValueError:
        return None


def status_summary(value):
    data = mapping(value)
    version = data.get('version')
    models = mapping(data.get('models'))
    return {
        'version': version if isinstance(version, str) and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) else None,
        'models': {name: {'ready': mapping(models.get(name)).get('ready') is True} for name in ('asr', 'llm')},
        'external_inference': data.get('external_inference') if type(data.get('external_inference')) is bool else None,
        'platform': known(data.get('platform'), {'nt', 'posix'}),
        'font_ready': data.get('font_ready') is True,
        'ocr_ready': data.get('ocr_ready') is True,
        'local_review_url': LOCAL_REVIEW_URL,
        'hint': LOCAL_REVIEW_HINT,
    }


def project_list_summary(value):
    return [{'id': project_id(mapping(item).get('id')),
             'status': known(mapping(item).get('status'), STAGES),
             'updated': updated_time(mapping(item).get('updated'))} for item in sequence(value)]


def project_summary(value):
    data = mapping(value)
    status = known(data.get('status'), STAGES)
    report = mapping(data.get('review'))
    issues = []
    for item in sequence(report.get('issues')):
        issue = mapping(item)
        seconds = issue.get('time')
        issues.append({
            'code': known(issue.get('code'), ISSUE_CODES),
            'severity': known(issue.get('severity'), {'blocker', 'warning', 'info'}),
            'time': round(seconds, 3) if type(seconds) in {int, float} and 0 <= seconds <= 1e9 else None,
        })
    return {
        'id': project_id(data.get('id')),
        'status': status,
        # The backend's stage may embed source names or inference text; derive our own.
        'stage': STAGES[status],
        'counts': {'assets': len(sequence(data.get('assets'))), 'issues': len(issues),
                   'blockers': sum(issue['severity'] == 'blocker' for issue in issues)},
        'review': {'available': isinstance(data.get('review'), dict),
                   'ai_reviewed': report.get('ai_reviewed') is True,
                   'release_allowed': report.get('release_allowed') is True, 'issues': issues},
        'local_review_url': LOCAL_REVIEW_URL,
        'hint': LOCAL_REVIEW_HINT,
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, '로컬 API의 리다이렉트를 차단했습니다.', headers, None)


def local_server(value):
    if value not in {SERVER, SERVER + '/'}:
        raise StudioError('--server는 http://127.0.0.1:8765 만 허용합니다.', code=2)
    return SERVER


class Client:
    def __init__(self, server=SERVER):
        self.server = local_server(server)
        # Never send session headers through environment proxies or redirects.
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.token = None
        session = self.json('GET', '/api/session')
        token = session.get('token') if isinstance(session, dict) else None
        if not isinstance(token, str) or not token or '\r' in token or '\n' in token:
            raise StudioError('로컬 앱의 세션 응답이 올바르지 않습니다.', hint=SETUP_HINT)
        self.token = token

    def open(self, method, path, body=None):
        if not path.startswith('/api/') or '..' in path or '#' in path:
            raise StudioError('허용하지 않은 API 경로입니다.', code=2)
        headers = {'Accept': 'application/json, application/zip'}
        if self.token:
            headers['X-Studio-Token'] = self.token
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json; charset=utf-8'
        request = Request(self.server + path, data=data, headers=headers, method=method)
        try:
            return self.opener.open(request, timeout=30)
        except HTTPError as error:
            message = f'로컬 API 요청 실패 (HTTP {error.code})'
            if 300 <= error.code < 400:
                message = '로컬 API의 리다이렉트를 차단했습니다.'
            # API detail/error bodies can contain original text and filenames.
            # Close without returning or logging any server-provided explanation.
            error.close()
            raise StudioError(message, code=3 if error.code == 409 else 1,
                              http_status=error.code, hint=LOCAL_REVIEW_HINT) from None
        except (URLError, OSError, HTTPException):
            raise StudioError('로컬 앱에 연결하지 못했습니다.', hint=SETUP_HINT) from None

    def json(self, method, path, body=None):
        with self.open(method, path, body) as response:
            try:
                return json.loads(response.read())
            except (ValueError, UnicodeError):
                raise StudioError('로컬 앱이 올바른 JSON을 반환하지 않았습니다.') from None

    def export(self, pid, kind, target):
        with self.open('GET', f'/api/projects/{pid}/export?kind={kind}') as response:
            content_type = response.headers.get('Content-Type', '').split(';', 1)[0].lower()
            if content_type not in {'application/zip', 'application/octet-stream', 'application/x-zip-compressed'}:
                raise StudioError('내보내기 응답이 ZIP 파일이 아닙니다.')
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            owned_target = False
            try:
                with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.' + target.name + '.',
                                                 suffix='.part', delete=False) as output:
                    temporary = Path(output.name)
                    shutil.copyfileobj(response, output, length=1024 * 1024)
                size = temporary.stat().st_size
                expected = response.headers.get('Content-Length')
                if not size or (expected is not None and size != int(expected)):
                    raise StudioError('ZIP 다운로드가 완전하지 않습니다. 다시 내보내세요.')
                # Exclusive creation protects existing files, including a race after preflight.
                with target.open('xb') as output:
                    owned_target = True
                    with temporary.open('rb') as source:
                        shutil.copyfileobj(source, output, length=1024 * 1024)
                owned_target = False
            finally:
                if owned_target:
                    target.unlink(missing_ok=True)
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return {'id': pid, 'saved': True, 'kind': kind, 'bytes': size,
                'local_review_url': LOCAL_REVIEW_URL, 'hint': '지정한 출력 경로에 저장했습니다. ' + LOCAL_REVIEW_HINT}


def parser():
    cli = SafeArgumentParser(prog='studio_cli.py', description='공공영상 제작소 0.1 · 로컬 Codex 플러그인 브리지')
    cli.add_argument('--server', default=SERVER, help='고정 로컬 주소 http://127.0.0.1:8765')
    cli.add_argument('--json', action='store_true', help='한 줄 JSON 출력')
    commands = cli.add_subparsers(dest='command', required=True)
    commands.add_parser('status', help='실행 중인 앱·모델 설치 상태')
    commands.add_parser('projects', help='프로젝트 목록')
    create = commands.add_parser('create', help='프로젝트 생성')
    create.add_argument('--title', required=True)
    run = commands.add_parser('run', help='제작 및 검수 시작')
    run.add_argument('id')
    run.add_argument('--wait', action='store_true', help='완료·실패·취소까지 대기')
    for name in ('cancel', 'review'):
        command = commands.add_parser(name, help='작업 취소' if name == 'cancel' else '검수 결과 확인')
        command.add_argument('id')
    export = commands.add_parser('export', help='검수용 또는 배포용 ZIP 저장')
    export.add_argument('id')
    export.add_argument('--kind', choices=('review', 'release'), default='review')
    export.add_argument('--output', required=True, help='새 출력 ZIP 경로, 기존 파일은 덮어쓰지 않음')
    return cli


def execute(args, client):
    if args.command == 'status':
        return status_summary(client.json('GET', '/api/status')), 0
    if args.command == 'projects':
        return project_list_summary(client.json('GET', '/api/projects')), 0
    if args.command == 'create':
        return project_summary(client.json('POST', '/api/projects', {'title': args.title})), 0
    path = '/api/projects/' + args.id
    if args.command == 'review':
        project = client.json('GET', path)
        return project_summary(project), 0
    if args.command == 'export':
        return client.export(args.id, args.kind, args.target), 0
    project = project_summary(client.json('POST', path + '/' + args.command))
    if args.command == 'run' and args.wait:
        last_stage = None
        while project.get('status') in {'queued', 'running', 'cancelling'}:
            if not args.json and project.get('stage') != last_stage:
                last_stage = project.get('stage')
                print(last_stage, file=sys.stderr)
            time.sleep(.75)
            project = project_summary(client.json('GET', path))
        return project, 0 if project.get('status') == 'reviewed' else 4
    return project, 0


def main(argv=None):
    args = None
    try:
        args = parser().parse_args(argv)
        server = local_server(args.server)
        if hasattr(args, 'id') and not re.fullmatch(r'[a-f0-9]{32}', args.id):
            raise StudioError('프로젝트 ID는 projects 결과의 32자리 소문자 16진수 값이어야 합니다.', code=2)
        if args.command == 'create' and (not args.title.strip() or len(args.title) > 120):
            raise StudioError('제목은 공백이 아닌 1~120자로 입력하세요.', code=2)
        if args.command == 'export':
            args.target = Path(args.output).expanduser().absolute()
            if args.target.exists() or args.target.is_symlink():
                raise StudioError('출력 파일이 이미 있습니다. 새로운 --output 경로를 지정하세요.', code=2)
        result, code = execute(args, Client(server))
    except StudioError as error:
        result, code = {'error': str(error)}, error.code
        if error.http_status is not None:
            result['http_status'] = error.http_status
        if error.hint:
            result['hint'] = error.hint
    except KeyboardInterrupt:
        result, code = {'error': 'CLI 대기를 종료했습니다. 서버 작업 취소는 cancel 명령을 사용하세요.'}, 130
    except (OSError, ValueError, HTTPException):
        result, code = {'error': '응답 읽기 또는 출력 저장에 실패했습니다. 로컬 앱과 저장 경로를 확인하세요.'}, 1
    print(json.dumps(result, ensure_ascii=False, indent=None if getattr(args, 'json', False) else 2))
    return code


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    sys.exit(main())
