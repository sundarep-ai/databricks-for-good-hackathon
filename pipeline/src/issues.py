"""Turn the trust-score outputs into a human review queue (Track 4).

Produces two flat tables the Databricks app loads:

    out/facility_issues.csv  -- one row per (facility, issue_type) with severity,
                                evidence snippet, suggested action, leverage
    out/review_queue.csv     -- one row per flagged facility (aggregated, ranked
                                by leverage) — the queue the reviewers work through

Issue types surfaced (mapping to Track-4's asks):
    merged_record / geo_conflict      -> "contradictions"
    disputed_claims                   -> "suspicious claims"
    sparse_evidence / missing_geo     -> "sparse fields"
    future_date / offtopic_source     -> data-quality hazards
Leverage ranks the high-value records (severe issue x many claims affected).

Run:  ./hack/Scripts/python.exe -m src.issues
"""
from __future__ import annotations

import sys
from urllib.parse import urlparse

import numpy as np
import pandas as pd

from . import config as C
from .utils import as_bool, parse_list

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SEV_WEIGHT = {"high": 3, "med": 2, "low": 1}
TIER0_SHARE_FLAG = 0.60          # >= this share of evidence-free claims -> sparse


def _state(r) -> str:
    for k in ("s_pin", "s_addr", "s_coord"):
        v = r.get(k)
        if isinstance(v, str) and v.strip() and v.strip().lower() != "nan":
            return v.strip()
    return "Unknown"


def _first_citation(cell) -> str:
    lst = parse_list(cell)
    return str(lst[0]) if lst else ""


def _domain(url: str) -> str:
    try:
        net = urlparse(url if "//" in url else "//" + url).netloc.lower()
        return net[4:] if net.startswith("www.") else net
    except Exception:
        return ""


def _claim_aggregates(claims: pd.DataFrame) -> pd.DataFrame:
    """Per-facility claim stats used to build issues."""
    disp = claims["badge"] == C.BADGES["disputed"]
    tier0 = claims["tier"] == 0
    g = claims.assign(_disp=disp, _tier0=tier0).groupby("unique_id")
    agg = g.agg(
        n_claims=("specialty", "size"),
        n_disputed=("_disp", "sum"),
        n_tier0=("_tier0", "sum"),
    )
    agg["tier0_share"] = agg["n_tier0"] / agg["n_claims"]

    # a representative disputed citation (evidence pointing elsewhere)
    disp_claims = claims[disp].copy()
    disp_claims["cite"] = disp_claims["citations"].map(_first_citation)
    disp_claims = disp_claims[disp_claims["cite"].str.len() > 0]
    first_disp = disp_claims.groupby("unique_id").agg(
        disputed_specialty=("specialty", "first"),
        disputed_citation=("cite", "first"),
    )
    return agg.join(first_disp, how="left").reset_index()


