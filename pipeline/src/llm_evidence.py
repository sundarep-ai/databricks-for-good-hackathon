"""P4 - load the Databricks ``ai_query`` evidence export back into the pipeline.

Two layouts are accepted:

1. **Raw** (one row per facility) - columns ``unique_id, name, llm`` where ``llm``
   is the ai_query struct rendered as a string. The payload field is ``response``
   when ``failOnError => false`` (current SQL) or ``result`` in older exports, e.g.
   ``{'response': '{"claims": [{"specialty":..., "tier":..., "spans":[...], "same_facility":...}]}'}``
   (``data/escore.csv`` uses the ``result`` form - step 3's explode was not run).
   Both keys are accepted; prefer exporting the **Flat** layout below.
2. **Flat** (one row per claim) - columns ``unique_id, specialty, tier, same_facility, spans_json``.

Either way we return the dict ``score_claims`` consumes:
    {(unique_id, specialty_lower): {"tier", "spans", "same_facility"}}
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pandas as pd

_CLAIMS_RE = re.compile(r'\{\s*"claims"\s*:.*\}', re.DOTALL)


def _to_bool(x) -> bool:
    if isinstance(x, bool):
        return x
    return str(x).strip().lower() in ("true", "1", "t", "yes")


def _to_spans(x) -> list[str]:
    if isinstance(x, list):
        return [str(s) for s in x]
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return []
    try:
        v = json.loads(str(x))
        return [str(s) for s in v] if isinstance(v, list) else [str(v)]
    except Exception:
        return [str(x)]


def _extract_claims(cell) -> list[dict]:
    """Pull the ``claims`` list out of a raw ai_query ``llm`` cell."""
    if cell is None or (isinstance(cell, float) and pd.isna(cell)):
        return []
    s = str(cell).strip()
    if not s:
        return []

    inner = None
    # Attempt 1: it's a python-dict-literal like {'response': '<json>'} (the
    # ai_query STRUCT payload field when failOnError=>false), {'result': '<json>'}
    # (older escore.csv export) or {'claims': [...]}.
    try:
        outer = ast.literal_eval(s)
        if isinstance(outer, dict):
            inner = outer.get("response", outer.get("result", outer.get("claims", outer)))
        else:
            inner = outer
    except Exception:
        inner = None

    # Attempt 2: regex-grab the {"claims": ...} JSON object from the raw text
    if inner is None:
        m = _CLAIMS_RE.search(s)
        if m:
            inner = m.group(0)

    if isinstance(inner, str):
        try:
            inner = json.loads(inner)
        except Exception:
            m = _CLAIMS_RE.search(inner)
            try:
                inner = json.loads(m.group(0)) if m else None
            except Exception:
                inner = None

    if isinstance(inner, dict):
        return inner.get("claims", []) or []
    if isinstance(inner, list):
        return inner
    return []


def load_llm_evidence(path) -> dict:
    path = Path(path)
    df = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path, dtype=str)
    ev: dict = {}

    if "llm" in df.columns:                      # raw, one row per facility
        n_fac = n_fail = 0
        for _, r in df.iterrows():
            uid = r.get("unique_id")
            claims = _extract_claims(r.get("llm"))
            if not claims:
                n_fail += 1
                continue
            n_fac += 1
            for c in claims:
                _add(ev, uid, c.get("specialty"), c.get("tier"),
                     c.get("spans"), c.get("same_facility", True))
        load_llm_evidence.stats = {"facilities_parsed": n_fac, "parse_failures": n_fail}
    else:                                        # flat, one row per claim
        for _, r in df.iterrows():
            _add(ev, r.get("unique_id"), r.get("specialty"), r.get("tier"),
                 r.get("spans_json"), r.get("same_facility", True))
        load_llm_evidence.stats = {"rows": len(df)}
    return ev


def _add(ev, uid, spec, tier, spans, same_facility):
    if uid is None or spec is None or (isinstance(spec, float) and pd.isna(spec)):
        return
    try:
        tier = int(float(tier))
    except (TypeError, ValueError):
        tier = 0
    ev[(uid, str(spec).lower())] = {
        "tier": max(0, min(3, tier)),
        "spans": _to_spans(spans),
        "same_facility": _to_bool(same_facility),
    }


if __name__ == "__main__":
    import sys
    ev = load_llm_evidence(sys.argv[1] if len(sys.argv) > 1 else "data/escore.csv")
    print("parse stats:", getattr(load_llm_evidence, "stats", {}))
    print("total judged claims:", len(ev))
    tiers = pd.Series([v["tier"] for v in ev.values()]).value_counts().sort_index()
    print("tier distribution:\n", tiers.to_string())
    nsf = sum(1 for v in ev.values() if not v["same_facility"])
    print("claims flagged same_facility=False:", nsf,
          f"({nsf/max(len(ev),1)*100:.1f}%)")
