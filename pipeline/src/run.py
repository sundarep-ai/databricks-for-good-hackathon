"""Orchestrate the offline heuristic pipeline end-to-end.

    python -m src.run                          # lexical E (no LLM)
    python -m src.run --llm-evidence out/claim_evidence_flat.csv   # LLM-enhanced E

Writes ``out/claims.*`` (per-claim) and ``out/rows.*`` (row-level coherence) and
prints a summary plus the Aravind sanity check and top Verified examples.
"""
from __future__ import annotations

import argparse
import sys

import pandas as pd

from . import config as C
from .clean import load_clean, save_clean
from .features import compute_features
from .heuristic import score_claims
from .utils import save_table

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def build_rows_table(feats: pd.DataFrame, claims: pd.DataFrame) -> pd.DataFrame:
    agg = claims.groupby("unique_id").agg(
        n_claims=("specialty", "size"),
        mean_trust=("trust", "mean"),
        n_verified=("badge", lambda s: (s == C.BADGES["verified"]).sum()),
        n_disputed=("badge", lambda s: (s == C.BADGES["disputed"]).sum()),
        coherence=("coherence", "first"),
    ).reset_index()
    rows = feats.merge(agg, on="unique_id", how="left", suffixes=("", "_claim"))
    rows["coherence"] = rows["coherence"].fillna(rows["C_offline"])
    rows["merge_flag"] = rows["coherence"] < 0.5
    # decompose coherence so the reason for a low score is transparent
    rows["attr_f"] = (rows["coherence"] / rows["C_offline"].replace(0, pd.NA)).clip(0, 1).round(3)
    rows["coherence_reason"] = rows.apply(_coherence_reason, axis=1)
    cols = ["unique_id", "name", "C_offline", "coherence", "merge_flag", "coherence_reason",
            "state_f", "spread_f", "disp_f", "attr_f", "spread_km",
            "s_coord", "s_pin", "s_addr", "n_domains",
            "A", "S", "R", "n_claims", "mean_trust", "n_verified", "n_disputed",
            "struct_shift"]
    return rows[[c for c in cols if c in rows.columns]]


def _coherence_reason(r) -> str:
    reasons = []
    if r.get("state_f", 1) <= 0.6:
        reasons.append("geo_state_conflict")
    if r.get("spread_f", 1) <= 0.5:
        reasons.append("coord_pincode_far")
    if pd.notna(r.get("attr_f")) and r.get("attr_f") <= 0.6:
        reasons.append("evidence_other_facility")
    if r.get("disp_f", 1) <= 0.7:
        reasons.append("many_domains")
    return "+".join(reasons) if reasons else "coherent"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-evidence", default=None,
                    help="path to exported claim_evidence_flat (CSV/parquet)")
    args = ap.parse_args()

    print("[1/4] loading + cleaning ...")
    df = load_clean()
    print(f"      {len(df)} rows | {int(df['struct_shift'].sum())} structurally shifted")

    print("[2/4] computing row features (geo / authority / consistency / recency) ...")
    feats = compute_features(df)

    llm = None
    if args.llm_evidence:
        from .llm_evidence import load_llm_evidence
        llm = load_llm_evidence(args.llm_evidence)
        print(f"[3/4] scoring claims with LLM evidence ({len(llm)} judged claims) ...")
    else:
        print("[3/4] scoring claims with lexical E fallback (no LLM) ...")
    claims = score_claims(df, feats, llm_evidence=llm)
    rows = build_rows_table(feats, claims)

    print("[4/4] writing outputs ...")
    cp = save_table(claims, C.OUT_DIR / "claims")
    rp = save_table(rows, C.OUT_DIR / "rows")
    fp = save_clean(df, C.OUT_DIR / "facilities_clean")

    print("\n================ SUMMARY ================")
    print(f"claims: {len(claims):,}  over  {claims['unique_id'].nunique():,} facilities")
    print("\nbadge distribution:")
    print(claims["badge"].value_counts().to_string())
    print("\nconfidence bands:")
    print(claims["confidence"].value_counts().to_string())
    print(f"\nmerge-flagged facilities (coherence < 0.5): {int(rows['merge_flag'].sum()):,}"
          f"  ({rows['merge_flag'].mean()*100:.1f}%)")
    print(f"wrote: {cp}\n       {rp}\n       {fp}")

    print("\n--- sanity: Aravind Eye Hospital (known merge) ---")
    av = claims[claims.name == "Aravind Eye Hospital"]
    if len(av):
        print(av[["specialty", "tier", "coherence", "trust", "badge"]].head(6).to_string(index=False))

    print("\n--- sanity: top Verified claims (coherent, evidenced) ---")
    ver = claims[claims.badge == C.BADGES["verified"]].sort_values("trust", ascending=False)
    print(ver[["name", "specialty", "tier", "coherence", "S", "R", "trust"]].head(6).to_string(index=False))


if __name__ == "__main__":
    main()
