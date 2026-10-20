"""Local lines trigger: regular :03/:33 slots and the pre-tip dispatch ~10 min before each tip, once each."""
import datetime as dt

from scripts.trigger_lines import ET, due


def et(h, m):
    return dt.datetime(2026, 10, 20, h, m, tzinfo=ET)


TIPS = [et(15, 0), et(19, 0), et(19, 0), et(21, 30)]


def test_regular_slots_once_each():
    assert due(et(13, 3), TIPS, set()) == ["slot 13:00"]
    assert due(et(13, 7), TIPS, {"slot 13:00"}) == []
    assert due(et(13, 33), TIPS, set()) == ["slot 13:30"]
    assert due(et(13, 13), TIPS, set()) == []                     # outside minutes 3-7 of the half hour


def test_pretip_about_10_min_before_each_tip_time():
    assert due(et(14, 48), TIPS, set()) == ["pretip 15:00"]
    assert due(et(14, 53), TIPS, {"pretip 15:00"}) == []
    assert due(et(18, 48), TIPS, set()) == ["pretip 19:00"]       # two games, one dispatch
    assert due(et(21, 18), TIPS, set()) == ["pretip 21:30"]
    assert due(et(14, 43), TIPS, set()) == []                     # 17 min out: the slot run covers it
    assert due(et(21, 3), TIPS, set()) == ["slot 21:00"]
