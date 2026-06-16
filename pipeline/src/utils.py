"""Small shared helpers: robust list parsing, table I/O, math."""
from __future__ import annotations

import ast
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


def parse_list(x) -> list:
    """Best-effort parse of a stringified python/JSON list into a python list.

    The CSV stores list fields like ``["a","b"]``. Many are malformed (doubled
    quotes, truncation). We never raise: a non-parseable scalar becomes ``[x]``
    and empty/NaN becomes ``[]``.
    """
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return []
    if isinstance(x, list):
        return x
    s = str(x).strip()
    if not s or s.lower() in ("nan", "none", "null", "[]"):
        return []
    for loader in (ast.literal_eval, json.loads):
        try:
            v = loader(s)
            if isinstance(v, list):
                return v
            return [v]
        except Exception:
            continue
    # Not a list literal -> treat the whole string as a single element.
    return [s]


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    """Great-circle distance in km between two (lat, lon) points."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _json_encode_object_columns(df: pd.DataFrame) -> pd.DataFrame:
    """For CSV fallback only: JSON-encode list/dict cells so they round-trip."""
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object:
            out[col] = out[col].map(
                lambda v: json.dumps(v, default=str) if isinstance(v, (list, dict)) else v
            )
    return out


def save_table(df: pd.DataFrame, path: Path) -> Path:
    """Write parquet if pyarrow is available, else CSV with JSON-encoded lists.

    Returns the actual path written (extension may change to .csv on fallback).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import pyarrow  # noqa: F401

        pq = path.with_suffix(".parquet")
        df.to_parquet(pq, index=False)
        return pq
    except Exception:
        csv = path.with_suffix(".csv")
        _json_encode_object_columns(df).to_csv(csv, index=False)
        return csv


def clip01(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


def as_bool(x) -> bool:
    """Coerce a possibly-stringified boolean (e.g. a CSV round-trip) to a real bool."""
    if isinstance(x, bool):
        return x
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return False
    return str(x).strip().lower() in ("true", "1", "t", "yes")
