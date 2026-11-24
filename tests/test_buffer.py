"""Buffer helpers (nbaprops/content/buffer.py): times, drafts vs auto, quotes, categories, input schema."""
import pytest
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


def test_list_card_from_studio_text():
    t = ("Our projected assists for tonight's slate: Jokic 9.5, Cade 8.7, Trae 8.7, Franz Wagner 6.6, Tatum 6.2. "
         "Each is projected for 32+ minutes. These are projections only, no picks here.")
    spec = cards.list_spec_from_text(t)
    assert spec["title"] == "Top projected assists tonight"
    assert [(r["name"], r["value"]) for r in spec["rows"]] == [("Jokic", "9.5"), ("Cade", "8.7"), ("Trae", "8.7"),
                                                              ("Franz Wagner", "6.6"), ("Tatum", "6.2")]
    s2 = cards.list_spec_from_text("Our model has Luka at 4.4 threes tonight against Sacramento. Alexander-Walker 3.1, Murray 2.9")
    assert s2["title"] == "Top projected 3PM tonight" and [r["name"] for r in s2["rows"]] == ["Luka", "Alexander-Walker", "Murray"]
    assert cards.list_spec_from_text("31-21, +7.8u since Nov 19. The line moved our way 81% of the time.") is None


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


def test_instagram_reel_input_and_meta():
    row = {"post_date": "2026-11-19", "slot": "picks", "name": "ig_picks", "platform": "instagram", "body": "b",
           "post_at": "11:00 AM"}
    vid = {"video_url": "https://x/r.mp4", "thumb_url": "https://x/c.png"}
    i = buffer.check_input(buffer.post_input(row, "https://x/0.png", None, NOW, images=["https://x/0.png"], video=vid))
    assert i["assets"] == [{"video": {"url": "https://x/r.mp4"}}]
    assert i["metadata"] == {"instagram": {"type": "reel", "shouldShareToFeed": True}}
    x = buffer.post_input({**row, "platform": "x", "name": "x_prop_1"}, "https://x/0.png", None, NOW, video=vid)
    assert x["assets"] == [{"video": {"url": "https://x/r.mp4"}}]   # launch videos: any platform
    assert "metadata" not in x
    q = buffer.post_input({**row, "platform": "x", "name": "cashed_1"}, None, "123", NOW, video=vid)
    assert "assets" not in q and q["metadata"]["twitter"]["retweet"]["id"] == "123"   # a quote tweet stays a quote


def test_reel_timing_music_rotation_and_caption():
    import datetime as dt
    from nbaprops.content import reel, social
    assert reel.durations(5) == [3.0, 2.6, 2.6, 2.6, 3.0]
    assert reel.total_sec(5) == round(3 + 2.6 * 3 + 3 - 4 * reel.FADE, 3)
    g = reel.filter_graph(3, music=True)
    assert "xfade=transition=fade:duration=0.35:offset=2.650" in g and "offset=4.900" in g and "afade=t=out" in g
    assert "afade" not in reel.filter_graph(3, music=False)
    names = ["b.mp3", "a.mp3", "notes.txt", "c.m4a"]
    picks = {reel.track_for(dt.date(2026, 11, 19) + dt.timedelta(days=k), names) for k in range(3)}
    assert picks == {"a.mp3", "b.mp3", "c.m4a"} and reel.track_for(dt.date(2026, 11, 19), []) is None
    c = {"player_name": "Jayson Tatum", "team": "BOS", "side": "over", "market": "reb", "line": 7.5}
    assert social.cover_spec([c, c], reel=True)["title"] == "2 NBA props our model likes tonight"
    assert "in the video" in social.picks_caption([], None, "Nov 19", None, reel=True)


def test_reel_renders_mp4(tmp_path):
    import datetime as dt
    import struct
    import zlib
    from nbaprops.content import reel
    if not reel.ffmpeg_bin():
        pytest.skip("no ffmpeg")

    def png(path, rgb):                          # tiny solid PNG, scaled up by the filter graph
        raw = b"".join(b"\x00" + bytes(rgb) * 9 for _ in range(16))
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 9, 16, 8, 2, 0, 0, 0))
                         + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
        return path
    frames = [png(tmp_path / f"{k}.png", (20 * k, 200, 60)) for k in range(3)]
    out = reel.make_reel(frames, tmp_path / "r.mp4", dt.date(2026, 11, 19), "local-none")
    assert out.stat().st_size > 10_000
