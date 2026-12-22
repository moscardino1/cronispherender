"""Published NYSE core trading calendar for the Daily Brief edition."""
from datetime import time

# https://www.nyse.com/trade/hours-calendars
HOLIDAYS = {
    2026: {"01-01", "01-19", "02-16", "04-03", "05-25", "06-19", "07-03", "09-07", "11-26", "12-25"},
    2027: {"01-01", "01-18", "02-15", "03-26", "05-31", "06-18", "07-05", "09-06", "11-25", "12-24"},
    2028: {"01-17", "02-21", "04-14", "05-29", "06-19", "07-04", "09-04", "11-23", "12-25"},
}
EARLY_CLOSES = {2026: {"11-27", "12-24"}, 2027: {"11-26"}, 2028: {"07-03", "11-24"}}


def session_close(day):
    """An unknown calendar year permits fresh Daily Brief reporting only."""
    stamp = day.strftime("%m-%d")
    holidays = HOLIDAYS.get(day.year)
    if holidays is None or day.weekday() >= 5 or stamp in holidays:
        return None
    return time(13) if stamp in EARLY_CLOSES[day.year] else time(16)
