"""Injury PDF backfill: slot arithmetic (hourly before 2025-12-22, 15-min after) and name flipping."""
import datetime as dt

from scripts import injury_backfill as b


def test_first_slot_hourly_and_quarter_hour():
    assert b.first_slot(dt.datetime(2024, 1, 5, 18, 30)) == dt.datetime(2024, 1, 5, 18, 0)
    assert b.first_slot(dt.datetime(2026, 1, 5, 18, 40)) == dt.datetime(2026, 1, 5, 18, 30)
    assert b.pdf_path(dt.datetime(2026, 1, 5, 18, 30)).name == "1830.pdf"


def test_flip_matches_crosswalk_normalization():
    assert b._flip("Butler III, Jimmy") == "jimmy butler"
    assert b._flip("Jokić, Nikola") == "nikola jokic"
