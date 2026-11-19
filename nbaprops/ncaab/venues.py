"""NCAAM venue locations (M2, 2026-11-19): every ESPN venue's city / state -> latitude, longitude, elevation from the
GeoNames cities1000 file (free, data/raw/geo/cities1000.txt; download.geonames.org/export/dump). Team home = the venue
it hosts most non-neutral home games at. Written to reference/ncaab_venues.csv (unmatched venues logged, kept with NaN).
    python -m nbaprops.ncaab.venues"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
GEO = ROOT / "data" / "raw" / "geo" / "cities1000.txt"
OUT = ROOT / "reference" / "ncaab_venues.csv"
GCOLS = ["geonameid", "name", "asciiname", "alternatenames", "lat", "lon", "fclass", "fcode", "country", "cc2", "admin1",
         "admin2", "admin3", "admin4", "population", "elevation", "dem", "tz", "moddate"]
STATES = {"Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
          "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC", "Florida": "FL", "Georgia": "GA", "Hawaii": "HI",
          "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
          "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS",
          "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV", "New Hampshire": "NH", "New Jersey": "NJ",
          "New Mexico": "NM", "New York": "NY", "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK",
          "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD",
          "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA",
          "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY"}


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\bst\.?\b", "saint", s); s = re.sub(r"\bft\.?\b", "fort", s); s = re.sub(r"\bmt\.?\b", "mount", s)
    return re.sub(r"[^a-z ]", "", s).strip()


def build() -> pd.DataFrame:
    g = pd.read_csv(GEO, sep="\t", names=GCOLS, usecols=["name", "asciiname", "lat", "lon", "country", "admin1",
                                                          "population", "elevation", "dem"], low_memory=False)
    g = g[g.country == "US"].copy()
    g["elev"] = g.elevation.where(g.elevation.notna(), g.dem).astype(float)
    g["key"] = g.asciiname.map(norm) + "|" + g.admin1
    g = g.sort_values("population", ascending=False).drop_duplicates("key").set_index("key")
    v = []
    for y in range(2019, 2028):
        f = ROOT / "data" / "raw" / "ncaab" / f"mbb_schedule_{y}.parquet"
        if f.exists():
            s = pd.read_parquet(f, columns=["venue_id", "venue_full_name", "venue_address_city", "venue_address_state"])
            v.append(s)
    v = pd.concat(v).dropna(subset=["venue_id"]).drop_duplicates("venue_id", keep="last")
    v["venue_id"] = v.venue_id.astype(str).str.replace(r"\.0$", "", regex=True)
    st = v.venue_address_state.map(lambda s: STATES.get(str(s), str(s)))
    v["key"] = v.venue_address_city.map(norm) + "|" + st
    v = v.join(g[["lat", "lon", "elev"]], on="key")
    v = v.rename(columns={"venue_full_name": "venue", "venue_address_city": "city", "venue_address_state": "state"})
    v = v[["venue_id", "venue", "city", "state", "lat", "lon", "elev"]]
    v.to_csv(OUT, index=False)
    return v


def haversine_mi(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * np.arcsin(np.sqrt(a))


if __name__ == "__main__":
    v = build()
    print(len(v), "venues;", int(v.lat.notna().sum()), "located;", "unmatched sample:")
    print(v[v.lat.isna()].head(15).to_string(index=False))
