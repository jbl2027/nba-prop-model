"""Novig collector / bot tools (nbaprops/novig.py, sql/085, docs/NOVIG_BOT.md).

  python -m scripts.novig run                      collect + evaluate + bot + grade once (same as the lines.yml step)
  python -m scripts.novig setup --mgmt-key-id ID --mgmt-pem PATH [--env paper] [--fund 1000]
        opens a bot subaccount with a fresh Ed25519 trading key (data/novig/<env>-trading.pem), funds it from the cash
        wallet, prints the trading key ID. Then: gh secret set NOVIG_KEY_ID / NOVIG_PRIVATE_KEY (scripts prints how).
  python -m scripts.novig status [--env paper]     balance, open orders, positions of the bot subaccount
  python -m scripts.novig cancel-all [--env paper] cancel every open order of the bot subaccount
  python -m scripts.novig report                   v_novig_bot by day
Keys are read from the environment / .env (NOVIG_KEY_ID, NOVIG_PRIVATE_KEY) and never printed.
"""
from __future__ import annotations

import argparse
import json
import logging
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _env():
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass


def cmd_setup(a) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from nbaprops import novig
    mg = novig.Client(a.env, key_id=a.mgmt_key_id, private_pem=Path(a.mgmt_pem).read_text())
    d = ROOT / "data" / "novig"
    d.mkdir(parents=True, exist_ok=True)
    pem_path = d / f"{a.env}-trading.pem"
    if pem_path.exists():
        raise SystemExit(f"{pem_path} exists already: delete it first if you really want a new subaccount")
    k = ed25519.Ed25519PrivateKey.generate()
    priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    pub = k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    code, r = mg.req("POST", "/v3/account/subaccounts", body={"label": a.label, "publicKey": pub, "algorithm": "Ed25519"})
    if code != 201:
        raise SystemExit(f"open subaccount failed: {code} {json.dumps(r)[:300]}")
    pem_path.write_text(priv)
    kid = r["keyId"]
    (d / f"{a.env}-trading.keyid").write_text(kid)
    print(f"subaccount opened: trading key {kid} (private key saved to {pem_path})")
    if a.fund:
        code, t = mg.req("POST", f"/v3/account/subaccounts/{kid}/transfer",
                         body={"direction": "fund", "amount": f"{a.fund:.5f}", "clientTransferId": f"bot-{uuid.uuid4().hex[:20]}"})
        print(f"fund ${a.fund:,.2f}: {code} {t.get('status') if isinstance(t, dict) else t}")
    print("\nNext (secrets never printed):\n"
          f"  gh secret set NOVIG_KEY_ID --body {kid}\n"
          f"  gh secret set NOVIG_PRIVATE_KEY < {pem_path}\n"
          "and in .env: NOVIG_KEY_ID=... and NOVIG_PRIVATE_KEY=\"<the PEM with \\n escapes>\"")
    if a.set_secrets:
        subprocess.run(["gh", "secret", "set", "NOVIG_KEY_ID", "--body", kid], check=True)
        with open(pem_path, "rb") as f:
            subprocess.run(["gh", "secret", "set", "NOVIG_PRIVATE_KEY"], stdin=f, check=True)
        print("GitHub secrets NOVIG_KEY_ID and NOVIG_PRIVATE_KEY set.")


def _client(env):
    from nbaprops import novig
    c = novig.Client(env)
    if not c.ready:
        pem = ROOT / "data" / "novig" / f"{env}-trading.pem"
        kid = ROOT / "data" / "novig" / f"{env}-trading.keyid"
        if pem.exists() and kid.exists():
            c = novig.Client(env, key_id=kid.read_text().strip(), private_pem=pem.read_text())
    if not c.ready:
        raise SystemExit("no Novig trading key (NOVIG_KEY_ID / NOVIG_PRIVATE_KEY or data/novig/<env>-trading.*)")
    return c


def cmd_status(a) -> None:
    c = _client(a.env)
    for path in (f"/v3/account/subaccounts/{c.key_id}/balance", "/v3/orders", "/v3/portfolio/positions"):
        code, r = c.req("GET", path)
        print(path, code, json.dumps(r, indent=1)[:1500])


def cmd_cancel_all(a) -> None:
    c = _client(a.env)
    code, r = c.req("DELETE", "/v3/orders")
    print(code, json.dumps(r)[:500])


def cmd_report(a) -> None:
    from nbaprops import db
    r = db.select("v_novig_bot", "*", order="et_date")
    print(r.to_string(index=False) if len(r) else "no bot orders yet")


def main() -> None:
    _env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("run")
    s = sp.add_parser("setup")
    s.add_argument("--mgmt-key-id", required=True)
    s.add_argument("--mgmt-pem", required=True)
    s.add_argument("--env", default="paper", choices=["paper", "production"])
    s.add_argument("--label", default="proppredictor-bot")
    s.add_argument("--fund", type=float, default=0)
    s.add_argument("--set-secrets", action="store_true")
    for name in ("status", "cancel-all"):
        x = sp.add_parser(name)
        x.add_argument("--env", default="paper", choices=["paper", "production"])
    sp.add_parser("report")
    a = ap.parse_args()
    if a.cmd == "run":
        from nbaprops import novig
        print(novig.run())
    elif a.cmd == "setup":
        cmd_setup(a)
    elif a.cmd == "status":
        cmd_status(a)
    elif a.cmd == "cancel-all":
        cmd_cancel_all(a)
    else:
        cmd_report(a)


if __name__ == "__main__":
    main()
