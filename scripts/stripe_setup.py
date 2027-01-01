"""Create PropPredictor's Stripe plans and discount codes (idempotent; user 2026-11-26).

    python -m scripts.stripe_setup            # test mode (sk_test_ / rk_test_ key)
    python -m scripts.stripe_setup --live     # live mode, same objects, after checkout is tested
    python -m scripts.stripe_setup --webhook https://<site>/api/stripe-webhook
                                              # + the webhook endpoint; its signing secret goes to .env as
                                              # STRIPE_WEBHOOK_SECRET (never printed) for the Cloudflare secret

Reads STRIPE_SECRET_KEY from .env (never printed). Re-running is safe: products and coupons use fixed ids,
prices are found by lookup_key, promotion codes by code. Existing objects are reported, not changed.
The 7-day trial is set on the Checkout session, not on the prices; its $1 fee is the one-time price trial_fee (2026-12-13).

Plans (pricing doc "PropPredictor Pricing Strategy"): Pro $19.99/mo, $199/yr; Sharp $39.99/mo, $399/yr.
Codes (Stripe can't delete a promotion code; it expires on its own or can be switched off; anyone who already
redeemed keeps the discount):
    waitlist  50% off forever          (founding price lock)  first-time customers, expires EXPIRES_AT
    members   25% off for 3 months                            first-time customers, expires EXPIRES_AT
    test      100% off the first month, 1 redemption total (the owner's real-card check)
"""
from __future__ import annotations

import argparse
import secrets
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

API = "https://api.stripe.com/v1"
ROOT = Path(__file__).resolve().parents[1]

PRODUCTS = {
    "pp_pro": {"name": "PropPredictor Pro",
               "description": "Every edge, the full board and all member tools."},
    "pp_sharp": {"name": "PropPredictor Sharp",
                 "description": "Everything in Pro plus the sharp tools."},
    # $1 paid trial (2026-12-13, user: the first 3 free-trial renewals all declined on empty cards). Charged at checkout,
    # so an empty card fails before the trial starts. One-time price on the subscription's first invoice.
    "pp_trial": {"name": "PropPredictor 7-day trial",
                 "description": "7 days of the full plan. The plan price starts after the trial."},
}
PRICES = [  # lookup_key, product, cents, interval
    ("pro_monthly", "pp_pro", 1999, "month"),
    ("pro_yearly", "pp_pro", 19900, "year"),
    ("sharp_monthly", "pp_sharp", 3999, "month"),
    ("sharp_yearly", "pp_sharp", 39900, "year"),
    ("trial_fee", "pp_trial", 100, None),        # one-time
]
# Codes stop working at the end of 2026 (launch ~12/10-15 + about two weeks). expires_at can't be edited later:
# switch a code off sooner with active=false, or create a new one.
EXPIRES_AT = int(datetime(2026, 12, 31, 23, 59, tzinfo=ZoneInfo("America/New_York")).timestamp())
COUPONS = {
    "pp_waitlist_50": {"name": "Waitlist 50% off", "percent_off": 50, "duration": "forever"},
    "pp_members_25": {"name": "Members 25% off (3 months)", "percent_off": 25, "duration": "repeating",
                      "duration_in_months": 3},
    "pp_owner_test": {"name": "Owner test (first month free)", "percent_off": 100, "duration": "once"},
    # Holiday code (user 2026-12-18): 1 month from sign-up covers the first full charge after the 7-day trial
    # (a month of a monthly plan, or the whole first year of a yearly plan); not the $1 trial fee (Pro / Sharp only).
    "pp_holiday_20": {"name": "Holiday 20% off (first charge)", "percent_off": 20, "duration": "repeating",
                      "duration_in_months": 1},
    # New Year code (user 2027-01-01): same terms as HOLIDAY20, for the free-user email of 1/2
    "pp_newyear_20": {"name": "New Year 20% off (first charge)", "percent_off": 20, "duration": "repeating",
                      "duration_in_months": 1},
}
NEWYEAR_EXPIRES_AT = int(datetime(2027, 1, 4, 23, 59, tzinfo=ZoneInfo("America/New_York")).timestamp())
HOLIDAY_EXPIRES_AT = int(datetime(2027, 1, 1, 23, 59, tzinfo=ZoneInfo("America/New_York")).timestamp())
PROMOS = [  # coupon, code, extra params
    ("pp_waitlist_50", "FOUNDING50", {"expires_at": EXPIRES_AT,
                                       "restrictions[first_time_transaction]": "true"}),
    ("pp_members_25", "MEMBER25", {"expires_at": EXPIRES_AT,
                                    "restrictions[first_time_transaction]": "true"}),
    ("pp_owner_test", None, {"max_redemptions": 1, "expires_at": EXPIRES_AT}),  # code = random, printed once
    ("pp_holiday_20", "HOLIDAY20", {"expires_at": HOLIDAY_EXPIRES_AT,
                                     "restrictions[first_time_transaction]": "true"}),
    ("pp_newyear_20", "NEWYEAR20", {"expires_at": NEWYEAR_EXPIRES_AT,
                                     "restrictions[first_time_transaction]": "true"}),
]
WEBHOOK_EVENTS = ["checkout.session.completed", "customer.subscription.created", "customer.subscription.updated",
                  "customer.subscription.deleted", "customer.subscription.trial_will_end", "invoice.payment_failed"]
