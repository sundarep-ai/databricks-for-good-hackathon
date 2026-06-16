"""Data-access layer for the Data Readiness Desk.

Two interchangeable backends with identical method signatures:

* ``SqlBackend``  — queries the Delta tables via the Databricks SQL warehouse
                    (used when deployed as a Databricks App).
* ``MockBackend`` — reads the local ``out/*.csv`` exports with pandas and
                    persists decisions to ``out/reviewer_decisions.csv``
                    (used for local dev / demo with no Databricks connection).

Selection (in ``get_backend``):
    DATABRICKS_WAREHOUSE_ID or DATABRICKS_HTTP_PATH set, and USE_MOCK != "true"
                                                     -> SqlBackend
    otherwise                                        -> MockBackend
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

CATALOG = os.environ.get("DB_CATALOG", "data_readiness")
SCHEMA = os.environ.get("DB_SCHEMA", "desk")
# Prod (Databricks App): bind a SQL-warehouse resource — `valueFrom: sql-warehouse`
# injects its id into DATABRICKS_WAREHOUSE_ID. Local dev: set DATABRICKS_HTTP_PATH
# (…/warehouses/<id>) and the id is parsed off the end.
WAREHOUSE_ID = os.environ.get("DATABRICKS_WAREHOUSE_ID", "")
HTTP_PATH = os.environ.get("DATABRICKS_HTTP_PATH", "")
# In the consolidated `final/` layout the generated tables live in
# ../pipeline/out (relative to this file). Override with READINESS_DATA_DIR.
DATA_DIR = Path(os.environ.get("READINESS_DATA_DIR",
                               Path(__file__).resolve().parent.parent / "pipeline" / "out"))

DECISION_VALUES = ["accept", "reject", "needs_split", "fix_field", "defer"]
BADGE_ORDER = ["Verified", "Likely", "Claimed", "Unsupported", "Disputed"]
TIER_LABELS = {0: "0 · list only", 1: "1 · asserted", 2: "2 · named procedure",
               3: "3 · equipment + procedure"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _issue_id(uid, issue_type):
    """Stable per-(facility, issue) id; None for a whole-record decision.

    Mirrors the issue_id minted in the pipeline (pipeline/src/issues.py) so a
    decision can be tracked against one issue rather than the whole record.
    """
    if uid is None or issue_type is None:
        return None
    s = str(issue_type).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return None
    return f"{uid}::{s}"


def _parse_citations(v):
    if isinstance(v, list):
        return v
    if v is None:
        return []
    try:
        out = json.loads(v)
        return out if isinstance(out, list) else [str(out)]
    except Exception:
        return [str(v)] if str(v).strip() else []


# ─────────────────────────────────────────────────────────────────────────────
# SQL warehouse backend (Databricks App)
# ─────────────────────────────────────────────────────────────────────────────
class SqlBackend:
    def __init__(self):
        self._sdk = None

    # -- low level -----------------------------------------------------------
    def _client(self):
        if self._sdk is None:
            from databricks.sdk import WorkspaceClient
            self._sdk = WorkspaceClient()
        return self._sdk

    def _warehouse_id(self) -> str:
        return WAREHOUSE_ID or HTTP_PATH.rstrip("/").split("/")[-1]

    @staticmethod
    def _lit(p) -> str:
        if p is None:
            return "NULL"
        if isinstance(p, bool):
            return "TRUE" if p else "FALSE"
        if isinstance(p, (int, float)):
            return str(p)
        return "'" + str(p).replace("'", "''") + "'"

    def _inline(self, sql: str, params) -> str:
        if not params:
            return sql
        parts = sql.split("?")
        if len(parts) != len(params) + 1:
            raise ValueError("param count mismatch")
        out = parts[0]
        for p, seg in zip(params, parts[1:]):
            out += self._lit(p) + seg
        return out

    def query(self, sql: str, params=None):
        from databricks.sdk.service.sql import StatementState, Disposition, Format
        w = self._client()
        resp = w.statement_execution.execute_statement(
            warehouse_id=self._warehouse_id(),
            statement=self._inline(sql, params),
            wait_timeout="50s",
            disposition=Disposition.INLINE,
            format=Format.JSON_ARRAY,
        )
        if resp.status.state != StatementState.SUCCEEDED:
            raise RuntimeError(f"Query failed: {resp.status}")
        if not resp.result or not resp.result.data_array:
            return []
        cols = resp.manifest.schema.columns
        names = [c.name for c in cols]
        floats = {"FLOAT", "DOUBLE", "DECIMAL", "REAL"}
        ints = {"INT", "INTEGER", "BIGINT", "LONG", "SMALLINT", "SHORT", "TINYINT", "BYTE"}
        bools = {"BOOLEAN", "BOOL"}

        def coerce(val, col):
            if val is None:
                return None
            t = (col.type_name.value if hasattr(col.type_name, "value") else str(col.type_name)).upper()
            try:
                if t in floats:
                    return float(val)
                if t in ints:
                    return int(val)
                if t in bools:
                    return str(val).lower() in ("true", "1")
            except (ValueError, TypeError):
                return val
            return val

        return [{names[i]: coerce(r[i], cols[i]) for i in range(len(names))}
                for r in resp.result.data_array]

    def _t(self, name: str) -> str:
        return f"{CATALOG}.{SCHEMA}.{name}"

    # -- API methods ---------------------------------------------------------
    def summary(self):
        return self.query(f"SELECT metric,label,value,unit,severity,`group`,description "
                          f"FROM {self._t('readiness_summary')}")

    def columns(self):
        return self.query(f"SELECT * FROM {self._t('column_profile')} ORDER BY fill_rate ASC")

    def distributions(self):
        badges = self.query(f"SELECT badge, COUNT(*) AS n FROM {self._t('claims')} GROUP BY badge")
        issues = self.query(f"SELECT issue_type, COUNT(*) AS n, ROUND(AVG(n_claims_affected),1) AS avg_reach "
                            f"FROM {self._t('facility_issues')} GROUP BY issue_type ORDER BY n DESC")
        tiers = self.query(f"SELECT tier, COUNT(*) AS n FROM {self._t('claims')} GROUP BY tier ORDER BY tier")
        bmap = {b["badge"]: b["n"] for b in badges}
        badges = [{"badge": b, "n": bmap.get(b, 0)} for b in BADGE_ORDER]
        for t in tiers:
            t["label"] = TIER_LABELS.get(t.get("tier"), str(t.get("tier")))
        return {"badges": badges, "issues": issues, "tiers": tiers}

    def map_data(self):
        states = self.query(f"""
            SELECT state, COUNT(*) AS n_flagged, ROUND(AVG(coherence),3) AS mean_coherence,
                   SUM(n_disputed) AS n_disputed, ROUND(AVG(lat),4) AS lat, ROUND(AVG(lon),4) AS lng
            FROM {self._t('review_queue')}
            WHERE lat IS NOT NULL AND lon IS NOT NULL AND state <> 'Unknown'
            GROUP BY state ORDER BY n_flagged DESC""")
        points = self.query(f"""
            SELECT unique_id, name, state, lat, lon AS lng, primary_issue, severity_max,
                   leverage, coherence, n_claims, n_disputed
            FROM {self._t('review_queue')}
            WHERE lat IS NOT NULL AND lon IS NOT NULL
            ORDER BY leverage DESC LIMIT 600""")
        return {"states": states, "points": points}

    # CASE expression deriving per-record decision status from the per-issue
    # decisions log: a record is 'complete' once every active issue is decided
    # (or a whole-record decision exists), 'partial' if only some are.
    _STATUS_CASE = """CASE
        WHEN COALESCE(s.has_record_level,0)=1 OR (q.n_issues>0 AND COALESCE(s.n_decided,0)>=q.n_issues) THEN 'complete'
        WHEN COALESCE(s.n_decided,0)>0 THEN 'partial'
        ELSE 'pending' END"""
    _STATUS_FILTER = {
        "pending":  "COALESCE(s.has_record_level,0)=0 AND COALESCE(s.n_decided,0)=0",
        "partial":  "COALESCE(s.has_record_level,0)=0 AND COALESCE(s.n_decided,0)>0 AND COALESCE(s.n_decided,0)<q.n_issues",
        "complete": "COALESCE(s.has_record_level,0)=1 OR (q.n_issues>0 AND COALESCE(s.n_decided,0)>=q.n_issues)",
        "decided":  "COALESCE(s.has_record_level,0)=1 OR COALESCE(s.n_decided,0)>0",
    }

    def queue(self, issue_type=None, state=None, severity=None, status="all",
              search=None, limit=100, offset=0):
        where, params = ["1=1"], []
        if issue_type:
            where.append("issue_types LIKE ?"); params.append(f"%{issue_type}%")
        if state:
            where.append("q.state = ?"); params.append(state)
        if severity:
            where.append("severity_max = ?"); params.append(severity)
        if search:
            where.append("LOWER(name) LIKE ?"); params.append(f"%{search.lower()}%")
        if status in self._STATUS_FILTER:
            where.append(self._STATUS_FILTER[status])
        w = " AND ".join(where)
        dec = self._t('reviewer_decisions')
        base = f"""
            FROM {self._t('review_queue')} q
            LEFT JOIN (
                SELECT unique_id, decision, reviewer, decided_at,
                       ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY decided_at DESC) rn
                FROM {dec}
            ) d ON q.unique_id = d.unique_id AND d.rn = 1
            LEFT JOIN (
                SELECT unique_id,
                       MAX(CASE WHEN issue_type IS NULL OR issue_type = '' THEN 1 ELSE 0 END) AS has_record_level,
                       COUNT(DISTINCT CASE WHEN issue_type IS NOT NULL AND issue_type <> '' THEN issue_type END) AS n_decided
                FROM (
                    SELECT unique_id, issue_type, decision,
                           ROW_NUMBER() OVER (PARTITION BY unique_id, COALESCE(issue_type, '__rec__')
                                              ORDER BY decided_at DESC) rn
                    FROM {dec}
                ) WHERE rn = 1 AND decision IS NOT NULL
                GROUP BY unique_id
            ) s ON q.unique_id = s.unique_id
            WHERE {w}"""
        total = self.query(f"SELECT COUNT(*) AS n {base}", list(params))[0]["n"]
        rows = self.query(f"""
            SELECT q.unique_id, q.name, q.state, q.lat, q.lon AS lng, q.coherence, q.n_claims,
                   q.n_disputed, q.mean_trust, q.n_issues, q.issue_types, q.primary_issue,
                   q.severity_max, q.leverage, d.decision, d.reviewer, d.decided_at,
                   COALESCE(s.n_decided, 0) AS n_decided, {self._STATUS_CASE} AS decision_status
            {base} ORDER BY q.leverage DESC LIMIT {int(limit)} OFFSET {int(offset)}""",
            list(params))
        return {"total": total, "rows": rows}

    def facility(self, uid):
        fac = self.query(f"SELECT * FROM {self._t('facilities')} WHERE unique_id = ? LIMIT 1", [uid])
        q = self.query(f"SELECT * FROM {self._t('review_queue')} WHERE unique_id = ? LIMIT 1", [uid])
        issues = self.query(f"SELECT * FROM {self._t('facility_issues')} WHERE unique_id = ?", [uid])
        claims = self.query(f"""
            SELECT specialty, trust, coherence, tier, same_facility, badge, confidence,
                   confidence_score, n_mentions, citations, E, A, I, S, R
            FROM {self._t('claims')} WHERE unique_id = ? ORDER BY trust DESC""", [uid])
        for c in claims:
            c["citations"] = _parse_citations(c.get("citations"))
        decisions = self.query(f"""
            SELECT decision_id, issue_id, issue_type, decision, note, reviewer, decided_at
            FROM {self._t('reviewer_decisions')} WHERE unique_id = ? ORDER BY decided_at DESC""", [uid])
        return {"facility": fac[0] if fac else None, "queue": q[0] if q else None,
                "issues": issues, "claims": claims, "decisions": decisions}

    def add_decision(self, body):
        did = str(uuid.uuid4())
        iid = _issue_id(body.get("unique_id"), body.get("issue_type"))
        self.query(f"""
            INSERT INTO {self._t('reviewer_decisions')}
            (decision_id, unique_id, facility_name, issue_id, issue_type, decision, note, reviewer, decided_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [did, body["unique_id"], body.get("facility_name"), iid, body.get("issue_type"),
             body["decision"], body.get("note", ""), body.get("reviewer", "anonymous"), _now()])
        return {"status": "ok", "decision_id": did, "decided_at": _now()}

    def list_decisions(self, limit=200):
        return self.query(f"""
            SELECT decision_id, unique_id, facility_name, issue_id, issue_type, decision, note, reviewer, decided_at
            FROM {self._t('reviewer_decisions')} ORDER BY decided_at DESC LIMIT {int(limit)}""")

    def meta(self):
        its = [r["issue_type"] for r in self.query(
            f"SELECT DISTINCT issue_type FROM {self._t('facility_issues')} ORDER BY issue_type")]
        sts = [r["state"] for r in self.query(
            f"SELECT DISTINCT state FROM {self._t('review_queue')} WHERE state <> 'Unknown' ORDER BY state")]
        return {"issue_types": its, "states": sts, "severities": ["high", "med", "low"],
                "decisions": DECISION_VALUES}


