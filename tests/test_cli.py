import importlib

from fastapi.testclient import TestClient

from studio.api import create_app


def test_cli_uses_authenticated_api_and_reports_blocked_export(tmp_path):
    assert importlib.util.find_spec("studio.cli") is not None, "HTTP CLI must exist"
    from studio.cli import execute, parser

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:8765") as client:
        result, code = execute(parser().parse_args(["create", "--title", "터미널 제작"]), client)
        assert code == 0 and result["title"] == "터미널 제작"
        pid = result["id"]
        result, code = execute(parser().parse_args(["projects"]), client)
        assert result[0]["id"] == pid
        result, code = execute(
            parser().parse_args(["export", pid, "--kind", "release", "--output", str(tmp_path / "unsafe.zip")]), client
        )
        assert code == 3
        assert not (tmp_path / "unsafe.zip").exists()


def test_cli_rejects_remote_server_before_authentication():
    assert importlib.util.find_spec("studio.cli") is not None, "HTTP CLI must exist"
    from studio.cli import local_server
    import pytest

    with pytest.raises(ValueError):
        local_server("https://example.org")
    assert local_server("http://127.0.0.1:8765") == "http://127.0.0.1:8765"
