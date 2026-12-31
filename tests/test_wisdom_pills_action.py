from pathlib import Path
from unittest.mock import Mock

import yaml

from tools import wisdom_pills_action as wisdom


def test_wisdom_pills_verify_only_builds_artifact_without_oidc_or_send(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'WISDOMPILLS' / 'runs').mkdir(parents=True)
    output = tmp_path / 'github-output'
    monkeypatch.setenv('WISDOM_PILLS_TOPIC', 'How LLM data centers work')
    monkeypatch.setenv('WISDOM_PILLS_VERIFY_ONLY', 'true')
    monkeypatch.setenv('GITHUB_OUTPUT', str(output))

    def make_export(*args, **kwargs):
        folder = Path('WISDOMPILLS/runs/fixture')
        folder.mkdir()
        for name in wisdom.FILES:
            (folder / name).write_bytes(b'fixture')

    monkeypatch.setattr(wisdom.subprocess, 'run', Mock(side_effect=make_export))
    get = Mock(side_effect=AssertionError('OIDC must not be requested'))
    post = Mock(side_effect=AssertionError('Render must not receive a preview'))
    monkeypatch.setattr(wisdom.requests, 'get', get)
    monkeypatch.setattr(wisdom.requests, 'post', post)

    wisdom.main()
    assert output.read_text() == 'folder=WISDOMPILLS/runs/fixture\n'
    get.assert_not_called()
    post.assert_not_called()


def test_wisdom_pills_workflow_uploads_only_private_preview_files():
    path = Path(__file__).resolve().parents[1] / '.github/workflows/wisdom-pills.yml'
    workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    assert workflow['on']['workflow_dispatch']['inputs']['verify_only']['default'] == 'false'
    assert workflow['concurrency'] == {'group': 'cronisphere-one-reel', 'cancel-in-progress': 'false'}
    assert workflow['jobs']['publish']['if'] == (
        "github.ref == 'refs/heads/main' && github.run_attempt == '1' && github.actor_id == '9267948'")
    steps = workflow['jobs']['publish']['steps']
    build = next(step for step in steps if step.get('id') == 'build')
    assert build['env']['WISDOM_PILLS_VERIFY_ONLY'] == '${{ inputs.verify_only }}'
    artifact = next(step for step in steps if step.get('uses') == 'actions/upload-artifact@v4')
    assert artifact['if'] == 'inputs.verify_only'
    assert artifact['with']['name'] == 'wisdom-pills-preview-${{ github.run_id }}'
    assert [line.strip().split('/')[-1] for line in artifact['with']['path'].splitlines()] == [
        '01_research.json', '02_script.json', 'caption.txt', 'cover.png', 'manifest.json']
    assert steps[-1]['if'] == 'inputs.verify_only'
    assert steps[-1]['run'] == "echo 'VERIFIED Wisdom Pill built, not sent'"