# ─────────────────────────────────────────────────────────────────────────────
# Local CSV backend (no Databricks needed)
# ─────────────────────────────────────────────────────────────────────────────
class MockBackend:
    def __init__(self):
        import pandas as pd
        self.pd = pd
        self.dir = Path(DATA_DIR)
        self._cache = {}
        self.decisions_path = self.dir / "reviewer_decisions.csv"

    # Delta table name -> local CSV filename (facilities table comes from the
    # cleaned export; everything else matches 1:1).
    _FILES = {"facilities": "facilities_clean"}

    def _df(self, name):
        if name not in self._cache:
            fname = self._FILES.get(name, name)
            self._cache[name] = self.pd.read_csv(self.dir / f"{fname}.csv", low_memory=False)
        return self._cache[name].copy()

    _DEC_COLS = ["decision_id", "unique_id", "facility_name", "issue_id", "issue_type",
                 "decision", "note", "reviewer", "decided_at"]

    def _decisions(self):
        import pandas as pd
        if self.decisions_path.exists():
            df = pd.read_csv(self.decisions_path)
            if "unique_id" in df.columns:
                df["unique_id"] = df["unique_id"].astype(str)  # match UUID keys on join
            if "issue_id" not in df.columns:  # legacy file: derive from issue_type
                df["issue_id"] = [_issue_id(u, t) for u, t in
                                  zip(df.get("unique_id"), df.get("issue_type"))]
            return df
        return pd.DataFrame(columns=self._DEC_COLS)

    def _status_map(self, dec, q):
        """unique_id -> {status, n_decided} derived from the per-issue log."""
        n_issues = (q.set_index(q["unique_id"].astype(str))["n_issues"]
                    if "n_issues" in q.columns else None)
        out = {}
        for uid, g in dec.groupby(dec["unique_id"].astype(str)):
            it = g["issue_type"]
            has_record_level = bool((it.isna() | it.astype(str).str.strip().str.lower()
                                     .isin(["", "nan", "none", "null"])).any())
            decided = {str(t) for t in it.dropna().unique()
                       if str(t).strip() and str(t).lower() not in ("nan", "none", "null")}
            total = int(n_issues.get(uid, 0) or 0) if n_issues is not None else 0
            if has_record_level or (total > 0 and len(decided) >= total):
                status = "complete"
            elif decided or has_record_level:
                status = "partial"
            else:
                status = "pending"
            out[uid] = {"status": status, "n_decided": len(decided)}
        return out

    @staticmethod
    def _clean(records):
        import math
        out = []
        for r in records:
            d = {}
            for k, v in r.items():
                if isinstance(v, float) and math.isnan(v):
                    d[k] = None
                else:
                    d[k] = v
            out.append(d)
        return out

    def summary(self):
        df = self._df("readiness_summary")
        return self._clean(df.to_dict("records"))

    def columns(self):
        df = self._df("column_profile").sort_values("fill_rate")
        return self._clean(df.to_dict("records"))

    def distributions(self):
        claims = self._df("claims")
        issues = self._df("facility_issues")
        bmap = claims["badge"].value_counts().to_dict()
        badges = [{"badge": b, "n": int(bmap.get(b, 0))} for b in BADGE_ORDER]
        ig = (issues.groupby("issue_type")
              .agg(n=("issue_type", "size"), avg_reach=("n_claims_affected", "mean"))
              .reset_index().sort_values("n", ascending=False))
        ig["avg_reach"] = ig["avg_reach"].round(1)
        tiers_vc = claims["tier"].value_counts().sort_index()
        tiers = [{"tier": int(t), "n": int(n), "label": TIER_LABELS.get(int(t), str(t))}
                 for t, n in tiers_vc.items()]
        return {"badges": badges, "issues": self._clean(ig.to_dict("records")), "tiers": tiers}

    def map_data(self):
        q = self._df("review_queue")
        q = q[q["lat"].notna() & q["lon"].notna()]
        st = q[q["state"] != "Unknown"]
        sg = (st.groupby("state").agg(
            n_flagged=("unique_id", "size"), mean_coherence=("coherence", "mean"),
            n_disputed=("n_disputed", "sum"), lat=("lat", "mean"), lng=("lon", "mean"))
            .reset_index().sort_values("n_flagged", ascending=False))
        sg["mean_coherence"] = sg["mean_coherence"].round(3)
        sg["lat"] = sg["lat"].round(4); sg["lng"] = sg["lng"].round(4)
        pts = q.sort_values("leverage", ascending=False).head(600).rename(columns={"lon": "lng"})
        pcols = ["unique_id", "name", "state", "lat", "lng", "primary_issue", "severity_max",
                 "leverage", "coherence", "n_claims", "n_disputed"]
        return {"states": self._clean(sg.to_dict("records")),
                "points": self._clean(pts[pcols].to_dict("records"))}

    def queue(self, issue_type=None, state=None, severity=None, status="all",
              search=None, limit=100, offset=0):
        q = self._df("review_queue").rename(columns={"lon": "lng"})
        dec = self._decisions()
        if len(dec):
            dec = dec.sort_values("decided_at")
            latest = dec.groupby("unique_id").tail(1).set_index("unique_id")[
                ["decision", "reviewer", "decided_at"]]
            q = q.join(latest, on="unique_id")
            smap = self._status_map(dec, q)
            uid_s = q["unique_id"].astype(str)
            q["decision_status"] = uid_s.map(lambda u: smap.get(u, {}).get("status", "pending"))
            q["n_decided"] = uid_s.map(lambda u: smap.get(u, {}).get("n_decided", 0))
        else:
            q["decision"] = None; q["reviewer"] = None; q["decided_at"] = None
            q["decision_status"] = "pending"; q["n_decided"] = 0
        if issue_type:
            q = q[q["issue_types"].astype(str).str.contains(issue_type, na=False)]
        if state:
            q = q[q["state"] == state]
        if severity:
            q = q[q["severity_max"] == severity]
        if search:
            q = q[q["name"].astype(str).str.lower().str.contains(search.lower(), na=False)]
        if status in ("pending", "partial", "complete"):
            q = q[q["decision_status"] == status]
        elif status == "decided":
            q = q[q["decision_status"] != "pending"]
        q = q.sort_values("leverage", ascending=False)
        total = len(q)
        rows = q.iloc[int(offset):int(offset) + int(limit)]
        return {"total": int(total), "rows": self._clean(rows.to_dict("records"))}

    def facility(self, uid):
        fac = self._df("facilities")
        fac = fac[fac["unique_id"] == uid]
        q = self._df("review_queue").rename(columns={"lon": "lng"})
        q = q[q["unique_id"] == uid]
        issues = self._df("facility_issues")
        issues = issues[issues["unique_id"] == uid]
        claims = self._df("claims")
        claims = claims[claims["unique_id"] == uid].sort_values("trust", ascending=False)
        ccols = ["specialty", "trust", "coherence", "tier", "same_facility", "badge", "confidence",
                 "confidence_score", "n_mentions", "citations", "E", "A", "I", "S", "R"]
        ccols = [c for c in ccols if c in claims.columns]
        crecs = self._clean(claims[ccols].to_dict("records"))
        for c in crecs:
            c["citations"] = _parse_citations(c.get("citations"))
        dec = self._decisions()
        dec = dec[dec["unique_id"] == uid].sort_values("decided_at", ascending=False) if len(dec) else dec
        return {
            "facility": (self._clean(fac.to_dict("records"))[0] if len(fac) else None),
            "queue": (self._clean(q.to_dict("records"))[0] if len(q) else None),
            "issues": self._clean(issues.to_dict("records")),
            "claims": crecs,
            "decisions": self._clean(dec.to_dict("records")) if len(dec) else [],
        }

    def add_decision(self, body):
        import pandas as pd
        did = str(uuid.uuid4()); ts = _now()
        row = {"decision_id": did, "unique_id": body["unique_id"],
               "facility_name": body.get("facility_name"),
               "issue_id": _issue_id(body.get("unique_id"), body.get("issue_type")),
               "issue_type": body.get("issue_type"),
               "decision": body["decision"], "note": body.get("note", ""),
               "reviewer": body.get("reviewer", "anonymous"), "decided_at": ts}
        dec = self._decisions()
        dec = pd.concat([dec, pd.DataFrame([row])], ignore_index=True)
        dec.to_csv(self.decisions_path, index=False)
        return {"status": "ok", "decision_id": did, "decided_at": ts}

    def list_decisions(self, limit=200):
        dec = self._decisions()
        if not len(dec):
            return []
        dec = dec.sort_values("decided_at", ascending=False).head(int(limit))
        return self._clean(dec.to_dict("records"))

    def meta(self):
        its = sorted(self._df("facility_issues")["issue_type"].dropna().unique().tolist())
        sts = sorted([s for s in self._df("review_queue")["state"].dropna().unique().tolist()
                      if s != "Unknown"])
        return {"issue_types": its, "states": sts, "severities": ["high", "med", "low"],
                "decisions": DECISION_VALUES}


def get_backend():
    """Pick the serving layer.

    Lakebase (Postgres) is preferred when configured — it serves the synced
    analytical tables and the native reviewer_decisions transactionally. Falls
    back to the SQL warehouse (Delta) and finally the local-CSV mock.
    """
    use_mock = os.environ.get("USE_MOCK", "").lower() == "true"
    if not use_mock:
        try:
            from lakebase_backend import lakebase_configured
            if lakebase_configured():
                from lakebase_backend import LakebaseBackend
                return LakebaseBackend(), "lakebase"
        except Exception as e:  # don't let a Lakebase import/config issue kill the app
            print(f"[backend] Lakebase unavailable, falling back: {e}")
        if WAREHOUSE_ID or HTTP_PATH:
            return SqlBackend(), "sql"
    return MockBackend(), "mock"
