"""Buffer helpers (nbaprops/content/buffer.py): times, drafts vs auto, quotes, categories, input schema."""
import datetime as dt

from nbaprops.content import buffer, cards

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 15, 13, 0, tzinfo=UTC)          # 8:00 AM ET


def test_due_utc_formats_and_floor():
    day = dt.date(2026, 11, 15)
    assert buffer.due_utc(day, "11:45 AM", NOW) == dt.datetime(2026, 11, 15, 16, 45, tzinfo=UTC)
    assert buffer.due_utc(day, "13:00", NOW) == dt.datetime(2026, 11, 15, 18, 0, tzinfo=UTC)
    assert buffer.due_utc(day, "12:30 PM", NOW) == dt.datetime(2026, 11, 15, 17, 30, tzinfo=UTC)
    assert buffer.due_utc(day, "7:00 AM", NOW) == NOW + dt.timedelta(minutes=10)    # past -> 10 min from now
    assert buffer.due_utc(day, None, NOW) == NOW + dt.timedelta(minutes=10)


def test_post_input_draft_with_image_and_tag():
    row = {"post_date": "2026-11-15", "slot": "picks", "name": "x_prop_1", "body": "hello", "post_at": "11:45 AM"}
    i = buffer.post_input(row, "https://x/y.png", None, NOW)
    assert i["saveToDraft"] is True                 # before AUTO_FROM: draft
    assert i["channelId"] == buffer.CHANNEL_ID      # required by CreatePostInput (missed 2026-11-16)
    assert i["mode"] == "customScheduled" and i["dueAt"] == "2026-11-15T16:45:00.000Z"
    assert i["assets"] == [{"image": {"url": "https://x/y.png"}}]
    assert i["tagIds"] == [buffer.TAGS["picks"]]


def test_post_input_quote_has_no_image():
    row = {"post_date": "2026-11-15", "slot": "results", "name": "cashed_1", "body": "cashed", "post_at": "9:00 AM"}
    i = buffer.post_input(row, "https://x/y.png", "123", NOW)
    assert "assets" not in i
    assert i["metadata"] == {"twitter": {"retweet": {"id": "123", "comment": "cashed"}}}
    assert i["tagIds"] == [buffer.TAGS["results"]]


def test_quote_for_matches_original_card():
    orig = [{"image_path": "2026-11-14/picks-prop-a.png", "buffer_link": "https://x.com/PropPredictorAI/status/999"},
            {"image_path": "2026-11-14/picks-prop-b.png", "buffer_link": None}]
    assert buffer.quote_for({"name": "cashed_1", "image_path": "2026-11-14/picks-prop-a.png"}, orig) == "999"
    assert buffer.quote_for({"name": "cashed_2", "image_path": "2026-11-14/picks-prop-b.png"}, orig) is None
    assert buffer.quote_for({"name": "sheet", "image_path": "2026-11-14/picks-prop-a.png"}, orig) is None


def test_categories_and_public_path():
    assert [buffer.category(s) for s in ("picks", "studio", "results", "sheet")] == ["picks", "studio", "results", "results"]
    u = "https://abc.supabase.co/storage/v1/object/public/content-x/2026-11-15/xyz.png"
    assert buffer.public_path(u) == "2026-11-15/xyz.png"
    assert buffer.public_path("https://elsewhere/a.png") is None


def test_studio_card_html():
    spec = cards.season_card_spec({"picks": 868, "wins": 486, "losses": 382, "units": 46.03, "roi": 0.053, "clv_beat": 0.6978})
    assert [s["value"] for s in spec["stats"]] == ["486-382", "+46.0u", "+5.3%", "70%"]
    h = cards.studio_card({"type": "list", "title": "Top <5>", "rows": [{"name": "A", "team": "GSW", "value": "4.6"}]}, "Nov 15")
    assert "Top &lt;5&gt;" in h and "GSW" in h
    assert cards.season_card_spec({"picks": 0}) is None


def test_inputs_match_buffer_schema():
    """Every create / edit input passes check_input (2026-11-16: channelId missing, all posts failed)."""
    import pytest
    for slot, name, quote in [("picks", "x_prop_1", None), ("results", "cashed_1", "123"), ("studio", "x_studio_1", None)]:
        row = {"post_date": "2026-11-15", "slot": slot, "name": name, "body": "b", "post_at": "11:45 AM"}
        inp = buffer.check_input(buffer.post_input(row, "https://x/y.png", quote, NOW))
        e = buffer.edit_input("abc", inp)
        assert "channelId" not in e and e["id"] == "abc"
    with pytest.raises(ValueError, match="missing"):
        buffer.check_input({"text": "x", "mode": "customScheduled", "schedulingType": "automatic"})
    with pytest.raises(ValueError, match="unknown"):
        buffer.check_input({"id": "a", "channelId": "c"}, edit=True)


