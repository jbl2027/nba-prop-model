"""Novig client math + signing (nbaprops/novig.py, sql/085)."""
import base64
import json
from pathlib import Path

import pytest

from nbaprops import novig

VEC = json.loads((Path(__file__).parent / "novig_signing_vectors.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("v", VEC["vectors"], ids=lambda v: v["id"])
def test_string_to_sign_vectors(v):
    i = v["input"]
    body = i["body"].encode() if isinstance(i["body"], str) else base64.b64decode(i.get("body_b64", ""))
    assert novig.string_to_sign(i["timestamp"], i["method"], i["path"], i["query"], body) == v["string_to_sign"]


@pytest.mark.parametrize("v", [v for v in VEC["vectors"] if v["algorithm"] == "ed25519"], ids=lambda v: v["id"])
def test_ed25519_signature_vectors(v):
    pem = VEC["keypairs"][v["keypair_id"]]["private_key_pkcs8_pem"]
    assert novig.sign(pem, v["string_to_sign"]) == v["signature"]       # Ed25519 is deterministic


def test_grid():
    assert novig.snap_down(0.667) == 0.665
    assert novig.snap_down(0.0505) == 0.05
    assert novig.snap_down(0.053) == 0.05
    assert novig.snap_down(0.9555) == 0.955
    assert novig.grid_up(0.05) == 0.055
    assert novig.grid_up(0.52) == 0.525
    assert novig.grid_up(0.945) == 0.95
    assert novig.grid_up(0.999) is None


def test_fee_and_ev():
    assert novig.fee_per(0.5, 0.03) == pytest.approx(0.0075)          # 0.75 cents per 100 contracts... per contract unit
    assert novig.fee_per(0.5, None) == 0
    # 55% at a 0.50 ask with the fee: 0.55 / 0.5075 - 1
    assert novig.ev_at(0.55, 0.50, 0.03) == pytest.approx(0.55 / 0.5075 - 1)
    assert novig.kelly(0.55, 0.50, 0.03) == pytest.approx((0.55 - 0.5075) / (1 - 0.5075))
    assert novig.kelly(0.40, 0.50, 0.03) == 0


def test_limit_price():
    # p = 0.60, need EV >= 4.5%: c <= 0.5742 -> price 0.565 (c = 0.5724) ok, 0.57 (c = 0.5774) not
    assert novig.max_price_for(0.60, 0.03, 0.045, 0.50, 0.75) == 0.565
    assert novig.max_price_for(0.60, 0.03, 0.045, 0.58, 0.75) is None


def test_walk_book():
    # buying OVER: under bids 0.48 x 100 (ask 0.52), 0.46 x 300 (ask 0.54), 0.44 x 500 (ask 0.56)
    lv = [{"price": "0.48", "qty": 100}, {"price": "0.46", "qty": 300}, {"price": "0.44", "qty": 500}]
    got, avg = novig.walk_book(lv, 0.54, 250)
    assert got == 250 and avg == pytest.approx((100 * 0.52 + 150 * 0.54) / 250)
    assert novig.walk_book(lv, 0.51, 250) == (0, 0.0)


def test_parse_market_and_sides():
    m = {"marketId": "m1", "eventId": "e1", "marketType": "POINTS_PROTECTED", "strike": "13.5", "startsTs": 1797899700000,
         "description": "Toumani Camara 13.5 POINTS_PROTECTED", "status": "OPEN",
         "fee": {"preGame": {"coefficient": "0.03"}, "live": {"coefficient": "0.06"}},
         "outcomes": [{"outcomeId": "o", "side": "OVER", "bid": {"price": "0.40", "qty": 500}, "last": "0.585"},
                      {"outcomeId": "u", "side": "UNDER", "bid": {"price": "0.42", "qty": 900}}]}
    r = novig.parse_market(m)
    assert r["player_name"] == "Toumani Camara" and r["market"] == "pts" and r["protected"] and r["strike"] == 13.5
    assert r["fee_pre"] == 0.03
    s = {x["side"]: x for x in novig.sides(r)}
    assert s["over"]["ask"] == 0.58 and s["over"]["ask_qty"] == 900 and s["over"]["outcome_id"] == "o"
    assert s["under"]["ask"] == 0.60 and s["under"]["ask_qty"] == 500
    assert novig.parse_market({**m, "marketType": "STEALS"}) is None
