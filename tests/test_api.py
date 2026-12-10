import importlib

from fastapi.testclient import TestClient


def test_api_auth_origin_and_project_lifecycle(tmp_path):
    assert importlib.util.find_spec("studio") is not None, "application must exist"
    from studio.api import create_app

    app = create_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/api/projects").status_code == 401
        assert client.get("/api/session", headers={"Origin": "https://evil.example"}).status_code == 403
        token = client.get("/api/session").json()["token"]
        headers = {"X-Studio-Token": token}
        assert client.post("/api/projects", json={"title": "검증"}, headers=headers).status_code == 200
        projects = client.get("/api/projects", headers=headers).json()
        assert projects[0]["title"] == "검증"
        pid = projects[0]["id"]
        assert client.post(f"/api/projects/{pid}/run", headers=headers).status_code == 400
        assert client.get(f"/api/projects/{pid}/export?kind=release", headers=headers).status_code == 409
        assert client.get("/api/status", headers=headers).json()["external_inference"] is False


def test_second_server_cannot_restore_or_mutate_running_store(tmp_path):
    import pytest
    from studio.api import create_app

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:8765"):
        with pytest.raises(RuntimeError, match="실행 중"):
            with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:8766"):
                pass


def test_upload_rollback_origin_and_private_download_gate(tmp_path):
    from studio.api import create_app

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:8765") as client:
        headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
        pid = client.post("/api/projects", json={"title": "입력 검증"}, headers=headers).json()["id"]
        assert (
            client.post(
                f"/api/projects/{pid}/assets", files=[("files", ("../../escape.txt", b"not allowed"))], headers=headers
            ).status_code
            == 400
        )
        result = client.post(
            f"/api/projects/{pid}/assets",
            files=[("files", ("ok.txt", "공식자료".encode())), ("files", ("empty.txt", b""))],
            headers=headers,
        )
        assert result.status_code == 400
        assert client.get(f"/api/projects/{pid}", headers=headers).json()["assets"] == []
        assert list((tmp_path / pid / "originals").iterdir()) == []
        assert client.get(f"/api/projects/{pid}/files/release-bundle.zip", headers=headers).status_code == 404
        assert (
            client.post(
                "/api/projects", json={"title": "외부"}, headers={**headers, "Origin": "http://evil.example"}
            ).status_code
            == 403
        )


def test_preserve_api_uses_original_duration_and_rejects_exclusion_conflicts(tmp_path):
    from studio.api import create_app

    app = create_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        headers = {"X-Studio-Token": client.get("/api/session").json()["token"]}
        p = app.state.store.create("원본 보존")
        p["media"] = {"duration": 12}
        p["source_cues"] = [{"start": 2, "end": 6, "text": "전체 발화"}]
        app.state.store.save(p)
        path = f"/api/projects/{p['id']}"
        assert client.post(path + "/preserve", json=dict(start=3, end=4), headers=headers).status_code == 200
        assert client.post(path + "/preserve", json=dict(start=11, end=13), headers=headers).status_code == 400
        # Even a disjoint request conflicts after whole-utterance expansion.
        assert client.post(path + "/exclude", json=dict(start=5, end=5.5), headers=headers).status_code == 400
        assert client.post(path + "/exclude", json=dict(start=7, end=9), headers=headers).status_code == 200
        assert client.post(path + "/preserve", json=dict(start=8, end=10), headers=headers).status_code == 400
        assert client.delete(path + "/preserve", headers=headers).json()["preserved_ranges"] == []
