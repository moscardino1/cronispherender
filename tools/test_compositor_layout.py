import os
import tempfile
from PIL import Image, ImageDraw

import tools.compositor as compositor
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
    _studio_layout_mode,
    _wrap_text_to_pixels,
    composite_slide,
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
    assert len(text.split()) <= 16
    assert text.endswith(".")


def test_clean_cover_deck_text_removes_sourcey_tail() -> None:
    text = _clean_cover_deck_text(
        "OpenAI e Anthropic si scontrano - Bloomberg e FT segnalano un prezzo guerra "
        "tra le due startup statunitensi mentre i concorrenti cinesi avanzano."
    )
    assert len(text.split()) <= 16
    assert "Bloomberg" not in text
    assert "FT" not in text
    assert not text.lower().endswith((" di.", " mentre.", " per.", " con."))


def test_clean_editorial_keeps_short_titles_separate() -> None:
    captured = {}
    original_renderer = compositor._render_clean_editorial
    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")

    def fake_renderer(**kwargs):
        captured.update(kwargs)
        return Image.new("RGBA", (1080, 1350), "white")

    compositor._render_clean_editorial = fake_renderer
    os.environ["CRONISPHERE_VISUAL_STYLE"] = "clean_editorial"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            composite_slide(
                "Test volontari: Piu dialogo con Washington. Il meccanismo resta nei contratti.",
                2,
                f"{tmp}/slide.png",
                total_slides=3,
            )
    finally:
        compositor._render_clean_editorial = original_renderer
        if previous_style is None:
            os.environ.pop("CRONISPHERE_VISUAL_STYLE", None)
        else:
            os.environ["CRONISPHERE_VISUAL_STYLE"] = previous_style

    assert captured["title"] == "Test volontari"
    assert captured["body"].startswith("Piu dialogo")


def test_studio_magazine_renders_tech_signal_cover_and_internal() -> None:
    previous_style = os.environ.get("CRONISPHERE_VISUAL_STYLE")
    previous_slot = os.environ.get("CRONISPHERE_SCHEDULED_SLOT")
    os.environ["CRONISPHERE_VISUAL_STYLE"] = "studio_magazine"
    os.environ["CRONISPHERE_SCHEDULED_SLOT"] = "tech_signal"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            base_path = f"{tmp}/base.png"
            base = Image.new("RGB", (1400, 1100), (45, 84, 92))
            draw = ImageDraw.Draw(base)
            draw.rectangle((0, 0, 700, 1100), fill=(35, 48, 58))
            draw.rectangle((700, 0, 1400, 1100), fill=(132, 118, 86))
            draw.ellipse((440, 180, 1040, 780), fill=(178, 190, 196))
            base.save(base_path)

            cover_path = f"{tmp}/cover.png"
            internal_path = f"{tmp}/internal.png"
            composite_slide(
                "Prezzo AI in guerra: OpenAI e Anthropic si scontrano mentre i rivali cinesi avanzano.",
                1,
                cover_path,
                base_image_path=base_path,
                total_slides=3,
                source_label="Financial Times",
            )
            composite_slide(
                "Il meccanismo: La guerra dei prezzi non e marketing. Sposta margini, accesso al compute e potere negoziale dei clienti enterprise, obbligando i laboratori a scegliere tra crescita rapida e disciplina finanziaria.",
                2,
                internal_path,
                base_image_path=base_path,
                total_slides=3,
            )

            cover = Image.open(cover_path).convert("RGB")
            internal = Image.open(internal_path).convert("RGB")
            assert cover.size == (1080, 1350)
            assert internal.size == (1080, 1350)
            assert cover.getpixel((80, 60))[0] > 235
            assert cover.getpixel((60, 760))[0] > 235
            assert cover.getpixel((60, 1010))[0] < 20
            mode = _studio_layout_mode(internal_path, 2)
            probe = {
                "top": (60, 500),
                "right": (60, 120),
                "bottom": (60, 120),
                "left": (800, 120),
                "center": (100, 600),
            }[mode]
            assert internal.getpixel(probe)[0] > 235
    finally:
        if previous_style is None:
            os.environ.pop("CRONISPHERE_VISUAL_STYLE", None)
        else:
            os.environ["CRONISPHERE_VISUAL_STYLE"] = previous_style
        if previous_slot is None:
            os.environ.pop("CRONISPHERE_SCHEDULED_SLOT", None)
        else:
            os.environ["CRONISPHERE_SCHEDULED_SLOT"] = previous_slot


if __name__ == "__main__":
    test_signal_full_image_cover_title_sits_higher_than_legacy_center()
    test_signal_full_image_body_clears_three_line_title()
    test_market_open_news_cut_title_body_gap_has_breathing_room()
    test_clean_editorial_layout_keeps_chrome_out_of_text_regions()
    test_clean_cover_deck_text_stays_readable()
    test_clean_cover_deck_text_removes_sourcey_tail()
    test_clean_editorial_keeps_short_titles_separate()
    test_studio_magazine_renders_tech_signal_cover_and_internal()
    print("compositor layout tests passed")
