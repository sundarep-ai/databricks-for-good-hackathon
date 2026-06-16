"""P3 - the transparent (facility, specialty) trust score.

Trust(f,c) = C(f) * ( wE*E + wA*A + wI*I + wS*S + wR*R )

C, A, S, R are row-level (from features.py); E and I are per-claim. E comes from
the LLM evidence table when available, else a lexical fallback. Every claim also
gets a badge, a confidence band and citation span(s).
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from . import config as C
from .utils import clip01

_CAMEL = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])")
_GENERIC = {"and", "medicine", "general", "internal", "care", "the", "for",
            "clinical", "preventive", "family", "disease", "system", "type"}
_DISPUTED_C = 0.15   # evidence present but row incoherent -> the claim is disputed


def specialty_keywords(spec: str) -> set[str]:
    """Evidence keywords for a controlled-vocab specialty (camelCase + synonyms)."""
    key = str(spec).strip().lower()
    syn = set(C.SPECIALTY_SYNONYMS.get(key, []))
    cam = {w.lower() for w in _CAMEL.findall(str(spec))}
    cam = {w for w in cam if len(w) >= 4 and w not in _GENERIC}
    return {k.lower() for k in (syn | cam) if k}


def _join_lower(lst) -> str:
    return " || ".join(str(x) for x in (lst or [])).lower()


def lexical_evidence(spec, ev) -> tuple[int, list[str]]:
    """Offline fallback for E: tier + verbatim-ish span(s) from the evidence lists.

    ev = dict of {proc, equip, cap, desc} where proc/equip/cap are the original
    (case-preserving) lists and desc is a string. Tier 3 needs the keyword in BOTH
    equipment and procedure; 2 in procedure; 1 in capability/description; else 0.
    """
    kws = specialty_keywords(spec)
    if not kws:
        return 0, []

    def hit(text_lower):
        return any(k in text_lower for k in kws)

    def span(items):
        for it in items or []:
            low = str(it).lower()
            if any(k in low for k in kws):
                return str(it)
        return None

    proc_l, equip_l, cap_l = (_join_lower(ev["proc"]), _join_lower(ev["equip"]),
                              _join_lower(ev["cap"]))
    desc_l = str(ev["desc"] or "").lower()

    in_proc, in_equip = hit(proc_l), hit(equip_l)
    in_cap, in_desc = hit(cap_l), hit(desc_l)

    if in_equip and in_proc:
        tier = 3
        spans = [s for s in (span(ev["equip"]), span(ev["proc"])) if s]
    elif in_proc:
        tier, spans = 2, [s for s in (span(ev["proc"]),) if s]
    elif in_cap or in_desc:
        tier = 1
        spans = [s for s in (span(ev["cap"]), (ev["desc"] if in_desc else None)) if s][:1]
    else:
        tier, spans = 0, []
    return tier, spans


def _badge(trust: float, same_facility: bool, coherence: float, tier: int) -> str:
    if (not same_facility) or (tier >= 1 and coherence < _DISPUTED_C):
        return C.BADGES["disputed"]
    if trust >= C.BADGE_VERIFIED:
        key = "verified"
    elif trust >= C.BADGE_LIKELY:
        key = "likely"
    elif trust >= C.BADGE_CLAIMED:
        key = "claimed"
    else:
        key = "unsupported"
    # Evidence-aware ceiling: a claim can't outrank what its evidence tier
    # supports (e.g. a tier-0 "list only" claim never reads as "Likely").
    ceiling = C.BADGE_CEILING_BY_TIER.get(tier, "claimed")
    if C.BADGE_RANK.index(key) > C.BADGE_RANK.index(ceiling):
        key = ceiling
    return C.BADGES[key]


def _confidence(has_geo, tier, n_mentions, valid_recency, coherence) -> tuple[float, str]:
    ind = [bool(has_geo), tier >= 1, n_mentions >= 2, bool(valid_recency), coherence >= 0.5]
    score = float(np.mean(ind))
    band = "high" if score >= C.CONF_HIGH else "med" if score >= C.CONF_MED else "low"
    return score, band


def score_claims(df: pd.DataFrame, feats: pd.DataFrame, llm_evidence: dict | None = None) -> pd.DataFrame:
    """Produce one row per (facility, specialty) claim.

    llm_evidence: optional {(unique_id, specialty_lower): {tier, spans, same_facility}}.
    When None, the lexical fallback supplies E and same_facility defaults to True.
    """
    f = feats.drop_duplicates("unique_id").set_index("unique_id")
    out = []
    w = C.WEIGHTS

    # Attribution factor: once the LLM table is present, a row whose claims are
    # largely about *other* facilities (same_facility=False) gets its coherence
    # pulled down further. attr_f = clip(frac(same_facility), ATTR_FLOOR, 1.0).
    attr_f = {}
    if llm_evidence:
        from collections import defaultdict
        flags = defaultdict(list)
        for (uid, _spec), v in llm_evidence.items():
            flags[uid].append(bool(v.get("same_facility", True)))
        for uid, fl in flags.items():
            attr_f[uid] = clip01(max(C.ATTR_FLOOR, sum(fl) / len(fl)))

    for _, row in df.iterrows():
        uid = row.get("unique_id")
        if uid not in f.index:
            continue
        fr = f.loc[uid]
        specs = row.get("specialties_dedup") or []
        raw_counts = row.get("specialty_raw_counts") or {}
        ev = {"proc": row.get("procedure_list"), "equip": row.get("equipment_list"),
              "cap": row.get("capability_list"), "desc": row.get("description")}

        A, S, R = float(fr["A"]), float(fr["S"]), float(fr["R"])
        coherence = clip01(float(fr["C_offline"]) * attr_f.get(uid, 1.0))

        for spec in specs:
            le = (llm_evidence or {}).get((uid, str(spec).lower()))
            if le is not None:
                tier = int(le.get("tier", 0))
                spans = le.get("spans") or []
                same_facility = bool(le.get("same_facility", True))
            else:
                tier, spans = lexical_evidence(spec, ev)
                same_facility = True

            E = C.TIER_TO_E[tier if tier in C.TIER_TO_E else 0]
            if not same_facility:
                E = C.TIER_TO_E[0]

            n_mentions = max(len(set(map(str, spans))), int(raw_counts.get(spec, 1)))
            # Independent-corroboration only counts with real evidence: a tier-0
            # claim has no supporting text, so repeated *list* mentions must not
            # inflate I (this alone caps tier-0 trust below the "Likely" band).
            I = 0.0 if (not same_facility or tier == 0) else min(1.0, n_mentions / C.I_SATURATION)

            raw_trust = w["E"] * E + w["A"] * A + w["I"] * I + w["S"] * S + w["R"] * R
            trust = clip01(coherence * raw_trust)

            badge = _badge(trust, same_facility, coherence, tier)
            conf_score, conf_band = _confidence(fr["has_geo"], tier, n_mentions, fr["valid_recency"], coherence)

            out.append({
                "unique_id": uid, "name": row.get("name"), "specialty": spec,
                "trust": round(trust, 4), "raw_trust": round(raw_trust, 4),
                "coherence": round(coherence, 4),
                "E": E, "A": round(A, 4), "I": round(I, 4), "S": round(S, 4), "R": round(R, 4),
                "tier": tier, "same_facility": same_facility,
                "badge": badge, "confidence": conf_band, "confidence_score": round(conf_score, 3),
                "n_mentions": n_mentions, "citations": spans,
            })
    return pd.DataFrame(out)


if __name__ == "__main__":
    from .clean import load_clean
    from .features import compute_features
    df = load_clean()
    feats = compute_features(df)
    claims = score_claims(df, feats)
    print("claims:", len(claims))
    print(claims["badge"].value_counts().to_string())
    print("\nAravind claims (head):")
    av = claims[claims.name == "Aravind Eye Hospital"].head(8)
    print(av[["specialty", "tier", "coherence", "trust", "badge"]].to_string(index=False))
