import importlib.util
from pathlib import Path

import pytest


def smoke():
    path = Path(__file__).resolve().parents[1] / "maintenance/mac_integration_smoke.py"
    spec = importlib.util.spec_from_file_location("mac_smoke", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_voice_selection_requires_explicit_korean_locale():
    module = smoke()
    listing = "Samantha en_US # Hello\nYuna    ko_KR # 안녕하세요\nYuna (Enhanced)  ko_KR # 안녕\nFake en_KR # nope"
    assert module.korean_voices(listing) == ["Yuna", "Yuna (Enhanced)"]
    assert module.korean_voices("Samantha en_US # Korean words 안녕하세요") == []


def test_unapproved_human_and_incomplete_ai_are_never_passes():
    module = smoke()
    project = {
        "status": "reviewed",
        "metadata": {"ai_generated": True},
        "review": {"ai_reviewed": False, "ai_summaries": []},
    }
    with pytest.raises(RuntimeError, match="Independent"):
        module.verify_project(project)
    project["review"].update(ai_reviewed=True, ai_summaries=["실제 모델 결과"], original_hashes_verified=True)
    project["playback_confirmed"] = True
    with pytest.raises(RuntimeError, match="Human playback"):
        module.verify_project(project)
    project["playback_confirmed"] = False
    project["review"]["release_allowed"] = True
    with pytest.raises(RuntimeError, match="Release gate"):
        module.verify_project(project)


def test_error_evidence_redacts_ephemeral_credentials():
    message = "Bearer local-secret --api-key temporary-key failed"
    result = smoke().safe_error(message)
    assert "local-secret" not in result and "temporary-key" not in result
    assert "failed" in result
