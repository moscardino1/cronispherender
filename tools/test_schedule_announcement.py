from tools.schedule_announcement import SCHEDULE_LINES, _schedule_layout


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def test_schedule_rows_clear_header_and_footer() -> None:
    layout = _schedule_layout()
    rows_top = int(layout["rows_top"])
    row_h = int(layout["row_h"])
    row_gap = int(layout["row_gap"])
    footer = layout["footer"]
    assert isinstance(footer, tuple)

    previous: tuple[int, int, int, int] | None = None
    for index, _line in enumerate(SCHEDULE_LINES):
        y = rows_top + index * (row_h + row_gap)
        row = (int(layout["content_left"]), y, int(layout["content_right"]), y + row_h)
        assert row[1] >= 500
        assert row[3] <= footer[1] - 28
        if previous:
            assert not _overlap(previous, row)
        previous = row


if __name__ == "__main__":
    test_schedule_rows_clear_header_and_footer()
    print("schedule announcement tests passed")
