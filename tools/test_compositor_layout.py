from PIL import Image, ImageDraw

from tools.compositor import (
    FONT_HEADLINE,
    _clean_cover_deck_text,
    _clean_editorial_cover_layout,
    _clean_editorial_internal_layout,
    _fit_font_for_box,
    _full_image_cover_text_positions,
    _full_image_cover_title_center_y,
    _load_font,
    _news_cut_title_body_gap,
    _wrap_text_to_pixels,
)


def _boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def test_signal_full_image_cover_title_sits_higher_than_legacy_center() -> None:
    assert _full_image_cover_title_center_y("signal") == 740
    assert _full_image_cover_title_center_y("hipster_tabloid") == 824


def test_signal_full_image_body_clears_three_line_title() -> None:
    image = Image.new("RGB", (1080, 1350), "black")
    draw = ImageDraw.Draw(image)
    title = "META ANTHROPIC DEAL CHANGES THE COMPUTE MAP"
    title_font = _fit_font_for_box(draw, title, FONT_HEADLINE, 96, 38, 940, 280, spacing=-2)
    title_wrapped = _wrap_text_to_pixels(draw, title, title_font, 940)

    title_y, title_bottom, body_top = _full_image_cover_text_positions(
        draw,
        title_wrapped,
        title_font,
        _full_image_cover_title_center_y("signal"),
    )

    assert title_y < 640
    assert body_top - title_bottom >= 56


def test_market_open_news_cut_title_body_gap_has_breathing_room() -> None:
    assert _news_cut_title_body_gap(1) >= 44
    assert _news_cut_title_body_gap(2) >= 36


def test_clean_editorial_layout_keeps_chrome_out_of_text_regions() -> None:
    internal = _clean_editorial_internal_layout()
    assert internal["top_rule"][3] + 40 <= internal["content"][1]
    assert internal["source"][3] < internal["footer"][1]
    assert not _boxes_overlap(internal["page_tag"], internal["content"])

    cover = _clean_editorial_cover_layout()
    assert cover["content"][3] < cover["bottom_panel"][1]
    assert cover["deck"][3] < cover["footer"][1]
    assert not _boxes_overlap(cover["page_tag"], cover["content"])


def test_clean_cover_deck_text_stays_readable() -> None:
    text = _clean_cover_deck_text(
        "La questione non e soltanto un aggiornamento tecnico: e un cambio di equilibrio tra capitale, "
        "infrastruttura, regole pubbliche e potere negoziale delle piattaforme."
    )
    assert len(text.split()) <= 22
    assert text.endswith(".")


if __name__ == "__main__":
    test_signal_full_image_cover_title_sits_higher_than_legacy_center()
    test_signal_full_image_body_clears_three_line_title()
    test_market_open_news_cut_title_body_gap_has_breathing_room()
    test_clean_editorial_layout_keeps_chrome_out_of_text_regions()
    test_clean_cover_deck_text_stays_readable()
    print("compositor layout tests passed")
