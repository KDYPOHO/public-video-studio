"""Contract and failure tests for the self-contained, localhost-only plugin."""

import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins' / 'public-video-studio'
BRIDGE = PLUGIN / 'scripts' / 'studio_cli.py'
PID = 'a' * 32
PRIVATE_MARKER = 'SENSITIVE_FIXTURE_ONLY_가상민원내용'


@pytest.fixture
def private_project():
    """Synthetic private API payload: none of its text may reach model-visible output."""
    return {
        'id': PID, 'title': PRIVATE_MARKER, 'status': 'reviewed', 'stage': PRIVATE_MARKER,
        'updated': '2026-12-10T01:02:03+00:00', 'error': PRIVATE_MARKER,
        'source_cues': [{'text': PRIVATE_MARKER}], 'caption_override': [{'text': PRIVATE_MARKER}],
        'assets': [{'name': PRIVATE_MARKER + '.mp4', 'source': PRIVATE_MARKER,
                    'path': 'C:/private-fixture/' + PRIVATE_MARKER}],
        'events': [{'message': PRIVATE_MARKER, 'detail': PRIVATE_MARKER}],
        'metadata': {'title': PRIVATE_MARKER, 'description': PRIVATE_MARKER},
        'review': {
            'release_allowed': False, 'ai_reviewed': True,
            'ai_summaries': [PRIVATE_MARKER], 'limitations': [PRIVATE_MARKER],
            'issues': [{'code': 'rights_missing', 'severity': 'blocker', 'time': 12.5,
                        'message': PRIVATE_MARKER, 'evidence': PRIVATE_MARKER},
                       {'code': PRIVATE_MARKER, 'severity': PRIVATE_MARKER, 'time': PRIVATE_MARKER}],
        },
        'plan': {'cues': [{'text': PRIVATE_MARKER}], 'overlays': [{'path': PRIVATE_MARKER}]},
    }


@pytest.fixture
def bridge():
    spec = importlib.util.spec_from_file_location('plugin_studio_cli', BRIDGE)
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def test_package_identity_and_skill_are_portable():
    manifest = json.loads((PLUGIN / 'plugin.json').read_text(encoding='utf-8'))
    compat = json.loads((PLUGIN / '.codex-plugin' / 'plugin.json').read_text(encoding='utf-8'))
    assert manifest['$schema'] == 'https://agent-plugins.org/schemas/1.0.0/plugin.schema.json'
    assert manifest['name'] == PLUGIN.name == compat['name']
    assert manifest['version'] == compat['version'] == '0.1.0'
    assert manifest['author'] == compat['author'] == {'name': '강동엽'}
    assert not {'skills', 'mcpServers', 'apps', 'interface'} & manifest.keys()
    interface = manifest['extensions']['com.openai']['interface']
    assert compat['interface'] == interface
    assert 0 < len(interface['shortDescription']) <= 30
    assert (PLUGIN / compat['skills']).is_dir()
    skill = PLUGIN / 'skills' / 'public-video-edit' / 'SKILL.md'
    text = skill.read_text(encoding='utf-8')
    assert text.startswith('---\n')
    # This package deliberately uses only YAML's JSON-quoted string subset.
    # Parsing every scalar as JSON validates that restricted YAML syntax without PyYAML.
    frontmatter = dict((key.strip(), json.loads(value.strip()))
                       for key, value in (line.split(':', 1) for line in text.split('---', 2)[1].strip().splitlines()))
    assert frontmatter['name'] == skill.parent.name
    assert isinstance(frontmatter['description'], str) and frontmatter['description']
    assert '../../scripts/studio_cli.py' in text
    assert (skill.parent / '../../scripts/studio_cli.py').resolve() == BRIDGE.resolve()
    assert (skill.parent / '../../references/setup.md').resolve().is_file()
    assert not (PLUGIN / 'mcp.json').exists()


