"""Static/guard tests for the separate branch-only validation draft."""
from pathlib import Path
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1] / '.github/workflows'


def workflow(name):
    return yaml.load((ROOT / name).read_text(), Loader=yaml.BaseLoader)


@pytest.mark.parametrize('override,ok', [
    ({}, True), ({'REQUEST_PUBLISH':'true'}, False), ({'REQUEST_PUBLISH':''}, False),
    ({'REQUEST_RECOVERY':'true'}, False), ({'REQUEST_DATE':'2026-12-20'}, False),
    ({'REQUEST_QUEUE':'anything'}, False), ({'REQUEST_SOURCE':'1'}, False),
    ({'REQUEST_REUSE':'1'}, False),
])
def test_preview_guard_rejects_every_live_input(override, ok):
    job = workflow('daily-tech-history.yml')['jobs']['archive-tiros-preview']
    preflight = job['steps'][0]
    env = dict.fromkeys(preflight['env'], '') | {'REQUEST_PUBLISH':'false', 'REQUEST_RECOVERY':'false'} | override
    command = subprocess.run(['bash', '-e', '-c', preflight['run']], env=env, capture_output=True, text=True)
    assert (command.returncode == 0) == ok


def test_private_branch_positive_and_negative_wiring_including_recovery_consumers():
    o = workflow('daily-tech-history.yml')
    prod, preview = (o['jobs'][k] for k in ('history-reel', 'archive-tiros-preview'))
    assert prod['if'] == "github.ref_type == 'branch' && github.ref_name == github.event.repository.default_branch"
    assert preview['if'] == ("github.event_name == 'workflow_dispatch' && github.ref_type == 'branch' && "
        "github.ref_name == 'preview/origins-tiros-1' && github.ref_name != github.event.repository.default_branch")
    assert preview['permissions'] == {'contents':'read'}
    assert not preview.get('environment')
    assert preview['timeout-minutes'] == '10'
    assert preview['steps'][1]['with'] == {'persist-credentials':'false'}
    secrets = sorted(set(v for step in preview['steps'] for v in step.get('env', {}).values() if 'secrets.' in v))
    assert secrets == ['${{ secrets.GROQ_API_KEY }}', '${{ secrets.OPENROUTER_API_KEY }}']
    assert not any('upload-artifact' in step.get('uses','') for step in preview['steps'])
    current = [workflow(path.name) for path in ROOT.glob('*.yml')]
    assert not [x['name'] for x in current if isinstance(x.get('on'),dict) and 'push' in x['on']]
    downstream = [x for x in current if isinstance(x.get('on'),dict) and 'workflow_run' in x['on']]
    assert [(x['name'], x['on']['workflow_run']['branches']) for x in downstream] == [('Recover missing daily Reels',['main'])]
    assert o['name'] in downstream[0]['on']['workflow_run']['workflows']
    assert '[preview] Archive TIROS' in o['run-name']