def build_issues(fac, rows, claims) -> pd.DataFrame:
    agg = _claim_aggregates(claims)
    facmeta = fac.drop_duplicates("unique_id").set_index("unique_id")
    # one record per facility — source rows.csv can carry duplicate unique_ids
    rows = rows.drop_duplicates("unique_id").copy()
    rows = rows.merge(agg, on="unique_id", how="left", suffixes=("", "_c"))
    n_claims_col = "n_claims_c" if "n_claims_c" in rows.columns else "n_claims"
    rows["n_claims"] = rows[n_claims_col].fillna(rows.get("n_claims")).fillna(0)

    # Future-date flags: read from the preserved raw diagnostics — the cleaned
    # recency_date column masks future dates to NaT, so it can never flag them.
    if "recency_date_is_future" in facmeta:
        future_uids = set(facmeta.index[facmeta["recency_date_is_future"].map(as_bool)])
        rd_raw = (pd.to_datetime(facmeta["recency_date_raw"], errors="coerce")
                  if "recency_date_raw" in facmeta else None)
    else:  # legacy table without diagnostics: best-effort parse of the cleaned col
        rd_raw = pd.to_datetime(facmeta.get("recency_date"), errors="coerce") if "recency_date" in facmeta else None
        future_uids = set(rd_raw.index[rd_raw > pd.Timestamp(C.TODAY)]) if rd_raw is not None else set()

    recs = []
    for _, r in rows.iterrows():
        uid = r["unique_id"]
        name = r.get("name")
        state = _state(r)
        meta = facmeta.loc[uid] if uid in facmeta.index else {}
        lat = meta.get("lat") if hasattr(meta, "get") else None
        lon = meta.get("lon") if hasattr(meta, "get") else None
        nclaims = int(r["n_claims"] or 0)
        reason = str(r.get("coherence_reason") or "")
        coh = float(r.get("coherence") or 0)

        def add(issue_type, severity, n_aff, detail, snippet="", action=""):
            recs.append({
                # Stable per-(facility, issue) identity so a reviewer decision can
                # be tracked against one issue, not the whole record.
                "issue_id": f"{uid}::{issue_type}",
                "unique_id": uid, "name": name, "state": state,
                "lat": lat, "lon": lon,
                "issue_type": issue_type, "severity": severity,
                "n_claims_affected": int(n_aff),
                "detail": detail, "evidence_snippet": snippet[:280],
                "suggested_action": action,
            })

        # --- contradictions -------------------------------------------------
        if r.get("merge_flag"):
            add("merged_record", "high", nclaims,
                f"Coherence {coh:.2f} (<0.5): likely several facilities fused into one row.",
                action="Split into separate facilities / re-run entity resolution.")
        if ("geo_state_conflict" in reason) or ("coord_pincode_far" in reason):
            states = " / ".join(dict.fromkeys(
                [str(r.get(k)) for k in ("s_coord", "s_pin", "s_addr") if isinstance(r.get(k), str)]))
            spread = r.get("spread_km")
            spread_txt = f"; coords {spread:.0f} km from pincode" if pd.notna(spread) else ""
            add("geo_conflict", "high", nclaims,
                f"Location fields disagree (states seen: {states}{spread_txt}).",
                action="Verify true location; coordinates/pincode/state contradict each other.")

        # --- suspicious claims ---------------------------------------------
        nd = int(r.get("n_disputed")) if pd.notna(r.get("n_disputed")) else 0
        if nd > 0:
            sev = "high" if nd >= 3 else "med"
            sp = r.get("disputed_specialty")
            add("disputed_claims", sev, nd,
                f"{nd} claim(s) whose evidence describes a different facility"
                + (f" (e.g. {sp})" if isinstance(sp, str) else "") + ".",
                snippet=str(r.get("disputed_citation") or ""),
                action="Review/relabel claims attributed to another facility.")

        # --- sparse fields --------------------------------------------------
        t0 = r.get("tier0_share")
        if pd.notna(t0) and t0 >= TIER0_SHARE_FLAG and nclaims >= 3:
            add("sparse_evidence", "med", int(round(t0 * nclaims)),
                f"{t0*100:.0f}% of claims have no supporting evidence text (tier 0).",
                action="Collect primary evidence or drop unsupported specialties.")
        miss_lat = (lat is None) or (isinstance(lat, float) and np.isnan(lat))
        miss_lon = (lon is None) or (isinstance(lon, float) and np.isnan(lon))
        if miss_lat or miss_lon:
            add("missing_geo", "med", nclaims,
                "No usable coordinates — cannot be placed on the map for planning.",
                action="Geocode from address / pincode.")

        # --- data-quality hazards ------------------------------------------
        if uid in future_uids:
            dtxt = ""
            if rd_raw is not None and uid in rd_raw.index and pd.notna(rd_raw.loc[uid]):
                dtxt = f" ({rd_raw.loc[uid].date()})"
            add("future_date", "med", nclaims,
                f"'Last updated' date is in the future{dtxt}.",
                action="Fix corrupted recency date.")
        urls = parse_list(meta.get("source_urls")) if hasattr(meta, "get") else []
        bad = sorted({_domain(u) for u in urls} & C.OFFTOPIC_DOMAINS)
        if bad:
            add("offtopic_source", "med", nclaims,
                f"Off-topic source domains feed this record: {', '.join(bad)}.",
                action="Remove real-estate/insurance/travel/marketplace contamination.")

    issues = pd.DataFrame(recs)
    # leverage at the issue level (severity x reach), scaled 0-100 later
    issues["sev_weight"] = issues["severity"].map(SEV_WEIGHT)
    return issues


