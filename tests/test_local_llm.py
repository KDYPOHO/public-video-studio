"""Exercise startup, delayed SSE, and cancellation with an owned local child server."""
import json
import subprocess
import sys
import threading
import time

import pytest

from studio import adapters, media

SERVER = '''
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json,sys,time
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        self.send_response(200);self.end_headers();self.wfile.write(b'{}')
    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length','0')))
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers();self.wfile.flush()
        time.sleep(float(sys.argv[2]))
        result=json.dumps({'choices':[{'delta':{'content':json.dumps({'ok':True})}}]})
        self.wfile.write(('data: '+result+'\\n\\ndata: [DONE]\\n\\n').encode())
        self.wfile.flush()
ThreadingHTTPServer(('127.0.0.1',int(sys.argv[1])),Handler).serve_forever()
'''
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


@pytest.fixture
def local_model(tmp_path, monkeypatch):
    script = tmp_path / "controlled_server.py"
    script.write_text(SERVER, encoding="utf-8")
    monkeypatch.setattr(adapters, "ROOT", tmp_path)
    monkeypatch.setattr(adapters, "run", lambda *args, **kwargs: "--jinja --chat-template-kwargs")
    monkeypatch.setattr(adapters, "installation", lambda: {"llm": {
        "ready": True, "binary": sys.executable, "model": str(tmp_path / "unused.gguf"),
    }})
    real_popen = subprocess.Popen
    state = {"delay": 0, "layers": [], "fail_gpu": False, "logs": []}

    def launch(args, **kwargs):
        layers = args[args.index("-ngl") + 1]
        state["layers"].append(layers)
        if state["fail_gpu"] and layers == "99":
            command = [sys.executable, "-c", "raise SystemExit(1)"]
        else:
            port = args[args.index("--port") + 1]
            command = [sys.executable, "-u", str(script), str(port), str(state["delay"])]
        return real_popen(command, **kwargs)

    monkeypatch.setattr(adapters.subprocess, "Popen", launch)

    def create(backend="cpu"):
        runtime = tmp_path / "runtime"
        runtime.mkdir(exist_ok=True)
        (runtime / "installation.json").write_text(json.dumps({"backend": backend}), encoding="utf-8")
        return adapters.LocalLLM(threading.Event(), tmp_path,
                                 lambda message, detail="": state["logs"].append((message, detail)))

    return create, state


def test_cpu_first_token_may_take_longer_than_ten_seconds(local_model):
    create, state = local_model
    state["delay"] = 10.5
    with create() as model:
        assert model.request("시험 데이터입니다.", {}, SCHEMA) == {"ok": True}


def test_cancel_while_waiting_for_first_token_terminates_owned_model(local_model):
    create, state = local_model
    state["delay"] = 60
    with create() as model:
        timer = threading.Timer(0.3, model.cancel.set)
        timer.start()
        before = time.monotonic()
        try:
            with pytest.raises(media.Cancelled):
                model.request("취소 시험입니다.", {}, SCHEMA)
        finally:
            timer.cancel()
        assert time.monotonic() - before < 4
        model.process.wait(timeout=3)


def test_cpu_installation_never_requests_gpu_layers_or_reports_gpu_acceleration(local_model):
    create, state = local_model
    with create() as model:
        assert model.request("CPU 시험입니다.", {}, SCHEMA) == {"ok": True}
    assert state["layers"] == ["0"]
    assert any("CPU" in detail for _, detail in state["logs"])
    assert not any("GPU 가속" in detail for _, detail in state["logs"])


def test_cuda_installation_retries_with_cpu_when_gpu_server_fails(local_model):
    create, state = local_model
    state["fail_gpu"] = True
    with create("cuda-12.4") as model:
        assert model.request("대체 실행 시험입니다.", {}, SCHEMA) == {"ok": True}
    assert state["layers"] == ["99", "0"]


@pytest.mark.parametrize("fails", [False, True])
def test_cpu_installation_disables_whisper_gpu_explicitly(tmp_path, monkeypatch, fails):
    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime/installation.json").write_text('{"backend":"cpu"}', encoding="utf-8")
    monkeypatch.setattr(adapters, "ROOT", tmp_path)
    monkeypatch.setattr(adapters, "installation", lambda: {"asr": {
        "ready": True, "binary": "whisper-cli", "model": str(tmp_path / "model.bin"),
    }})
    prefix = tmp_path / "recognition"
    calls = []

    def transcribe(args, *unused, **kwargs):
        if "--help" in args:
            return "-ojf -osrt -sow -ng"
        calls.append(args)
        if fails:
            raise RuntimeError("invalid input")
        prefix.with_suffix(".json").write_text(json.dumps({"transcription": [
            {"offsets": {"from": 0, "to": 1000}, "text": "안내입니다."},
        ]}), encoding="utf-8")
        return "CPU transcription completed"

    monkeypatch.setattr(adapters, "run", transcribe)
    if fails:
        with pytest.raises(RuntimeError, match="invalid input"):
            adapters.transcribe(tmp_path / "audio.wav", prefix, threading.Event(), lambda *args: None)
    else:
        result = adapters.transcribe(tmp_path / "audio.wav", prefix, threading.Event(), lambda *args: None)
        assert result[0]["text"] == "안내입니다."
    assert "-ng" in calls[0]
    assert len(calls) == 1
