from tools.compositor import _clean_slide_text
from tools.copy_polish import polish_social_text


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


if __name__ == "__main__":
    test_question_mark_does_not_gain_a_period()
    test_terminal_full_stop_is_removed_from_social_copy()
    test_internal_sentence_punctuation_is_preserved()
    test_question_boundary_remains_clean()
    print("copy polish tests passed")
