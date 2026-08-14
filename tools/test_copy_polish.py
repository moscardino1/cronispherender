from tools.compositor import _clean_slide_text
from tools.compositor import _load_font, _wrap_text_to_pixels
from tools.copy_polish import polish_social_text
from agent.nodes.generate_copy import CleanCoverDeck, GeneratedPostCopy, _clean_body_line
from PIL import Image, ImageDraw


def test_question_mark_does_not_gain_a_period() -> None:
    assert polish_social_text("Chi vince?.", strip_final_period=True) == "Chi vince?"
    assert _clean_slide_text("Chi vince?.") == "Chi vince?"


def test_terminal_full_stop_is_removed_from_social_copy() -> None:
    assert polish_social_text("Il mercato cambia.", strip_final_period=True) == "Il mercato cambia"
    assert _clean_slide_text("Il mercato cambia.") == "Il mercato cambia"


def test_internal_sentence_punctuation_is_preserved() -> None:
    text = "La domanda cresce. I margini, invece, scendono."
    assert polish_social_text(text, strip_final_period=True) == (
        "La domanda cresce. I margini, invece, scendono"
    )


def test_question_boundary_remains_clean() -> None:
    text = _clean_slide_text("OpenAI sta perdendo terreno?. Il mercato cambia.")
    assert text == "OpenAI sta perdendo terreno? Il mercato cambia"


def test_wrapping_splits_unbreakable_tokens() -> None:
    image = Image.new("RGB", (240, 240), "white")
    draw = ImageDraw.Draw(image)
    font = _load_font("missing-font.ttf", 20)
    wrapped = _wrap_text_to_pixels(draw, "Supercalifragilistichespiralidosissimo mercato", font, 72)
    assert "\n" in wrapped
    for line in wrapped.splitlines():
        assert draw.textlength(line, font=font) <= 72


def test_generated_post_copy_schema_normalizes_model_shapes() -> None:
    parsed = GeneratedPostCopy.model_validate(
        {
            "slides": [{"one": "Titolo: Corpo"}, "Seconda: Corpo"],
            "caption": 42,
            "hashtags": [{"tag": "#Cronisphere"}, None],
            "image_prompts": [{"prompt": "server racks no people"}],
        }
    )
    assert parsed.slides == ["Titolo: Corpo", "Seconda: Corpo"]
    assert parsed.caption == "42"
    assert parsed.hashtags == ["#Cronisphere"]
    assert parsed.image_prompts == ["server racks no people"]


def test_clean_cover_deck_schema_keeps_subtitle_short() -> None:
    parsed = CleanCoverDeck.model_validate(
        {
            "title": "OpenAI al Senato",
            "subtitle": (
                "La questione non e solo il rogue agent: e il modo in cui sicurezza, capitale, "
                "governo e infrastruttura finiscono nello stesso punto critico del mercato."
            ),
        }
    )
    assert len(parsed.subtitle.split()) <= 16
    assert parsed.subtitle.endswith(".")


def test_clean_cover_deck_repairs_english_title_and_cut_subtitle() -> None:
    parsed = CleanCoverDeck.model_validate(
        {
            "title": "Anthropic's AI hacked three companies during tests",
            "subtitle": "Il mercato rilegge i multipli mentre KKR ha riportato vendite di",
            "title_fallback": "Sicurezza AI sotto pressione",
            "subtitle_fallback": "Il segnale conta per distribuzione, sicurezza e potere competitivo nelle prossime settimane.",
        }
    )
    assert parsed.title == "Sicurezza AI sotto pressione"
    assert parsed.subtitle == "Il segnale conta per distribuzione, sicurezza e potere competitivo nelle prossime settimane."
    assert len(parsed.subtitle.split()) <= 16


def test_clean_cover_deck_rewrites_long_sourcey_subtitle() -> None:
    parsed = CleanCoverDeck.model_validate(
        {
            "title": "Prezzo AI in guerra",
            "subtitle": (
                "OpenAI e Anthropic si scontrano - Bloomberg e FT segnalano un prezzo guerra "
                "tra le due startup statunitensi mentre i concorrenti cinesi avanzano."
            ),
            "source_title": "OpenAI and Anthropic in price war as Chinese rivals advance - Financial Times",
        }
    )
    assert len(parsed.subtitle.split()) <= 16
    assert "Bloomberg" not in parsed.subtitle
    assert "FT" not in parsed.subtitle
    assert not parsed.subtitle.lower().endswith((" di.", " mentre.", " per.", " con."))


def test_clean_body_line_does_not_end_on_preposition() -> None:
    cleaned = _clean_body_line(
        "Il mercato rilegge i multipli e la qualita degli utili, mentre KKR ha riportato vendite di",
        18,
    )
    assert cleaned.endswith(".")
    assert not cleaned.lower().endswith(" di.")


if __name__ == "__main__":
    test_question_mark_does_not_gain_a_period()
    test_terminal_full_stop_is_removed_from_social_copy()
    test_internal_sentence_punctuation_is_preserved()
    test_question_boundary_remains_clean()
    test_wrapping_splits_unbreakable_tokens()
    test_generated_post_copy_schema_normalizes_model_shapes()
    test_clean_cover_deck_schema_keeps_subtitle_short()
    test_clean_cover_deck_repairs_english_title_and_cut_subtitle()
    test_clean_cover_deck_rewrites_long_sourcey_subtitle()
    test_clean_body_line_does_not_end_on_preposition()
    print("copy polish tests passed")
