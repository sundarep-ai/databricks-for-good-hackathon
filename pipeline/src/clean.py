"""P1 - load and normalise facilities.csv.

Produces a cleaned DataFrame with:
  * parsed list columns  (``<col>_list``)
  * float lat / lon, validated 6-digit pincode
  * sanitised dates (future / pre-1900 -> NaT)
  * sanitised numerics  (numberDoctors / capacity / yearEstablished)
  * a ``struct_shift`` flag for the column-shift corrupted rows
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from .utils import parse_list, save_table


def _to_date(series: pd.Series) -> pd.Series:
    d = pd.to_datetime(series, errors="coerce")
    today = pd.Timestamp(C.TODAY)
    bad = (d > today) | (d < pd.Timestamp("1900-01-01"))
    return d.mask(bad)


def _date_diagnostics(series: pd.Series) -> dict:
    """Parse a date column once, returning the cleaned series *and* forensic flags.

    ``clean`` masks corrupt dates to NaT (so recency scoring ignores them), while
    ``raw`` / ``is_future`` / ``is_invalid`` are preserved so the profiling and
    issue passes can still **count** the corruption — once a future date is masked
    to NaT it is indistinguishable from a missing date and cannot be counted.
    """
    raw = pd.to_datetime(series, errors="coerce")
    today = pd.Timestamp(C.TODAY)
    is_future = (raw > today).fillna(False)
    is_invalid = (raw < pd.Timestamp("1900-01-01")).fillna(False)
    clean = raw.mask(is_future | is_invalid)
    return {"clean": clean, "raw": raw, "is_future": is_future, "is_invalid": is_invalid}


def _to_num(series: pd.Series, lo: float, hi: float) -> pd.Series:
    v = pd.to_numeric(series, errors="coerce")
    return v.where((v >= lo) & (v <= hi))


def load_clean(path=C.FACILITIES_CSV) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])

    # ---- structural column-shift detection -------------------------------- #
    # Well-formed rows have country == India / countryCode == IN / org == facility.
    df["struct_shift"] = ~(
        df.get("address_country").eq("India")
        & df.get("address_countryCode").eq("IN")
        & df.get("organization_type").eq("facility")
    )

    # ---- list columns ----------------------------------------------------- #
    for col in C.LIST_COLUMNS:
        if col in df.columns:
            df[col + "_list"] = df[col].map(parse_list)

    # deduped specialties (candidate claims) + raw counts (for I)
    df["specialties_dedup"] = df["specialties_list"].map(
        lambda l: list(dict.fromkeys(str(s).strip() for s in l if str(s).strip()))
    )
    df["specialty_raw_counts"] = df["specialties_list"].map(_count_specialties)

    # ---- geo -------------------------------------------------------------- #
    df["lat"] = pd.to_numeric(df.get("latitude"), errors="coerce")
    df["lon"] = pd.to_numeric(df.get("longitude"), errors="coerce")
    # plausibility: India bounding box (generous)
    bad_geo = ~(df["lat"].between(6, 38) & df["lon"].between(67, 99))
    df.loc[bad_geo, ["lat", "lon"]] = np.nan

    df["pincode"] = df.get("address_zipOrPostcode").map(_clean_pin)

    # ---- dates / numerics ------------------------------------------------- #
    # recency_date is the *cleaned* (masked) date used for recency scoring; the
    # _raw / _is_future / _is_invalid columns survive so the profile + issue
    # passes can count corrupted dates (see _date_diagnostics).
    _rec = _date_diagnostics(df.get("recency_of_page_update"))
    df["recency_date"] = _rec["clean"]
    df["recency_date_raw"] = _rec["raw"]
    df["recency_date_is_future"] = _rec["is_future"]
    df["recency_date_is_invalid"] = _rec["is_invalid"]
    df["social_date"] = _to_date(df.get("post_metrics_most_recent_social_media_post_date"))
    df["numberDoctors_n"] = _to_num(df.get("numberDoctors"), 0, 5000)
    df["capacity_n"] = _to_num(df.get("capacity"), 0, 5000)
    df["yearEstablished_n"] = _to_num(df.get("yearEstablished"), 1800, C.TODAY.year)

    return df


def _clean_pin(x):
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    s = "".join(ch for ch in str(x) if ch.isdigit())
    return s if len(s) == 6 else None


def _count_specialties(lst) -> dict:
    counts: dict[str, int] = {}
    for s in lst:
        k = str(s).strip()
        if k:
            counts[k] = counts.get(k, 0) + 1
    return counts


def save_clean(df: pd.DataFrame, path=None):
    """Persist the cleaned facility table (dropping the in-memory ``_list`` cols)."""
    path = path or (C.OUT_DIR / "facilities_clean")
    keep = [c for c in df.columns if not c.endswith("_list")]
    return save_table(df[keep], path)


if __name__ == "__main__":
    df = load_clean()
    print("rows:", len(df), "| struct_shift:", int(df["struct_shift"].sum()))
    print("valid coords:", int(df["lat"].notna().sum()),
          "| valid pincodes:", int(df["pincode"].notna().sum()))
    print("future dates:", int(df["recency_date_is_future"].sum()),
          "| invalid dates:", int(df["recency_date_is_invalid"].sum()))
    out = save_clean(df)
    print("wrote", out)
