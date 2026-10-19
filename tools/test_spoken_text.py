import pytest
from tools.spoken_text import complete_sentences
from tools.youtube_daily import _fit_daily_video_narration, _daily_briefing_point, DailyStory


@pytest.mark.parametrize("text,expected", [
    ("The U.S. jobs report matters. Rates could change.", ["The U.S. jobs report matters.", "Rates could change."]),
    ("Will the upcoming U.S. jobs report change rates? Australia faces another question.",
     ["Will the upcoming U.S. jobs report change rates?", "Australia faces another question."]),
    ("Dr. Smith works at A.I. Labs. Costs rose 3.5 percent.", ["Dr. Smith works at A.I. Labs.", "Costs rose 3.5 percent."]),
    ("Exports reach the U.S. The currency matters.", ["Exports reach the U.S.", "The currency matters."]),
    ("Will the upcoming U.S.", []),
    ('The company named the event "Pro and Tell." It starts next week.',
     ['The company named the event "Pro and Tell."', 'It starts next week.']),
    ('They asked “Will the display change?” The date is confirmed.',
     ['They asked “Will the display change?”', 'The date is confirmed.']),
    ('It launched in the U.S.” The price is unchanged.',
     ['It launched in the U.S.”', 'The price is unchanged.']),
    ('The company called it "the next thing will."', []),
])
def test_abbreviations_do_not_create_fake_sentences(text, expected):
    assert complete_sentences(text) == expected


def test_question_fragment_cannot_enter_caption_extraction_or_audio_fit():
    story = DailyStory("market_open", "Jobs and rates", "Watch borrowing costs. Will the upcoming U.S. jobs report change rates?", [], "")
    assert "Will" not in _daily_briefing_point(story)
    with pytest.raises(ValueError):
        _fit_daily_video_narration("Will the upcoming U.S. jobs report change the path of rates?", 3, 1)
