import json
from pathlib import Path

import pytest

from tools.evening_script import (EvidenceBindingUnavailable, draft_errors, repair_numeric_bindings,
                                  resolve_evidence)


def test_archived_news_binds_values_to_two_source_passages_without_rewriting(tmp_path, monkeypatch):
    folder = Path(__file__).parent / 'fixtures/news_45720941078'
    sources = json.loads((folder / 'sources.json').read_text())
    narration = json.loads((folder / 'narration.json').read_text())['sentences'][2]
    draft = {'title': 'Nvidia Shares Declined', 'scenes': [{'narration': narration,
             'headline': 'Shares declined', 'evidence': []}]}
    errors = draft_errors(draft, sources)
    assert any('multiple sources' in error and '4.9' in error and '9.1' in error for error in errors)
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: {'evidence': [
        {'source_id': 's0', 'evidence_id': '8'}, {'source_id': 's1', 'evidence_id': '7'}]})
    repair_numeric_bindings(draft, sources, 'writer:free', tmp_path)
    resolve_evidence(draft, sources)
    assert draft['scenes'][0]['narration'] == narration
    assert {(item['source_id'], item['evidence_id']) for item in draft['scenes'][0]['evidence']} == {('s0', '8'), ('s1', '7')}
    assert not any('4.9' in error or '9.1' in error for error in draft_errors(draft, sources))


def test_invented_evidence_id_cannot_be_attached(tmp_path, monkeypatch):
    sources = [{'id': 's0', 'text': 'Nvidia fell 4.9 percent during the afternoon session.', 'newsroom': 'AP'}]
    draft = {'scenes': [{'narration': 'Nvidia fell 4.9 percent.', 'evidence': []}]}
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: {'evidence': [{'source_id': 's0', 'evidence_id': '999'}]})
    with pytest.raises(EvidenceBindingUnavailable):
        repair_numeric_bindings(draft, sources, 'writer:free', tmp_path)


def test_intraday_figure_cannot_be_bound_as_closing_figure(tmp_path, monkeypatch):
    sources = [{'id': 's0', 'text': 'Nvidia fell 9.1 percent at its intraday low before recovering.', 'newsroom': 'AP'}]
    draft = {'scenes': [{'narration': 'Nvidia closed down 9.1 percent.', 'evidence': []}]}
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: {'evidence': [{'source_id': 's0', 'evidence_id': '0'}]})
    with pytest.raises(EvidenceBindingUnavailable, match='closing figure'):
        repair_numeric_bindings(draft, sources, 'writer:free', tmp_path)


def test_equal_value_for_another_company_is_not_accepted(tmp_path, monkeypatch):
    sources = [{'id': 's0', 'text': 'AMD dropped 4.9 percent in afternoon trading.', 'newsroom': 'AP'}]
    draft = {'scenes': [{'narration': 'Nvidia fell 4.9 percent in afternoon trading.', 'evidence': []}]}
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: {'evidence': [{'source_id': 's0', 'evidence_id': '0'}]})
    with pytest.raises(EvidenceBindingUnavailable, match='company'):
        repair_numeric_bindings(draft, sources, 'writer:free', tmp_path)


def test_equal_number_with_wrong_unit_is_not_accepted(tmp_path, monkeypatch):
    sources = [{'id': 's0', 'text': 'Nvidia reported 4.9 billion dollars in revenue.', 'newsroom': 'AP'}]
    draft = {'scenes': [{'narration': 'Nvidia fell 4.9 percent.', 'evidence': []}]}
    monkeypatch.setattr('tools.openrouter_client.generate_json', lambda **kwargs: {'evidence': [{'source_id': 's0', 'evidence_id': '0'}]})
    with pytest.raises(EvidenceBindingUnavailable, match='matching unit'):
        repair_numeric_bindings(draft, sources, 'writer:free', tmp_path)