def test_marketplace_points_to_package():
    market = json.loads((ROOT / '.agents/plugins/marketplace.json').read_text(encoding='utf-8'))
    assert market['name'] == 'public-video-studio-local'
    item = next(p for p in market['plugins'] if p['name'] == PLUGIN.name)
    assert item['source']['source'] == 'local'
    assert (ROOT / item['source']['path']).resolve() == PLUGIN.resolve()


@pytest.mark.parametrize('server', [
    'https://127.0.0.1:8765', 'http://example.com:8765', 'http://127.0.0.1.evil:8765',
    'http://localhost:8765', 'http://127.0.0.2:8765', 'http://127.0.0.1:9999',
    'http://user:pass@127.0.0.1:8765', 'http://127.0.0.1:8765/path',
    'http://127.0.0.1:8765?target=evil', 'http://127.0.0.1:8765#fragment',
])
def test_noncanonical_server_is_rejected_before_network(bridge, monkeypatch, capsys, server):
    def forbidden(*args, **kwargs):
        pytest.fail('Invalid server must fail before constructing a network client')
    monkeypatch.setattr(bridge, 'Client', forbidden)
    assert bridge.main(['--server', server, '--json', 'status']) == 2
    assert 'error' in json.loads(capsys.readouterr().out)


@pytest.mark.parametrize('pid', ['../x', 'x?kind=release', 'A' * 32, 'abc', 'a' * 33, 'a' * 31 + '/'])
def test_invalid_project_id_never_reaches_network(bridge, monkeypatch, capsys, pid):
    def forbidden(*args, **kwargs):
        pytest.fail('Invalid ID must fail before constructing a network client')
    monkeypatch.setattr(bridge, 'Client', forbidden)
    assert bridge.main(['--json', 'review', pid]) == 2
    assert 'error' in json.loads(capsys.readouterr().out)


class Response(io.BytesIO):
    def __init__(self, value, content_type='application/json'):
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        super().__init__(data)
        self.headers = {'Content-Type': content_type, 'Content-Length': str(len(data))}


class FakeOpener:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def open(self, request, timeout):
        self.calls.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def mocked_network(bridge, monkeypatch, *responses):
    opener = FakeOpener([Response({'token': 'test-session-token'}), *responses])
    monkeypatch.setattr(bridge, 'build_opener', lambda *handlers: opener)
    return opener


def test_status_authenticates_without_printing_token(bridge, monkeypatch, capsys):
    opener = mocked_network(bridge, monkeypatch, Response({'version': '0.1.0', 'external_inference': False}))
    assert bridge.main(['--json', 'status']) == 0
    output = capsys.readouterr().out
    assert json.loads(output)['external_inference'] is False
    assert 'test-session-token' not in output
    assert [r.full_url for r in opener.calls] == [
        'http://127.0.0.1:8765/api/session', 'http://127.0.0.1:8765/api/status']
    assert opener.calls[1].get_header('X-studio-token') == 'test-session-token'


