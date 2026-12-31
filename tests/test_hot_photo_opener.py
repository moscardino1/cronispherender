from unittest.mock import Mock

from PIL import Image
import pytest

from tools import evening_render, evening_script, evening_publish, hot_photo_opener, manual_reel, one_button_hot, reel_visuals
from tools.white_opening_preflight import OpeningVisualUnfilmable, require_white_opening


def script():
    line = 'Friend added errands to its AI pendant.'
    return {'date': '2026-12-23', 'title': line, 'narration': line,
            'sources': [{'id': 'source1', 'text': f'An update to the AI pendant. {line}'}],
            'scenes': [{'narration': line, 'visual_query': 'AI pendant',
                        'evidence': [{'source_id': 'source1', 'quote': line}]}]}


def test_hot_build_reaches_photo_lookup_before_narration(tmp_path, monkeypatch):
    story = script()
    with pytest.raises(OpeningVisualUnfilmable):
        require_white_opening(story)
    base_photo = tmp_path / 'fixture.jpg'
    Image.new('RGB', (800, 900), (37, 43, 55)).save(base_photo)
    lookup = Mock(return_value=(base_photo, {'provider': 'Pexels', 'author': 'Synthetic test fixture',
        'source_url': 'https://www.pexels.com/photo/test-6/', 'url': 'https://images.pexels.com/photos/6/test.jpg',
        'license': 'Pexels License', 'license_url': reel_visuals.PEXELS_LICENSE, 'context': 'Illustrative photo',
        'description': 'A wearable AI pendant', 'query': 'AI pendant', 'sha256': evening_render.digest(base_photo)}))
    monkeypatch.setattr(reel_visuals, 'ensure_story_photo', lookup)
    monkeypatch.setattr(evening_script, 'build_script', Mock(return_value=story))
    monkeypatch.setattr(evening_publish, 'validate_artifact', Mock(return_value={}))
    monkeypatch.setattr(manual_reel, 'require_format', Mock())
    renderer = Mock()
    monkeypatch.setattr(evening_render, 'render', renderer)
    one_button_hot.build(tmp_path, story['sources'], {'date': story['date'], 'cover': {}, 'last_track': None,
                                                     'previous_meme_art': []}, None)
    assert lookup.call_args.args[0].visual_queries == [('AI pendant', ('ai pendant',))]
    assert renderer.call_args.kwargs['opening_still'][1].read_bytes() == base_photo.read_bytes()
    lookup.return_value[1]['description'] = 'A generic necklace'
    with pytest.raises(ValueError, match='lacks exact subject'):
        hot_photo_opener.prepare(story, tmp_path)


def test_no_bare_necklace_on_unfilmable_opening(tmp_path, monkeypatch):
    story = script()
    story['sources'][0]['text'] = 'No matching device in this evidence.'
    lookup = Mock()
    monkeypatch.setattr(reel_visuals, 'ensure_story_photo', lookup)
    with pytest.raises(OpeningVisualUnfilmable):
        hot_photo_opener.prepare(story, tmp_path)
    lookup.assert_not_called()


def test_hot_can_swap_an_abstract_opener_for_a_cited_physical_subject(tmp_path):
    from tools.white_opening_preflight import prepare_white_opening

    line = "The FCC restricted imports of DJI drones."
    shot = {"narration": line, "visual_query": "regulatory market access",
            "evidence": [{"source_id": "s0", "quote": line}]}
    story = {"one_button_hot": True, "date": "2026-12-24", "title": "DJI import restrictions",
             "narration": line, "sources": [{"id": "s0", "text": line}], "scenes": [shot]}
    repaired = prepare_white_opening(story, tmp_path, slot="hot")
    assert repaired["scenes"][0]["visual_subject_plan"]["subject"] == "drone"
    assert repaired["scenes"][0]["narration"] == line
    assert repaired["scenes"][0]["evidence"] == shot["evidence"]
    require_white_opening(repaired)
    assert prepare_white_opening(story, tmp_path, slot="hot") == repaired


def test_hot_opening_uses_evidence_bound_category_when_literal_noun_is_not_stock(tmp_path):
    from tools.white_opening_preflight import prepare_white_opening

    line = 'The company released a language model.'
    story = {'one_button_hot': True, 'date': '2026-12-31', 'title': line, 'narration': line,
             'sources': [{'id': 's0', 'text': line}],
             'scenes': [{'narration': line, 'visual_query': 'model release',
                         'evidence': [{'source_id': 's0', 'quote': line}]}]}
    opened = prepare_white_opening(story, tmp_path, slot='hot')
    assert opened['scenes'][0]['visual_query'] == 'computer software code'
    assert opened['scenes'][0]['visual_subject_plan']['subject'] == 'language model'
    assert opened['scenes'][0]['visual_subject_plan']['relationship'] == 'grounded category'
    require_white_opening(opened)


def test_hot_evidence_opening_tries_each_grounded_literal_subject(monkeypatch):
    from tools import white_opening_preflight as opening

    line = 'The company shipped a drone, camera and router.'
    scene = {'narration': line, 'visual_query': 'abstract shipment',
             'evidence': [{'source_id': 's0', 'quote': line}]}
    script = {'sources': [{'id': 's0', 'text': line}], 'scenes': [scene]}
    literal = [item for item in opening.evidence_opening_candidates(script, scene)
               if item['visual_subject_plan']['relationship'] == 'literal']
    assert len(literal) >= 3
    attempted = []
    monkeypatch.setattr(opening, 'valid_white_opening',
                        lambda candidate: candidate['scenes'][0]['visual_query'] == literal[2]['visual_query'])
    chosen = opening.evidence_opening(script, scene, before_try=lambda query: attempted.append(query) or True)
    assert chosen == literal[2]
    assert attempted == [item['visual_query'] for item in literal[:3]]