SITE = "https://theproppredictor.com"


def load_key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and line.split("=", 1)[0].strip() == "STRIPE_SECRET_KEY":
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("STRIPE_SECRET_KEY not found in .env")


class Stripe:
    def __init__(self, key: str):
        self.s = requests.Session()
        self.s.auth = (key, "")
        # Pinned so the request shapes below stay valid (newer versions moved promotion_codes.coupon
        # under promotion[coupon]).
        self.s.headers["Stripe-Version"] = "2024-06-20"

    def req(self, method: str, path: str, data: dict | None = None, ok404: bool = False):
        r = self.s.request(method, f"{API}/{path}", data=data if method == "POST" else None,
                           params=data if method == "GET" else None, timeout=30)
        if ok404 and r.status_code == 404:
            return None
        if r.status_code >= 400:
            err = r.json().get("error", {})
            sys.exit(f"Stripe {method} /{path} failed ({r.status_code}): {err.get('message')}")
        return r.json()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="allow a live key")
    ap.add_argument("--webhook", help="create the webhook endpoint at this URL")
    a = ap.parse_args()
    key = load_key()
    mode = "live" if key.startswith(("sk_live_", "rk_live_")) else "test" if key.startswith(("sk_test_", "rk_test_")) else None
    if mode is None:
        sys.exit("STRIPE_SECRET_KEY doesn't look like a Stripe secret / restricted key")
    if mode == "live" and not a.live:
        sys.exit("live key in .env: re-run with --live once checkout has been tested in test mode")
    if mode == "test" and a.live:
        sys.exit("--live given but the key is a test key")
    st = Stripe(key)
    print(f"Stripe {mode} mode")

    for pid, p in PRODUCTS.items():
        if st.req("GET", f"products/{pid}", ok404=True):
            print(f"  product {pid}: exists")
        else:
            st.req("POST", "products", {"id": pid, **p})
            print(f"  product {pid}: created")

    have = {pr["lookup_key"]: pr for pr in st.req("GET", "prices", {
        "lookup_keys[]": [lk for lk, *_ in PRICES], "limit": 100})["data"]}
    for lk, pid, cents, interval in PRICES:
        if lk in have:
            print(f"  price {lk}: exists ({have[lk]['id']})")
            continue
        pr = st.req("POST", "prices", {"product": pid, "currency": "usd", "unit_amount": cents, "lookup_key": lk,
                                       "nickname": lk.replace("_", " "),
                                       **({"recurring[interval]": interval} if interval else {})})
        print(f"  price {lk}: created ${cents / 100:.2f}/{interval or 'once'} ({pr['id']})")

    for cid, c in COUPONS.items():
        if st.req("GET", f"coupons/{cid}", ok404=True):
            print(f"  coupon {cid}: exists")
            continue
        data = {"id": cid, **c}
        for i, pid in enumerate(PRODUCTS):  # Pro and Sharp only
            data[f"applies_to[products][{i}]"] = pid
        st.req("POST", "coupons", data)
        print(f"  coupon {cid}: created")

    for cid, code, extra in PROMOS:
        existing = st.req("GET", "promotion_codes", {"coupon": cid, "limit": 10})["data"]
        if existing:
            for pc in existing:
                print(f"  code for {cid}: exists ({pc['code']}, active={pc['active']}, "
                      f"used {pc['times_redeemed']})")
            continue
        code = code or f"PPTEST-{secrets.token_hex(4).upper()}"
        st.req("POST", "promotion_codes", {"coupon": cid, "code": code, **extra})
        print(f"  code for {cid}: created {code}")

    # Customer portal (cancel at period end, switch plans, update the card, invoices). Found by metadata[app].
    price_ids = {lk: pr["id"] for lk, pr in {pr["lookup_key"]: pr for pr in st.req("GET", "prices", {
        "lookup_keys[]": [lk for lk, *_ in PRICES], "limit": 100})["data"]}.items()}
    confs = [c for c in st.req("GET", "billing_portal/configurations", {"limit": 100})["data"]
             if c.get("metadata", {}).get("app") == "proppredictor"]
    if confs:
        print(f"  billing portal: exists ({confs[0]['id']})")
    else:
        data = {"metadata[app]": "proppredictor", "business_profile[headline]": "PropPredictor membership",
                "business_profile[privacy_policy_url]": f"{SITE}/privacy",
                "business_profile[terms_of_service_url]": f"{SITE}/terms",
                "default_return_url": f"{SITE}/account",
                "features[invoice_history][enabled]": "true",
                "features[payment_method_update][enabled]": "true",
                "features[subscription_cancel][enabled]": "true",
                "features[subscription_cancel][mode]": "at_period_end",
                "features[subscription_update][enabled]": "true",
                "features[subscription_update][default_allowed_updates][0]": "price",
                "features[subscription_update][proration_behavior]": "create_prorations"}
        for i, (pid, keys) in enumerate([("pp_pro", ["pro_monthly", "pro_yearly"]),
                                         ("pp_sharp", ["sharp_monthly", "sharp_yearly"])]):
            data[f"features[subscription_update][products][{i}][product]"] = pid
            for j, lk in enumerate(keys):
                data[f"features[subscription_update][products][{i}][prices][{j}]"] = price_ids[lk]
        c = st.req("POST", "billing_portal/configurations", data)
        print(f"  billing portal: created ({c['id']})")

    if a.webhook:
        hooks = [w for w in st.req("GET", "webhook_endpoints", {"limit": 100})["data"] if w["url"] == a.webhook]
        if hooks:
            print(f"  webhook {a.webhook}: exists ({hooks[0]['id']}); secret only shown at creation")
        else:
            data = {"url": a.webhook, "description": "PropPredictor site (subscriptions table)"}
            for i, ev in enumerate(WEBHOOK_EVENTS):
                data[f"enabled_events[{i}]"] = ev
            w = st.req("POST", "webhook_endpoints", data)
            env = ROOT / ".env"
            lines = [ln for ln in env.read_text(encoding="utf-8").splitlines()
                     if ln.split("=", 1)[0].strip() != "STRIPE_WEBHOOK_SECRET"]
            env.write_text("\n".join(lines + [f"STRIPE_WEBHOOK_SECRET={w['secret']}"]) + "\n", encoding="utf-8")
            print(f"  webhook {a.webhook}: created ({w['id']}); signing secret saved to .env as STRIPE_WEBHOOK_SECRET")


if __name__ == "__main__":
    main()
