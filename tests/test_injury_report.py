import datetime as dt

from nbaprops.sources.injury_report import report_url, slot_minutes

BASE = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_"


def test_hourly_format_before_switch():
    assert report_url(dt.datetime(2022, 1, 15, 17, 0)) == BASE + "2022-01-15_05PM.pdf"
    assert report_url(dt.datetime(2025, 12, 21, 11, 0)) == BASE + "2025-12-21_11AM.pdf"
    assert slot_minutes(dt.date(2025, 12, 21)) == 60


def test_quarter_hour_format_from_switch():
    assert report_url(dt.datetime(2025, 12, 22, 17, 15)) == BASE + "2025-12-22_05_15PM.pdf"
    assert report_url(dt.datetime(2026, 3, 10, 9, 0)) == BASE + "2026-03-10_09_00AM.pdf"
    assert slot_minutes(dt.date(2025, 12, 22)) == 15