def build_queue(issues: pd.DataFrame, rows: pd.DataFrame, claims: pd.DataFrame) -> pd.DataFrame:
    if issues.empty:
        return pd.DataFrame()
    sev_order = {"high": 3, "med": 2, "low": 1}
    g = issues.groupby("unique_id")
    q = g.agg(
        name=("name", "first"),
        state=("state", "first"),
        lat=("lat", "first"),
        lon=("lon", "first"),
        n_issues=("issue_type", "nunique"),
        issue_types=("issue_type", lambda s: ",".join(sorted(set(s)))),
        sev_sum=("sev_weight", "sum"),
        n_claims_affected=("n_claims_affected", "max"),
    ).reset_index()
    # primary issue = the highest-severity one (ties -> widest reach)
    issues = issues.assign(_so=issues["severity"].map(sev_order))
    prim = (issues.sort_values(["_so", "n_claims_affected"], ascending=False)
                  .groupby("unique_id").agg(primary_issue=("issue_type", "first"),
                                            severity_max=("severity", "first")).reset_index())
    q = q.merge(prim, on="unique_id", how="left")

    # bring in coherence / trust / claim counts from rows
    rmeta = rows.drop_duplicates("unique_id").set_index("unique_id")
    q["coherence"] = q["unique_id"].map(rmeta["coherence"]).round(3)
    q["mean_trust"] = q["unique_id"].map(rmeta["mean_trust"]).round(3)
    q["n_claims"] = q["unique_id"].map(rmeta["n_claims"]).fillna(0).astype(int)
    nd = claims[claims["badge"] == C.BADGES["disputed"]].groupby("unique_id").size()
    q["n_disputed"] = q["unique_id"].map(nd).fillna(0).astype(int)

    # Leverage (0-100): how much planning value a fix unlocks.
    #   raw = (sum of issue-severity weights) * (1 + n_claims affected)
    # severe + wide-reaching records float to the top of the queue.
    raw = q["sev_sum"] * (1 + q["n_claims"])
    lo, hi = raw.min(), raw.max()
    q["leverage"] = ((raw - lo) / (hi - lo) * 100).round(1) if hi > lo else 50.0

    q["status"] = "pending"
    q = q.sort_values("leverage", ascending=False).reset_index(drop=True)
    cols = ["unique_id", "name", "state", "lat", "lon", "coherence", "n_claims",
            "n_disputed", "mean_trust", "n_issues", "issue_types", "primary_issue",
            "severity_max", "leverage", "status"]
    return q[cols]


def main():
    print("[issues] loading pipeline outputs ...")
    fac = pd.read_csv(C.OUT_DIR / "facilities_clean.csv", low_memory=False)
    rows = pd.read_csv(C.OUT_DIR / "rows.csv")
    claims = pd.read_csv(C.OUT_DIR / "claims.csv")

    issues = build_issues(fac, rows, claims)
    queue = build_queue(issues, rows, claims)

    issues.to_csv(C.OUT_DIR / "facility_issues.csv", index=False)
    queue.to_csv(C.OUT_DIR / "review_queue.csv", index=False)

    print(f"\n[issues] {len(issues):,} issues across {issues['unique_id'].nunique():,} facilities")
    print("\n--- issues by type ---")
    print(issues["issue_type"].value_counts().to_string())
    print("\n--- top of review queue (by leverage) ---")
    print(queue[["name", "state", "primary_issue", "n_claims", "n_disputed",
                 "coherence", "leverage"]].head(10).to_string(index=False))
    print(f"\nwrote: {C.OUT_DIR/'facility_issues.csv'}\n       {C.OUT_DIR/'review_queue.csv'}")


if __name__ == "__main__":
    main()