def test_hot_photo_retries_grounded_subjects_when_initial_plan_is_empty(monkeypatch, tmp_path):
    from tools import manual_reel_still

    story = script()
    photo = tmp_path / 'source.jpg'
    photo.write_bytes(b'licensed fixture photo')
    record = {'photo': {'provider': 'Pexels', 'query': 'AI pendant'}}
    subject = (Mock(), {'visual_query': 'AI pendant'})
    planning = Mock(side_effect=[None, subject])
    monkeypatch.setattr(hot_photo_opener, 'plan', planning)
    monkeypatch.setattr('tools.white_opening_preflight.evidence_opening_candidates',
                        lambda *_: [{'visual_query': 'AI pendant', 'visual_subject_plan': {'subject': 'AI pendant'}}])
    monkeypatch.setattr(manual_reel_still, 'select_subject_photo', Mock(return_value=(subject[0], photo, record)))
    monkeypatch.setattr(manual_reel_still, 'validate', Mock())
    _, saved, _ = hot_photo_opener.prepare(story, tmp_path)
    assert saved.read_bytes() == photo.read_bytes()
    assert planning.call_count == 2
    assert planning.call_args.args[0]['scenes'][0]['visual_query'] == 'AI pendant'


def test_photo_opener_accepts_concrete_subject_grounded_by_the_scene(monkeypatch):
    from types import SimpleNamespace
    from tools import white_opening_preflight
    from tools.white_footage import WHITE_METADATA_METHOD

    quote = "Meta's smart glasses record people in public spaces."
    scene = {"narration": "Meta smart glasses record people in public spaces.",
             "visual_query": "smart glasses recording",
             "evidence": [{"source_id": "source1", "quote": quote}]}
    story = SimpleNamespace(topic="Meta smart glasses", visual_queries=[
        ("smart glasses recording", ("smart glasses", "glasses"))])
    visual = {**scene, "visual_queries": story.visual_queries, "metadata_method": WHITE_METADATA_METHOD}
    script = {"date": "2026-12-24", "title": "Meta smart glasses", "narration": scene["narration"],
              "sources": [{"id": "source1", "text": quote}], "scenes": [scene]}
    monkeypatch.setattr(evening_render, "footage_scene_plan", lambda *args, **kwargs: (story, visual))
    monkeypatch.setattr(white_opening_preflight, "valid_white_opening", lambda *_: False)

    assert hot_photo_opener.plan(script) == (story, visual)


def test_photo_opener_recovers_a_subject_from_narration_and_cited_evidence(monkeypatch):
    from dataclasses import dataclass
    from tools import white_opening_preflight
    from tools.white_footage import WHITE_METADATA_METHOD

    @dataclass(frozen=True)
    class Story:
        topic: str
        visual_queries: list

    quote = "The FCC banned imports and sales of DJI drones and cameras."
    narration = "The FCC banned imports and sales of DJI drones and cameras."
    scene = {"narration": narration, "visual_query": "Engadget reports FCC banned",
             "evidence": [{"source_id": "source1", "quote": quote}]}
    story = Story(topic="DJI drones and cameras", visual_queries=[
        ("Engadget reports FCC banned", ("Engadget", "FCC"))])
    visual = {**scene, "visual_queries": story.visual_queries, "metadata_method": WHITE_METADATA_METHOD}
    script = {"date": "2026-12-24", "title": "FCC limits DJI devices", "narration": narration,
              "sources": [{"id": "source1", "text": quote}], "scenes": [scene]}
    monkeypatch.setattr(evening_render, "footage_scene_plan", lambda *args, **kwargs: (story, visual))
    monkeypatch.setattr(white_opening_preflight, "valid_white_opening", lambda *_: False)

    planned_story, planned_visual = hot_photo_opener.plan(script)
    assert planned_story.visual_queries[0] == ("drone", ("drone",))
    assert planned_visual["visual_queries"] == planned_story.visual_queries


def test_middle_hot_scene_uses_evidence_subject_when_visual_plan_is_abstract(tmp_path, monkeypatch):
    from tools import manual_reel_still
    from tools.youtube_daily import DailyStory

    quote = "The FCC banned imports and sales of DJI drones and cameras."
    scene = {"narration": quote, "visual_query": "Engadget reports FCC banned",
             "visual_queries": [("Engadget reports FCC banned", ("Engadget", "FCC"))],
             "evidence": [{"source_id": "source1", "quote": quote}]}
    still_file = tmp_path / "drone.jpg"
    Image.new("RGB", (800, 900), (37, 43, 55)).save(still_file)
    photo = {"provider": "Pexels", "source_url": "https://www.pexels.com/photo/dji-drone-6/",
             "url": "https://images.pexels.com/photos/6/drone.jpg", "author": "Fixture photographer",
             "license": "Pexels License", "license_url": reel_visuals.PEXELS_LICENSE,
             "context": "Illustrative photo", "description": "DJI drone in flight", "query": "drone",
             "sha256": evening_render.digest(still_file)}
    lookup = Mock(return_value=(still_file, photo))
    monkeypatch.setattr(reel_visuals, "ensure_story_photo", lookup)
    story = DailyStory("hot", "DJI drones", quote, [], "2026-12-24", visual_queries=scene["visual_queries"])

    result = manual_reel_still.select(story, scene, 2, tmp_path, set(), evidence_fallback=True)

    assert result[2]["kind"] == manual_reel_still.KIND
    assert result[2]["photo"]["query"] == "drone"
    assert lookup.call_args.args[0].visual_queries[0] == ("drone", ("drone",))
    manual_reel_still.validate(scene, result[2], 2)