def test_create_and_review_use_api_contract(bridge, monkeypatch, capsys):
    opener = mocked_network(bridge, monkeypatch, Response({'id': PID, 'title': '행사 안내'}))
    assert bridge.main(['--json', 'create', '--title', '행사 안내']) == 0
    assert json.loads(opener.calls[-1].data) == {'title': '행사 안내'}
    assert opener.calls[-1].get_method() == 'POST'
    capsys.readouterr()
    mocked_network(bridge, monkeypatch, Response({
        'id': PID, 'status': 'reviewed', 'stage': '검수본 준비',
        'assets': ['not-needed'], 'review': {'release_allowed': False}}))
    assert bridge.main(['--json', 'review', PID]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output['review']['release_allowed'] is False
    assert 'assets' not in output


@pytest.mark.parametrize('final_status,code', [('reviewed', 0), ('failed', 4), ('cancelled', 4), ('interrupted', 4)])
def test_run_wait_reports_actual_terminal_state(bridge, monkeypatch, capsys, final_status, code):
    opener = mocked_network(bridge, monkeypatch,
                            Response({'id': PID, 'status': 'queued', 'stage': '대기'}),
                            Response({'id': PID, 'status': final_status, 'stage': '종료'}))
    monkeypatch.setattr(bridge.time, 'sleep', lambda delay: None)
    assert bridge.main(['--json', 'run', PID, '--wait']) == code
    assert json.loads(capsys.readouterr().out)['status'] == final_status
    assert opener.calls[1].full_url.endswith('/run')
    assert opener.calls[1].get_method() == 'POST'
    assert opener.calls[2].get_method() == 'GET'


def test_export_writes_bytes_and_refuses_overwrite(bridge, monkeypatch, tmp_path, capsys):
    target = tmp_path / 'deliveries' / 'review.zip'
    payload = b'PK\x03\x04example archive'
    opener = mocked_network(bridge, monkeypatch, Response(payload, 'application/zip'))
    assert bridge.main(['--json', 'export', PID, '--output', str(target)]) == 0
    assert target.read_bytes() == payload
    assert opener.calls[-1].full_url.endswith('/export?kind=review')
    capsys.readouterr()
    assert bridge.main(['--json', 'export', PID, '--output', str(target)]) == 2
    assert target.read_bytes() == payload
    assert not list(target.parent.glob('*.part'))


def test_release_block_does_not_create_output(bridge, monkeypatch, tmp_path, capsys):
    error = HTTPError('http://127.0.0.1:8765/api/projects/x/export', 409, 'Conflict', {},
                      io.BytesIO(json.dumps({'detail': '배포 차단'}).encode()))
    mocked_network(bridge, monkeypatch, error)
    target = tmp_path / 'release.zip'
    assert bridge.main(['--json', 'export', PID, '--kind', 'release', '--output', str(target)]) == 3
    assert json.loads(capsys.readouterr().out)['http_status'] == 409
    assert not target.exists()


def test_incomplete_export_removes_partial_download(bridge, monkeypatch, tmp_path, capsys):
    response = Response(b'PKpartial', 'application/zip')
    response.headers['Content-Length'] = '99999'
    mocked_network(bridge, monkeypatch, response)
    target = tmp_path / 'incomplete.zip'
    assert bridge.main(['--json', 'export', PID, '--output', str(target)]) == 1
    assert 'error' in json.loads(capsys.readouterr().out)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_export_racing_existing_file_is_preserved(bridge, monkeypatch, tmp_path, capsys):
    target = tmp_path / 'race.zip'
    class RacingResponse(Response):
        def read(self, size=-1):
            target.write_bytes(b'keep-existing-user-file')
            return super().read(size)
    mocked_network(bridge, monkeypatch, RacingResponse(b'PKnew', 'application/zip'))
    assert bridge.main(['--json', 'export', PID, '--output', str(target)]) == 1
    assert target.read_bytes() == b'keep-existing-user-file'
    assert list(tmp_path.iterdir()) == [target]


def test_session_errors_never_emit_auth_token(bridge, monkeypatch, capsys):
    error = HTTPError('http://127.0.0.1:8765/api/status', 403, 'Forbidden', {},
                      io.BytesIO(json.dumps({'detail': 'bad test-session-token'}).encode()))
    mocked_network(bridge, monkeypatch, error)
    assert bridge.main(['--json', 'status']) == 1
    output = capsys.readouterr().out
    assert 'test-session-token' not in output
    assert json.loads(output)['http_status'] == 403


def test_bridge_imports_only_standard_library():
    import ast
    tree = ast.parse(BRIDGE.read_text(encoding='utf-8'))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imported.add(node.module.split('.')[0])
    assert imported <= sys.stdlib_module_names
    assert 'subprocess' not in imported


def test_disconnected_server_returns_setup_guidance(bridge, monkeypatch, capsys):
    monkeypatch.setattr(bridge, 'build_opener', lambda *handlers: FakeOpener([URLError('connection refused')]))
    assert bridge.main(['--json', 'status']) == 1
    output = json.loads(capsys.readouterr().out)
    assert 'KDYPOHO/public-video-studio' in output['hint']
    assert 'docs/설치및사용.md' in output['hint']


def test_redirect_and_proxy_are_disabled(bridge, monkeypatch):
    captured = []
    def factory(*handlers):
        captured.extend(handlers)
        return FakeOpener([Response({'token': 'test-token'})])
    monkeypatch.setattr(bridge, 'build_opener', factory)
    bridge.Client('http://127.0.0.1:8765')
    proxy = next(h for h in captured if isinstance(h, bridge.ProxyHandler))
    assert proxy.proxies == {}
    redirect = next(h for h in captured if isinstance(h, bridge.NoRedirect))
    with pytest.raises(HTTPError):
        redirect.redirect_request(Request('http://127.0.0.1:8765/api/status'), None,
                                  302, 'Found', {}, 'https://example.com/steal')


def test_copied_package_runs_without_source_checkout(tmp_path):
    cached = tmp_path / 'plugin-cache'
    shutil.copytree(PLUGIN, cached, ignore=shutil.ignore_patterns('__pycache__'))
    process = subprocess.run([sys.executable, '-I', str(cached / 'scripts/studio_cli.py'), '--help'],
                             cwd=tmp_path, capture_output=True, text=True, encoding='utf-8', timeout=15)
    assert process.returncode == 0, process.stderr
    assert 'review' in process.stdout and 'export' in process.stdout


@pytest.mark.parametrize('command', ['create', 'review', 'run', 'cancel'])
@pytest.mark.parametrize('json_mode', [False, True])
def test_private_project_text_never_reaches_output(
        bridge, monkeypatch, capsys, private_project, command, json_mode):
    mocked_network(bridge, monkeypatch, Response(private_project))
    args = ['--json'] if json_mode else []
    args += [command, '--title', PRIVATE_MARKER] if command == 'create' else [command, PID]
    assert bridge.main(args) == 0
    captured = capsys.readouterr()
    assert PRIVATE_MARKER not in captured.out + captured.err
    output = json.loads(captured.out)
    assert output['id'] == PID
    assert output['review']['issues'][0] == {'code': 'rights_missing', 'severity': 'blocker', 'time': 12.5}
    assert output['counts']['assets'] == 1
    assert output['local_review_url'] == 'http://127.0.0.1:8765/'


def test_private_progress_is_never_printed_to_stderr(bridge, monkeypatch, capsys, private_project):
    running = dict(private_project, status='running')
    mocked_network(bridge, monkeypatch, Response(running), Response(private_project))
    monkeypatch.setattr(bridge.time, 'sleep', lambda delay: None)
    assert bridge.main(['run', PID, '--wait']) == 0
    captured = capsys.readouterr()
    assert PRIVATE_MARKER not in captured.out + captured.err


def test_private_project_titles_are_removed_from_list(bridge, monkeypatch, capsys, private_project):
    mocked_network(bridge, monkeypatch, Response([private_project]))
    assert bridge.main(['projects']) == 0
    captured = capsys.readouterr()
    assert PRIVATE_MARKER not in captured.out + captured.err
    assert json.loads(captured.out) == [
        {'id': PID, 'status': 'reviewed', 'updated': '2026-12-10T01:02:03+00:00'}]


def test_status_removes_local_paths_and_free_text(bridge, monkeypatch, capsys):
    status = {'version': '0.1.0', 'external_inference': False, 'platform': 'nt',
              'font_ready': True, 'ocr_ready': False, 'support': PRIVATE_MARKER,
              'installation_guide': PRIVATE_MARKER,
              'models': {'asr': {'ready': True, 'binary': PRIVATE_MARKER, 'model': PRIVATE_MARKER},
                         'llm': {'ready': False, 'error': PRIVATE_MARKER}}}
    mocked_network(bridge, monkeypatch, Response(status))
    assert bridge.main(['status']) == 0
    captured = capsys.readouterr()
    assert PRIVATE_MARKER not in captured.out + captured.err
    output = json.loads(captured.out)
    assert output['models'] == {'asr': {'ready': True}, 'llm': {'ready': False}}
    assert output['version'] == '0.1.0'


def test_private_api_error_detail_is_not_reported(bridge, monkeypatch, capsys):
    error = HTTPError('http://127.0.0.1:8765/api/status', 400, PRIVATE_MARKER, {},
                      io.BytesIO(json.dumps({'detail': PRIVATE_MARKER}).encode()))
    mocked_network(bridge, monkeypatch, error)
    assert bridge.main(['status']) == 1
    captured = capsys.readouterr()
    assert PRIVATE_MARKER not in captured.out + captured.err
    assert json.loads(captured.out)['http_status'] == 400


def test_export_reports_success_without_private_filename(bridge, monkeypatch, tmp_path, capsys):
    target = tmp_path / (PRIVATE_MARKER + '.zip')
    mocked_network(bridge, monkeypatch, Response(b'PK' + PRIVATE_MARKER.encode(), 'application/zip'))
    assert bridge.main(['export', PID, '--output', str(target)]) == 0
    captured = capsys.readouterr()
    assert PRIVATE_MARKER not in captured.out + captured.err
    assert str(tmp_path) not in captured.out + captured.err
    assert json.loads(captured.out)['saved'] is True
    assert target.read_bytes().startswith(b'PK')


def test_argument_error_does_not_echo_sensitive_input(bridge, capsys):
    assert bridge.main(['--unknown-option', PRIVATE_MARKER]) == 2
    captured = capsys.readouterr()
    assert PRIVATE_MARKER not in captured.out + captured.err


def test_malformed_summary_fields_cannot_smuggle_text(bridge, monkeypatch, capsys, private_project):
    private_project.update(id=PRIVATE_MARKER, status=PRIVATE_MARKER, updated=PRIVATE_MARKER)
    private_project['review']['release_allowed'] = PRIVATE_MARKER
    private_project['review']['ai_reviewed'] = PRIVATE_MARKER
    mocked_network(bridge, monkeypatch, Response(private_project))
    assert bridge.main(['review', PID]) == 0
    captured = capsys.readouterr()
    assert PRIVATE_MARKER not in captured.out + captured.err
    output = json.loads(captured.out)
    assert output['review']['release_allowed'] is False


def test_real_loopback_transport_keeps_private_payload_local(bridge, monkeypatch, capsys, private_project):
    """Use an isolated fake HTTP app; never read or mutate the user's running app."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length', '0')))
            self.do_GET()

        def do_GET(self):
            if self.path == '/api/session':
                payload = {'token': 'fixture-session-only'}
            elif self.headers.get('X-Studio-Token') != 'fixture-session-only':
                self.send_response(401)
                self.end_headers()
                return
            elif self.path == '/api/status':
                payload = {'version': '0.1.0', 'models': {'asr': {'ready': True, 'model': PRIVATE_MARKER}},
                           'support': PRIVATE_MARKER}
            elif self.path == '/api/projects' and self.command == 'GET':
                payload = [private_project]
            else:
                payload = private_project
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        # Production still accepts only its fixed server; this test substitutes its isolated loopback app.
        monkeypatch.setattr(bridge, 'SERVER', f'http://127.0.0.1:{server.server_port}')
        try:
            for args in [['status'], ['projects'], ['create', '--title', PRIVATE_MARKER],
                         ['review', PID], ['run', PID, '--wait'], ['cancel', PID]]:
                assert bridge.main(args) == 0
                captured = capsys.readouterr()
                assert PRIVATE_MARKER not in captured.out + captured.err
                assert 'fixture-session-only' not in captured.out + captured.err
                json.loads(captured.out)
        finally:
            server.shutdown()
            thread.join(timeout=2)
