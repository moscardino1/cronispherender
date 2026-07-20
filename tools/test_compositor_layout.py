from PIL import Image, ImageDraw

from tools.compositor import (
    FONT_HEADLINE,
    _fit_font_for_box,
    _full_image_cover_text_positions,
    _full_image_cover_title_center_y,
    _load_font,
    _news_cut_title_body_gap,
    _wrap_text_to_pixels,
)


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


if __name__ == "__main__":
    test_signal_full_image_cover_title_sits_higher_than_legacy_center()
    test_signal_full_image_body_clears_three_line_title()
    test_market_open_news_cut_title_body_gap_has_breathing_room()
    print("compositor layout tests passed")
