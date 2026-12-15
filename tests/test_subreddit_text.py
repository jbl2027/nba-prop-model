from nbaprops.content.subreddit import clean


def test_no_records_and_we_voice():
    t = "We are 12-4 this season. I like the over here. My number is 24."
    assert clean(t) == "We like the over here. Our number is 24."


def test_drop_case_against_keeps_price_line():
    t = ("Our number is West Virginia by 35 and the line is 40.5. Pace helps us. The case against is real. "
         "WVU forces turnovers. No injury news either way. Bovada has +40.5 at -110; I'd pass below +39.")
    assert clean(t, drop_against=True) == ("Our number is West Virginia by 35 and the line is 40.5. Pace helps us. "
                                           "Bovada has +40.5 at -110; we'd pass below +39.")
    assert "case against" in clean(t)  # NBA notes / other text untouched by the filter