def test_schema_snapshot_is_current():
    """Live: Buffer's introspected input types still match our snapshot (skipped without BUFFER_API_KEY)."""
    import pytest
    if not buffer.enabled():
        pytest.skip("no BUFFER_API_KEY")
    q = "query($n:String!){ __type(name:$n){ inputFields { name defaultValue type { kind } } } }"
    for name, fields, req in [("CreatePostInput", buffer.CREATE_FIELDS, buffer.CREATE_REQUIRED),
                              ("EditPostInput", buffer.EDIT_FIELDS, buffer.EDIT_REQUIRED)]:
        f = buffer.gql(q, {"n": name})["__type"]["inputFields"]
        assert {x["name"] for x in f} == fields, name
        assert {x["name"] for x in f if x["type"]["kind"] == "NON_NULL" and x["defaultValue"] is None} == req, name


def test_auto_from_schedules_directly():
    """From AUTO_FROM (user's go 2026-11-16) posts are scheduled, not drafts; earlier dates stay drafts."""
    assert buffer.AUTO_FROM == dt.date(2026, 11, 17)
    now = dt.datetime(2026, 11, 17, 13, 0, tzinfo=UTC)
    row = {"post_date": "2026-11-17", "slot": "picks", "name": "x_prop_1", "body": "b", "post_at": "11:45 AM"}
    i = buffer.check_input(buffer.post_input(row, None, None, now))
    assert i["saveToDraft"] is False and i["mode"] == "customScheduled" and i["dueAt"] == "2026-11-17T16:45:00.000Z"
    assert buffer.auto(dt.date(2026, 11, 17)) and not buffer.auto(dt.date(2026, 11, 16))


def test_threads_mirror_and_inputs():
    """Threads (2026-11-16): X text minus the hashtag line (first tag kept), card post instead of a quote tweet."""
    from nbaprops.content import social
    x = {"post_date": "2026-11-17", "slot": "results", "name": "cashed_1", "platform": "x", "post_at": "9:00 AM",
         "body": "✅ CASHED\n\nTatum Over 7.5 Rebounds\n\n#NBAProps #PlayerProps #GamblingX", "image_path": "a/b.png"}
    t = social.threads_post(x)
    assert t["platform"] == "threads" and t["body"].endswith("Rebounds\n\n#NBAProps") and t["image_path"] == "a/b.png"
    i = buffer.check_input(buffer.post_input(t, "https://x/y.png", "123", NOW))
    assert i["channelId"] == buffer.CHANNELS["threads"] and "metadata" not in i
    assert i["assets"] == [{"image": {"url": "https://x/y.png"}}]


def test_instagram_carousel_and_story_inputs():
    from nbaprops.content import social
    row = {"post_date": "2026-11-17", "slot": "picks", "name": "ig_picks", "platform": "instagram", "body": "b",
           "post_at": "11:00 AM"}
    i = buffer.check_input(buffer.post_input(row, "https://x/0.png", None, NOW, images=[f"https://x/{k}.png" for k in range(12)]))
    assert i["channelId"] == buffer.CHANNELS["instagram"] and len(i["assets"]) == 10
    assert i["metadata"] == {"instagram": {"type": "post", "shouldShareToFeed": True}}
    s = buffer.post_input({**row, "slot": "sheet", "name": "ig_story"}, "https://x/0.png", None, NOW)
    assert s["metadata"] == {"instagram": {"type": "story", "shouldShareToFeed": False}}
    assert len(social.picks_caption([], None, "Nov 17", None).split("#")) - 1 == 5        # 5 hashtags max


def test_social_captions_clean():
    from nbaprops.content import social, slop
    c = {"player_name": "Jayson Tatum", "team": "BOS", "side": "over", "market": "reb", "stat_label": "REB",
         "line": 7.5, "best_line": 7.5, "best_price": -110, "best_book": "fanduel"}
    cap = social.picks_caption([c], {"legs": [1, 2, 3], "odds": 125, "book": "draftkings"}, "Nov 17",
                               {"picks": 10, "wins": 6, "losses": 4, "units": 1.5})
    assert "1. Jayson Tatum Over 7.5 REB" in cap and "+125" in cap and "link in bio" in cap and "—" not in cap
    assert not any(w in cap.lower() for w in ("lock", "guarantee", "21+"))
    assert social.cover_spec([c])["rows"][0]["value"] == "O 7.5 REB"


def test_live_channels_connected():
    """Live: the three channel ids are connected and unlocked (skipped without BUFFER_API_KEY)."""
    import pytest
    if not buffer.enabled():
        pytest.skip("no BUFFER_API_KEY")
    d = buffer.gql("query($o:OrganizationId!){ channels(input:{organizationId:$o}){ id service isLocked isDisconnected } }",
                   {"o": buffer.ORG_ID})["channels"]
    by = {c["id"]: c for c in d}
    for p, cid in buffer.CHANNELS.items():
        assert cid in by and not by[cid]["isLocked"] and not by[cid]["isDisconnected"], p


def test_story_frame_is_9x16_with_whole_card():
    from nbaprops.content import cards
    html = cards.story_frame(b"\x89PNG fake")
    assert (cards.STORY_W, cards.STORY_H) == (1080, 1920)
    assert "width:1080px;height:1920px" in html and "data:image/png;base64," in html
    assert "width:1000px;height:1250px" in html          # 4:5 card kept whole (not cropped / zoomed)
