"""P2 (features) - row-level signals that feed the heuristic and the ML model.

Everything here is pure-Python / geo and needs NO LLM. Produces, per row:
  geography:  s_coord, s_pin, s_addr, state_f, spread_km, spread_f
  dispersion: n_domains, offtopic_frac, n_sources, n_sources_distinct, src_dedup_ratio, disp_f
  C_offline:  state_f * spread_f * disp_f   (attribution factor applied later, with LLM)
  A, S, R   : authority / consistency / recency components
  plus auxiliary counts used for Confidence and ML features.
"""
from __future__ import annotations

import math
from urllib.parse import urlparse

import numpy as np
import pandas as pd

from . import config as C
from .geo import get_geo_index
from .utils import clip01, haversine_km


# --------------------------------------------------------------------------- #
def _domain(u) -> str | None:
    s = str(u).strip().lower()
    if not s or s in ("nan", "none"):
        return None
    if "://" not in s:
        s = "http://" + s
    net = urlparse(s).netloc
    if net.startswith("www."):
        net = net[4:]
    return net or None


def _row_domains(row) -> set[str]:
    ds = set()
    for key in ("source_urls_list", "websites_list"):
        for u in row.get(key) or []:
            d = _domain(u)
            if d:
                ds.add(d)
    return ds


def _state_factor(states: list[str]) -> float:
    avail = [s for s in states if s]
    n, u = len(avail), len(set(avail))
    if n <= 1 or u == 1:
        return 1.0
    if n == 2:
        return 0.4
    if u == 2:          # n == 3
        return 0.6
    return 0.2          # n == 3, all distinct


def _spread_factor(km) -> float:
    if km is None:
        return 1.0
    for thresh, val in C.SPREAD_KM_BANDS:
        if km < thresh:
            return val
    return C.SPREAD_KM_BANDS[-1][1]


def _disp_factor(n_dom: int) -> float:
    span = C.DISP_DOMAIN_HIGH - C.DISP_DOMAIN_LOW
    raw = 1.0 - 0.4 * max(0, n_dom - C.DISP_DOMAIN_LOW) / span
    return clip01(max(C.DISP_DOMAIN_FLOOR, raw))


def _authority(row, domains: set[str], name_tokens: set[str]) -> tuple[float, float]:
    w = [C.AUTH.get(str(t), 0.3) for t in (row.get("source_types_list") or [])]
    if not w:
        w = [0.3]
    a_base = 0.7 * max(w) + 0.3 * (sum(w) / len(w))
    offtopic_frac = (
        sum(1 for d in domains if d in C.OFFTOPIC_DOMAINS) / len(domains) if domains else 0.0
    )
    gov_bonus = 0.0
    for d in domains:
        if d.endswith(".gov.in") or d.endswith(".nic.in"):
            gov_bonus = 0.1
            break
        toks = set(d.replace("-", ".").split("."))
        if name_tokens & toks:
            gov_bonus = 0.1
    A = clip01(a_base + gov_bonus - 0.15 * offtopic_frac)
    return A, offtopic_frac


def _consistency(row, geo, s_pin, s_addr) -> float:
    checks = []
    pin = row.get("pincode")
    if pin:
        checks.append(1 if pin in geo.pin2state else 0)
    if s_pin and s_addr:
        checks.append(1 if s_pin == s_addr else 0)
    if s_addr:
        cm = geo.coord_in_state(row.get("lat"), row.get("lon"), s_addr)
        if cm is not None:
            checks.append(1 if cm else 0)
    return float(np.mean(checks)) if checks else 0.5


def _recency(row) -> tuple[float, bool]:
    dates = [d for d in (row.get("recency_date"), row.get("social_date")) if pd.notna(d)]
    if not dates:
        return C.RECENCY_NULL, False
    d = max(dates)
    age = (C.TODAY - d.date()).days / 365.25
    return clip01(math.exp(-max(age, 0.0) / C.RECENCY_TAU)), True


def _name_tokens(name) -> set[str]:
    if not name or pd.isna(name):
        return set()
    return {t for t in "".join(c if c.isalnum() else " " for c in str(name).lower()).split() if len(t) >= 4}


# --------------------------------------------------------------------------- #
def compute_features(df: pd.DataFrame, geo=None) -> pd.DataFrame:
    geo = geo or get_geo_index()
    rows = []
    for _, row in df.iterrows():
        s_coord = geo.coord2state(row.get("lat"), row.get("lon"))
        s_pin = geo.pin_state(row.get("pincode"))
        s_addr = geo.norm_state(row.get("address_stateOrRegion"))

        state_f = _state_factor([s_coord, s_pin, s_addr])

        spread_km = None
        pt = geo.pin_point(row.get("pincode"))
        if pt and pd.notna(row.get("lat")) and pd.notna(row.get("lon")):
            spread_km = haversine_km(row["lat"], row["lon"], pt[0], pt[1])
        spread_f = _spread_factor(spread_km)

        domains = _row_domains(row)
        n_dom = len(domains)
        disp_f = _disp_factor(n_dom)

        c_offline = clip01(state_f * spread_f * disp_f)

        name_tokens = _name_tokens(row.get("name"))
        A, offtopic_frac = _authority(row, domains, name_tokens)
        S = _consistency(row, geo, s_pin, s_addr)
        R, valid_recency = _recency(row)

        src_ids = row.get("source_ids_list") or []
        n_src, n_src_d = len(src_ids), len(set(map(str, src_ids)))

        rows.append({
            "unique_id": row.get("unique_id"),
            "name": row.get("name"),
            "s_coord": s_coord, "s_pin": s_pin, "s_addr": s_addr,
            "state_f": state_f, "spread_km": spread_km, "spread_f": spread_f,
            "n_domains": n_dom, "offtopic_frac": offtopic_frac, "disp_f": disp_f,
            "C_offline": c_offline,
            "A": A, "S": S, "R": R, "valid_recency": valid_recency,
            "n_sources": n_src, "n_sources_distinct": n_src_d,
            "src_dedup_ratio": (n_src_d / n_src) if n_src else np.nan,
            "n_specialties": len(row.get("specialties_dedup") or []),
            "has_geo": bool(pd.notna(row.get("lat")) or row.get("pincode")),
            "struct_shift": bool(row.get("struct_shift")),
        })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    from .clean import load_clean
    df = load_clean()
    feats = compute_features(df)
    print(feats[["C_offline", "A", "S", "R"]].describe().round(3).to_string())
    av = feats[feats.name == "Aravind Eye Hospital"]
    if len(av):
        print("\nAravind:\n", av[["s_coord", "s_pin", "s_addr", "state_f", "spread_km",
                                   "C_offline", "A", "S", "R"]].to_string())
