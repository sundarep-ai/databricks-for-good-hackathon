"""Data-readiness profiling pass for the Review Desk (Track 4).

Reads the pipeline outputs (``out/facilities_clean.csv``, ``out/rows.csv``,
``out/claims.csv``) and writes two flat tables the Databricks app loads:

    out/column_profile.csv     -- per-column completeness + quality, one row/column
    out/readiness_summary.csv  -- dataset-level KPIs, one row per headline metric

Run:  ./hack/Scripts/python.exe -m src.profile
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from . import config as C
from .utils import as_bool, parse_list

# Fields a planner cannot place / trust a record without — drives the
# "critical field completeness" term of the readiness score.
CRITICAL_COLUMNS = [
    ("name", False), ("address_stateOrRegion", False), ("pincode", False),
    ("lat", False), ("lon", False), ("specialties", True),
]

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# Columns worth profiling for *planning* readiness, grouped + labelled so the UI
# can render them without hard-coding strings. (column, label, group, is_list)
PROFILE_COLUMNS = [
    ("name",                  "Facility name",        "Identity",     False),
    ("address_city",          "City",                 "Location",     False),
    ("address_stateOrRegion", "State / region",       "Location",     False),
    ("pincode",               "Pincode",              "Location",     False),
    ("lat",                   "Latitude",             "Location",     False),
    ("lon",                   "Longitude",            "Location",     False),
    ("recency_date",          "Last-updated date",    "Provenance",   False),
    ("source_urls",           "Source URLs",          "Provenance",   True),
    ("websites",              "Website",              "Contact",      True),
    ("phone_numbers",         "Phone",                "Contact",      True),
    ("email",                 "Email",                "Contact",      False),
    ("numberDoctors_n",       "Doctor count",         "Capacity",     False),
    ("capacity_n",            "Bed capacity",         "Capacity",     False),
    ("yearEstablished_n",     "Year established",     "Capacity",     False),
    ("specialties",           "Specialties (list)",   "Clinical",     True),
    ("procedure",             "Procedures (text)",    "Clinical",     True),
    ("equipment",             "Equipment (text)",     "Clinical",     True),
    ("capability",            "Capabilities (text)",  "Clinical",     True),
]


def _missing_mask(s: pd.Series, is_list: bool) -> pd.Series:
    """True where the cell carries no usable information."""
    if is_list:
        return ~s.map(lambda v: len(parse_list(v)) > 0)
    base = s.isna()
    if s.dtype == object:
        empty = s.astype(str).str.strip().str.lower().isin(["", "nan", "none", "null", "[]"])
        return base | empty
    return base


def _severity(fill_rate: float) -> str:
    if fill_rate >= 0.90:
        return "good"
    if fill_rate >= 0.60:
        return "warn"
    return "bad"


def build_column_profile(fac: pd.DataFrame) -> pd.DataFrame:
    n = len(fac)
    rows = []
    for col, label, group, is_list in PROFILE_COLUMNS:
        if col not in fac.columns:
            continue
        miss = _missing_mask(fac[col], is_list)
        n_missing = int(miss.sum())
        n_present = n - n_missing
        fill_rate = n_present / n if n else 0.0
        try:
            distinct = int(fac.loc[~miss, col].astype(str).nunique())
        except Exception:
            distinct = 0
        rows.append({
            "column": col,
            "label": label,
            "group": group,
            "n_present": n_present,
            "n_missing": n_missing,
            "fill_rate": round(fill_rate, 4),
            "missing_pct": round(100 * n_missing / n, 2) if n else 0.0,
            "distinct": distinct,
            "severity": _severity(fill_rate),
        })
    return pd.DataFrame(rows).sort_values("fill_rate").reset_index(drop=True)


def _kpi(metric, label, value, unit, severity, group, description):
    return {"metric": metric, "label": label, "value": round(float(value), 2),
            "unit": unit, "severity": severity, "group": group, "description": description}


def _critical_field_completeness(fac) -> float:
    """Mean fill rate across the fields a planner needs to place/trust a record."""
    rates = []
    for col, is_list in CRITICAL_COLUMNS:
        if col in fac.columns:
            miss = _missing_mask(fac[col], is_list)
            rates.append(1 - miss.mean())
    return float(np.mean(rates)) if rates else 0.0


def build_readiness_summary(fac, rows, claims, issues=None, queue=None) -> pd.DataFrame:
    # Distinct facilities (rows.csv can carry duplicate unique_ids).
    n_fac = int(rows["unique_id"].nunique()) if "unique_id" in rows else len(rows)
    n_claims = len(claims)

    pct_coherent = 100 * (rows["coherence"] >= 0.5).mean()
    n_merge = int(rows["merge_flag"].sum())
    pct_disputed = 100 * (claims["badge"] == C.BADGES["disputed"]).mean()
    pct_no_evidence = 100 * (claims["tier"] == 0).mean()
    n_struct = int(rows["struct_shift"].sum()) if "struct_shift" in rows else 0
    mean_coh = 100 * rows["coherence"].mean()
    mean_trust = 100 * claims["trust"].mean()

    # ---- review-burden inputs (how much human work the queue represents) ---- #
    # A "flagged" record is one with >=1 issue (i.e. present in the review queue).
    if queue is not None and len(queue):
        n_flagged = int(queue["unique_id"].nunique())
        n_high_sev = int((queue["severity_max"] == "high").sum()) if "severity_max" in queue else 0
    elif issues is not None and len(issues):
        n_flagged = int(issues["unique_id"].nunique())
        n_high_sev = int(issues.loc[issues["severity"] == "high", "unique_id"].nunique())
    else:
        n_flagged = n_high_sev = 0
    flagged_share = (n_flagged / n_fac) if n_fac else 0.0
    high_sev_share = (n_high_sev / n_fac) if n_fac else 0.0
    crit_completeness = _critical_field_completeness(fac)

    # geo + provenance hazards from the cleaned table
    n_missing_geo = int((_missing_mask(fac["lat"], False) | _missing_mask(fac["lon"], False)).sum()) \
        if {"lat", "lon"}.issubset(fac.columns) else 0
    # Future-date corruption must be counted from the *raw* diagnostics: the
    # cleaned recency_date column has already masked future dates to NaT, so
    # counting from it always yields 0.
    if "recency_date_is_future" in fac.columns:
        n_future = int(fac["recency_date_is_future"].map(as_bool).sum())
    elif "recency_date_raw" in fac.columns:
        rd = pd.to_datetime(fac["recency_date_raw"], errors="coerce")
        n_future = int((rd > pd.Timestamp(C.TODAY)).sum())
    else:
        n_future = 0

    # Two complementary 0-100 scores, kept transparent + auditable:
    #
    #   readiness  — post-clean *planning usability* (higher = better). Unlike the
    #                old score it no longer double-counts coherence, and it now
    #                folds in critical-field completeness and the issue burden
    #                (flagged share + high-severity rate) so it can't read "good"
    #                while most records are still in the review queue.
    #   review_burden — how much *human work* remains (higher = more). Splitting
    #                this out resolves the "75/100 good but 69% flagged" tension:
    #                they measure different axes.
    readiness = 100 * (
        0.25 * (pct_coherent / 100)            # coherent_share
        + 0.20 * (1 - pct_no_evidence / 100)   # evidence_coverage
        + 0.20 * (1 - pct_disputed / 100)      # non_disputed_claim_share
        + 0.15 * crit_completeness             # critical_field_completeness
        + 0.10 * (1 - flagged_share)           # unflagged_record_share
        + 0.10 * (1 - high_sev_share)          # inverse high-severity issue rate
    )
    review_burden = 100 * (
        0.40 * flagged_share
        + 0.30 * high_sev_share
        + 0.20 * (pct_disputed / 100)
        + 0.10 * (pct_no_evidence / 100)
    )

    def sev(good_if_low=None, good_if_high=None, val=0.0, warn=0.0, bad=0.0):
        if good_if_high is not None:
            return "good" if val >= good_if_high else ("warn" if val >= warn else "bad")
        return "good" if val <= good_if_low else ("warn" if val <= bad else "bad")

    out = [
        _kpi("readiness_score", "Dataset readiness", readiness, "/100",
             sev(good_if_high=70, warn=50, val=readiness), "headline",
             "Planning usability: coherence, evidence, non-disputed claims, critical-field "
             "completeness and issue burden (higher = better)."),
        _kpi("review_burden", "Review burden", review_burden, "/100",
             sev(good_if_low=25, bad=50, val=review_burden), "headline",
             "Human work remaining: flagged-record share, high-severity rate and "
             "disputed / unevidenced claims (lower = better)."),
        _kpi("total_facilities", "Facilities profiled", n_fac, "", "good", "headline",
             "Distinct facility records in the dataset."),
        _kpi("total_claims", "Capability claims", n_claims, "", "good", "headline",
             "(facility, specialty) claims scored."),
        _kpi("pct_coherent", "Coherent facilities", pct_coherent, "%",
             sev(good_if_high=80, warn=60, val=pct_coherent), "headline",
             "Share that look like one real place (coherence ≥ 0.5)."),
        _kpi("merge_flagged", "Likely merged records", n_merge, "",
             sev(good_if_low=n_fac * 0.05, bad=n_fac * 0.20, val=n_merge), "quality",
             "Low-coherence facilities — probable entity-resolution failures."),
        _kpi("pct_disputed", "Disputed claims", pct_disputed, "%",
             sev(good_if_low=5, bad=15, val=pct_disputed), "quality",
             "Claims whose evidence describes a different facility / contradictory geography."),
        _kpi("pct_no_evidence", "Claims w/o evidence", pct_no_evidence, "%",
             sev(good_if_low=25, bad=50, val=pct_no_evidence), "completeness",
             "Specialties asserted with no supporting free-text evidence (tier 0)."),
        _kpi("missing_geo", "Missing coordinates", n_missing_geo, "",
             sev(good_if_low=n_fac * 0.05, bad=n_fac * 0.20, val=n_missing_geo), "completeness",
             "Records with no usable latitude/longitude."),
        _kpi("future_dates", "Corrupted dates", n_future, "",
             sev(good_if_low=1, bad=50, val=n_future), "quality",
             "Records with a 'last updated' date in the future."),
        _kpi("struct_shifted", "Schema-shifted rows", n_struct, "",
             sev(good_if_low=1, bad=50, val=n_struct), "quality",
             "Rows whose columns appear misaligned during ingestion."),
        _kpi("mean_coherence", "Mean coherence", mean_coh, "/100", "good", "quality",
             "Average 'is this one place?' score."),
        _kpi("mean_trust", "Mean claim trust", mean_trust, "/100", "good", "quality",
             "Average trust across all claims."),
    ]
    return pd.DataFrame(out)


def main():
    print("[profile] loading pipeline outputs ...")
    fac = pd.read_csv(C.OUT_DIR / "facilities_clean.csv", low_memory=False)
    rows = pd.read_csv(C.OUT_DIR / "rows.csv")
    claims = pd.read_csv(C.OUT_DIR / "claims.csv")

    # issue burden feeds the readiness / review-burden split (optional: profile
    # still works if issues.py hasn't been run yet).
    def _maybe(name):
        p = C.OUT_DIR / name
        return pd.read_csv(p) if p.exists() else None
    queue = _maybe("review_queue.csv")
    issues = _maybe("facility_issues.csv")

    print(f"[profile] {len(fac):,} facilities | {len(claims):,} claims")
    colp = build_column_profile(fac)
    summ = build_readiness_summary(fac, rows, claims, issues=issues, queue=queue)

    colp.to_csv(C.OUT_DIR / "column_profile.csv", index=False)
    summ.to_csv(C.OUT_DIR / "readiness_summary.csv", index=False)

    print("\n--- column profile (worst fill first) ---")
    print(colp[["column", "fill_rate", "missing_pct", "severity"]].head(12).to_string(index=False))
    print("\n--- readiness summary (headline) ---")
    print(summ[summ.group == "headline"][["label", "value", "unit", "severity"]].to_string(index=False))
    print(f"\nwrote: {C.OUT_DIR/'column_profile.csv'}\n       {C.OUT_DIR/'readiness_summary.csv'}")


if __name__ == "__main__":
    main()
