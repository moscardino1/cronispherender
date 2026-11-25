"""Replay source-reviewed footage metadata from the failed mobile-phone run."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.tech_history_branding import require_video_sequence
from tools.tech_video_query_plan import provenance


@pytest.fixture
def archived():
    path = Path(__file__).parent / 'fixtures/origins_45536930115/video_provenance.json'
    return json.loads(path.read_text())


def test_original_query_accepted_without_new_provenance(archived):
    scenes = archived['scenes']
    records = archived['records'][1:]
    for index, record in enumerate(records):
        record['scene'] = index
    require_video_sequence({'scene_visuals': records}, scenes[1:])


def test_broadened_query_requires_matching_reviewed_scene_and_subject(archived):
    scenes, records = archived['scenes'], archived['records']
    with pytest.raises(ValueError, match='reviewed video'):
        require_video_sequence({'scene_visuals': records}, scenes)
    reviewed = records[0]['visual_review']
    timed_scene = {**scenes[0], **archived['timing'][0]}
    records[0]['query_provenance'] = provenance(timed_scene, 0, records[0]['stock_query'], reviewed)
    with patch('tools.tech_video_editor.policy_digest', return_value=reviewed['policy_sha256']):
        require_video_sequence({'scene_visuals': records}, scenes)
        for field, value in [('stock_query', 'airplane close up')]:
            bad = deepcopy(records)
            bad[0][field] = value
            with pytest.raises(ValueError):
                require_video_sequence({'scene_visuals': bad}, scenes)
        bad = deepcopy(records)
        bad[0]['query_provenance']['anchors'] = ['airplane']
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': bad}, scenes)
        changed = deepcopy(scenes)
        changed[0]['narration'] += ' Changed.'
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': records}, changed)
        bad = deepcopy(records)
        bad[0]['visual_review']['scene_sha256'] = 'stale'
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': bad}, scenes)
        bad = deepcopy(records)
        bad[0]['visual_review']['media_sha256'] = 'changed-media'
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': bad}, scenes)
        bad = deepcopy(records)
        bad[0]['visual_review']['verdict']['subject_visible'] = False
        with pytest.raises(ValueError):
            require_video_sequence({'scene_visuals': bad}, scenes)
