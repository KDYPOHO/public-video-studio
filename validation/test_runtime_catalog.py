import pytest

from maintenance import install_local_ai as setup


@pytest.mark.parametrize(
    'repo,tag,suffix',
    [
        ('ggml-org/whisper.cpp', setup.WHISPER_TAG, 'whisper-bin-x64.zip'),
        ('ggml-org/whisper.cpp', setup.WHISPER_TAG, 'whisper-bin-win-cuda-12.4.0-x64.zip'),
        ('ggml-org/llama.cpp', setup.LLAMA_TAG, 'bin-win-cpu-x64.zip'),
        ('ggml-org/llama.cpp', setup.LLAMA_TAG, 'llama-b13132-bin-win-cuda-12.4-x64.zip'),
        ('ggml-org/llama.cpp', setup.LLAMA_TAG, 'cudart-llama-bin-win-cuda-12.4-x64.zip'),
    ],
)
def test_known_runtime_resolves_without_rate_limited_github_api(monkeypatch, repo, tag, suffix):
    def unavailable_api(*args):
        raise AssertionError('GitHub metadata API may be rate limited on shared networks')

    monkeypatch.setattr(setup, 'fetch_json', unavailable_api)
    asset = setup.release_asset(repo, tag, suffix)
    assert asset['name'].endswith(suffix)
    assert asset['url'] == f'https://github.com/{repo}/releases/download/{tag}/{asset["name"]}'
    assert asset['size'] > 0
    assert len(asset['sha256']) == 64
    int(asset['sha256'], 16)


def test_unpinned_runtime_is_not_downloaded_or_accepted(monkeypatch):
    monkeypatch.setattr(setup, 'fetch_json', lambda *args: pytest.fail('Must not fetch unpinned releases'))
    with pytest.raises(ValueError, match='pinned'):
        setup.release_asset('ggml-org/llama.cpp', 'unreviewed', 'bin-win-cpu-x64.zip')


@pytest.mark.parametrize('system', ['Darwin', 'Linux'])
def test_unsupported_os_does_not_download(monkeypatch, system):
    monkeypatch.setattr(setup.platform, 'system', lambda: system)
    monkeypatch.setattr(setup, 'fetch_json', lambda *args: pytest.fail('Unsupported OS must not download'))
    with pytest.raises(RuntimeError, match='Windows 11 x64 only'):
        setup.install()
