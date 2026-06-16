"""Central, auditable configuration for the facilities trust score.

Every weight, threshold and lookup table that shapes a trust score lives here so
the heuristic stays fully transparent and tunable. See the plan for the rationale
behind each value.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "out"

FACILITIES_CSV = DATA_DIR / "facilities.csv"
INDIA_POST_CSV = DATA_DIR / "india_post_pincode_directory.csv"
NFHS_CSV = DATA_DIR / "nfhs_5_district_health_indicators.csv"

# "Today" is fixed so date sanitisation is deterministic / reproducible.
TODAY = _dt.date(2026, 6, 15)

# --------------------------------------------------------------------------- #
# Trust-score combination weights  (must sum to 1.0)
# --------------------------------------------------------------------------- #
WEIGHTS = {"E": 0.45, "A": 0.15, "I": 0.15, "S": 0.15, "R": 0.10}

# Evidence tier -> E value
TIER_TO_E = {0: 0.10, 1: 0.40, 2: 0.70, 3: 0.95}

# Source-type authority weights (curated > constant > scraped > map-tile)
AUTH = {
    "mongo_facility": 1.0,
    "mongo_ngo": 1.0,
    "constant": 0.8,
    "dynamic": 0.5,
    "overture": 0.3,
}

# Domains that signal off-topic contamination (real-estate / insurance / travel / marketplace)
OFFTOPIC_DOMAINS = {
    "proptiger.com", "magicbricks.com", "99acres.com", "housing.com",
    "zurichkotak.com", "policyx.com", "policybazaar.com", "coverfox.com",
    "makemytrip.com", "goibibo.com", "tripadvisor.com", "booking.com",
    "indiamart.com", "tradeindia.com", "amazon.in", "flipkart.com",
}

# --------------------------------------------------------------------------- #
# Coherence (C) factor thresholds
# --------------------------------------------------------------------------- #
SPREAD_KM_BANDS = [(50, 1.0), (200, 0.8), (500, 0.5), (float("inf"), 0.2)]
DISP_DOMAIN_FLOOR = 0.6          # disp_f never drops below this
DISP_DOMAIN_LOW = 8              # <= this many distinct domains -> no penalty
DISP_DOMAIN_HIGH = 25            # >= this many -> floor penalty
ATTR_FLOOR = 0.3                 # attribution factor floor (after LLM table)
COORD_MAX_NEAREST_KM = 25.0      # reverse-geocode: ignore coords with no nearby pincode

# Recency decay (years); R = exp(-age / RECENCY_TAU)
RECENCY_TAU = 5.0
RECENCY_NULL = 0.30              # neutral-low when no valid date

# Independent-corroboration saturation: I = min(1, mentions / I_SATURATION)
I_SATURATION = 3.0

# --------------------------------------------------------------------------- #
# Badge thresholds (on final Trust)  +  confidence bands
# --------------------------------------------------------------------------- #
BADGE_VERIFIED = 0.75
BADGE_LIKELY = 0.50
BADGE_CLAIMED = 0.25
# below BADGE_CLAIMED -> "Unsupported"; "Disputed" is set separately when
# same_facility is False or geography is contradictory.

# Evidence-aware badge ceilings: a claim can never be rated higher than its
# strongest evidence tier supports, regardless of the other (A/I/S/R) signals.
# tier 0 (list-only)        -> at most "Claimed"
# tier 1 (asserted in prose) -> at most "Likely"
# tier 2/3 (named proc/equip)-> may reach "Verified"
BADGE_RANK = ["unsupported", "claimed", "likely", "verified"]
BADGE_CEILING_BY_TIER = {0: "claimed", 1: "likely", 2: "verified", 3: "verified"}

CONF_HIGH = 0.70
CONF_MED = 0.40

BADGES = {
    "verified": "Verified",
    "likely": "Likely",
    "claimed": "Claimed",
    "unsupported": "Unsupported",
    "disputed": "Disputed",
}

# --------------------------------------------------------------------------- #
# List-valued columns (stored as stringified python/JSON lists in the CSV)
# --------------------------------------------------------------------------- #
LIST_COLUMNS = [
    "source_types", "source_ids", "phone_numbers", "websites", "countries",
    "affiliationTypeIds", "specialties", "procedure", "equipment", "capability",
    "source_urls",
]

# --------------------------------------------------------------------------- #
# State-name normalisation: variants -> canonical (India-Post UPPERCASE form).
# The canonical set itself is loaded at runtime from India Post; this only
# resolves known spelling / legacy variants.
# --------------------------------------------------------------------------- #
STATE_ALIASES = {
    "ORISSA": "ODISHA",
    "PONDICHERRY": "PUDUCHERRY",
    "NCT OF DELHI": "DELHI",
    "DELHI NCT": "DELHI",
    "NEW DELHI": "DELHI",
    "UTTARANCHAL": "UTTARAKHAND",
    "JAMMU AND KASHMIR": "JAMMU & KASHMIR",
    "JAMMU AND KASHMIR (UT)": "JAMMU & KASHMIR",
    "ANDAMAN AND NICOBAR ISLANDS": "ANDAMAN & NICOBAR ISLANDS",
    "DADRA AND NAGAR HAVELI": "DADRA & NAGAR HAVELI AND DAMAN & DIU",
    "DAMAN AND DIU": "DADRA & NAGAR HAVELI AND DAMAN & DIU",
    "TAMILNADU": "TAMIL NADU",
    "TAMIL NADU.": "TAMIL NADU",
    "KARNATAKA.": "KARNATAKA",
}

# --------------------------------------------------------------------------- #
# Specialty -> evidence keywords (lexical E fallback, used until the LLM table
# arrives). camelCase tokens are added automatically in geo/lexicon code.
# --------------------------------------------------------------------------- #
SPECIALTY_SYNONYMS = {
    "nephrology": ["dialysis", "hemodialysis", "haemodialysis", "kidney", "renal", "nephro"],
    "cardiology": ["cardiac", "cardiology", "cath lab", "angioplasty", "angiography", "echocardiog", "ecg", "heart"],
    "pediatriccardiology": ["pediatric cardiac", "paediatric cardiac", "child heart"],
    "oncology": ["cancer", "oncology", "chemotherapy", "tumor", "tumour", "radiotherapy"],
    "medicaloncology": ["cancer", "chemotherapy", "oncology"],
    "surgicaloncology": ["cancer surgery", "oncosurgery", "tumor resection"],
    "radiology": ["x-ray", "x ray", "ct scan", "mri", "ultrasound", "sonography", "imaging", "radiology", "mammography", "doppler"],
    "ophthalmology": ["eye", "ophthalmolog", "cataract", "retina", "lasik", "vision"],
    "glaucomaophthalmology": ["glaucoma", "intraocular pressure"],
    "orthopedicsurgery": ["orthopedic", "orthopaedic", "joint replacement", "fracture", "arthroscopy", "spine surgery"],
    "neurosurgery": ["neurosurgery", "brain surgery", "neurosurgical", "craniotomy"],
    "neurology": ["neurology", "stroke", "epilepsy", "seizure", "eeg"],
    "gastroenterology": ["gastro", "endoscopy", "colonoscopy", "liver", "digestive"],
    "urology": ["urology", "urolog", "prostate", "lithotripsy", "kidney stone"],
    "gynecology": ["gynec", "obstetric", "maternity", "pregnancy", "delivery", "labour", "labor"],
    "reproductiveendocrinologyandinfertility": ["ivf", "icsi", "iui", "infertility", "fertility", "surrogacy", "embryo"],
    "dermatology": ["skin", "dermatolog", "cosmetic"],
    "dentistry": ["dental", "dentist", "tooth", "teeth", "orthodontic"],
    "pulmonology": ["pulmonary", "respiratory", "lung", "asthma", "bronch"],
    "otolaryngology": ["ent", "ear nose throat", "otolaryngolog", "sinus"],
    "emergencymedicine": ["emergency", "casualty", "trauma", "icu", "ambulance", "24 hour"],
    "generalsurgery": ["surgery", "operating theatre", "operation theatre", "laparoscop"],
    "physiotherapy": ["physiotherapy", "physical therapy", "rehabilitation"],
    "pathology": ["pathology", "laboratory", "blood test", "biopsy", "histopath"],
    "psychiatry": ["psychiatry", "mental health", "depression"],
    "dietician": ["diet", "nutrition"],
    "ayurveda": ["ayurved", "panchkarma", "panchakarma"],
}
