"""Lakebase (Postgres) serving backend for the Data Readiness Desk.

"Serve the screen from Lakebase":
  * The 6 analytical tables (review_queue, facility_issues, claims, facilities,
    readiness_summary, column_profile) are **synced from Delta** (reverse ETL)
    and read here over Postgres for low latency.
  * ``reviewer_decisions`` is a **native, writable** Postgres table the app
    INSERTs into transactionally (the OLTP half).

Same method signatures as SqlBackend / MockBackend, so app.py is unchanged.

Supports both Lakebase flavours:
  * **Autoscaling** (``w.postgres``, projects/branches/endpoints) — set
    ``LAKEBASE_ENDPOINT`` (full endpoint path). Credentials via
    ``w.postgres.generate_database_credential(endpoint=...)``.
  * **Provisioned** (``w.database``, instances) — set ``LAKEBASE_INSTANCE_NAME``.

Connection: a psycopg ConnectionPool whose connections mint a fresh ~1h Lakebase
OAuth token on open (recycled at 45 min), per the official Apps + Lakebase pattern.
On Databricks Apps the Postgres resource injects PGHOST/PGUSER/PGDATABASE; the
endpoint path for token minting is NOT auto-injected, so set LAKEBASE_ENDPOINT.
"""
from __future__ import annotations

import os
import uuid

from backend import BADGE_ORDER, TIER_LABELS, _issue_id, _now, _parse_citations

ENDPOINT = os.environ.get("LAKEBASE_ENDPOINT") or os.environ.get("ENDPOINT_NAME", "")  # autoscale
INSTANCE = os.environ.get("LAKEBASE_INSTANCE_NAME", "")                                 # provisioned
DBNAME = os.environ.get("LAKEBASE_DATABASE_NAME") or os.environ.get("PGDATABASE", "databricks_postgres")
SCHEMA = os.environ.get("LAKEBASE_SCHEMA", "public")
PGHOST = os.environ.get("PGHOST", "")
PGPORT = os.environ.get("PGPORT", "5432")
PGUSER = os.environ.get("PGUSER", "")
PGPASSWORD = os.environ.get("PGPASSWORD", "")   # static password (dev/legacy); else OAuth token
SSLMODE = os.environ.get("PGSSLMODE", "require")


def lakebase_configured() -> bool:
    return bool(ENDPOINT or INSTANCE or (PGHOST and PGPASSWORD))


def _coerce(v):
    """Make a Postgres value JSON-serialisable."""
    import datetime as _dt
    import decimal
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.isoformat()
    return v


class LakebaseBackend:
    def __init__(self):
        self._w = None
        self._pool = None
        self._host = PGHOST
        self._user = PGUSER

    # -- auth / connection ---------------------------------------------------
    def _client(self):
        if self._w is None:
            from databricks.sdk import WorkspaceClient
            self._w = WorkspaceClient()
        return self._w

    def _token(self) -> str:
        if PGPASSWORD:
            return PGPASSWORD
        w = self._client()
        if ENDPOINT:  # autoscaling
            return w.postgres.generate_database_credential(endpoint=ENDPOINT).token
        # provisioned
        cred = w.database.generate_database_credential(
            request_id=str(uuid.uuid4()), instance_names=[INSTANCE])
        return cred.token

    def _resolve_host_user(self):
        if not self._host:
            w = self._client()
            if ENDPOINT:
                self._host = w.postgres.get_endpoint(name=ENDPOINT).status.hosts.host
            elif INSTANCE:
                self._host = w.database.get_database_instance(name=INSTANCE).read_write_dns
        if not self._user:
            self._user = PGUSER or self._client().current_user.me().user_name
        return self._host, self._user

    def _get_pool(self):
        if self._pool is None:
            import psycopg
            from psycopg_pool import ConnectionPool
            host, user = self._resolve_host_user()
            backend = self

            class OAuthConnection(psycopg.Connection):
                @classmethod
                def connect(cls, conninfo="", **kwargs):
                    kwargs["password"] = backend._token()  # fresh token per physical connection
                    return super().connect(conninfo, **kwargs)

            conninfo = (f"host={host} port={PGPORT} dbname={DBNAME} "
                        f"user={user} sslmode={SSLMODE}")
            self._pool = ConnectionPool(
                conninfo=conninfo, connection_class=OAuthConnection,
                min_size=1, max_size=8, max_lifetime=2700, open=True, timeout=30)
        return self._pool

    def query(self, sql: str, params=None):
        from psycopg.rows import dict_row
        with self._get_pool().connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(sql, params or ())
                if cur.description is None:
                    return []
                rows = cur.fetchall()
        return [{k: _coerce(v) for k, v in r.items()} for r in rows]

    def execute(self, sql: str, params=None):
        with self._get_pool().connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params or ())
            conn.commit()

    def close(self):
        if self._pool is not None:
            self._pool.close()
            self._pool = None

    def _t(self, name: str) -> str:
        return f"{SCHEMA}.{name}"

    # -- API methods (mirror SqlBackend) -------------------------------------
    def summary(self):
        return self.query(f'SELECT metric,label,value,unit,severity,"group",description '
                          f'FROM {self._t("readiness_summary")}')

    def columns(self):
        return self.query(f"SELECT * FROM {self._t('column_profile')} ORDER BY fill_rate ASC")

    def distributions(self):
        badges = self.query(f"SELECT badge, COUNT(*) AS n FROM {self._t('claims')} GROUP BY badge")
        issues = self.query(
            f"SELECT issue_type, COUNT(*) AS n, ROUND(AVG(n_claims_affected)::numeric,1) AS avg_reach "
            f"FROM {self._t('facility_issues')} GROUP BY issue_type ORDER BY n DESC")
        tiers = self.query(f"SELECT tier, COUNT(*) AS n FROM {self._t('claims')} "
                           f"GROUP BY tier ORDER BY tier")
        bmap = {b["badge"]: b["n"] for b in badges}
        badges = [{"badge": b, "n": bmap.get(b, 0)} for b in BADGE_ORDER]
        for t in tiers:
            t["label"] = TIER_LABELS.get(t.get("tier"), str(t.get("tier")))
        return {"badges": badges, "issues": issues, "tiers": tiers}

    def map_data(self):
        states = self.query(f"""
            SELECT state, COUNT(*) AS n_flagged, ROUND(AVG(coherence)::numeric,3) AS mean_coherence,
                   SUM(n_disputed) AS n_disputed, ROUND(AVG(lat)::numeric,4) AS lat, ROUND(AVG(lon)::numeric,4) AS lng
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
            where.append("q.issue_types LIKE %s"); params.append(f"%{issue_type}%")
        if state:
            where.append("q.state = %s"); params.append(state)
        if severity:
            where.append("q.severity_max = %s"); params.append(severity)
        if search:
            where.append("LOWER(q.name) LIKE %s"); params.append(f"%{search.lower()}%")
        if status in self._STATUS_FILTER:
            where.append(self._STATUS_FILTER[status])
        w = " AND ".join(where)
        dec = self._t("reviewer_decisions")
        base = f"""
            FROM {self._t('review_queue')} q
            LEFT JOIN (
                SELECT unique_id, decision, reviewer, decided_at
                FROM (SELECT unique_id, decision, reviewer, decided_at,
                             ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY decided_at DESC) rn
                      FROM {dec}) z WHERE rn = 1
            ) d ON q.unique_id = d.unique_id
            LEFT JOIN (
                SELECT unique_id,
                       MAX(CASE WHEN issue_type IS NULL OR issue_type = '' THEN 1 ELSE 0 END) AS has_record_level,
                       COUNT(DISTINCT CASE WHEN issue_type IS NOT NULL AND issue_type <> '' THEN issue_type END) AS n_decided
                FROM (
                    SELECT unique_id, issue_type, decision,
                           ROW_NUMBER() OVER (PARTITION BY unique_id, COALESCE(issue_type,'__rec__')
                                              ORDER BY decided_at DESC) rn
                    FROM {dec}
                ) y WHERE rn = 1 AND decision IS NOT NULL
                GROUP BY unique_id
            ) s ON q.unique_id = s.unique_id
            WHERE {w}"""
        total = self.query(f"SELECT COUNT(*) AS n {base}", list(params))[0]["n"]
        rows = self.query(f"""
            SELECT q.unique_id, q.name, q.state, q.lat, q.lon AS lng, q.coherence, q.n_claims,
                   q.n_disputed, q.mean_trust, q.n_issues, q.issue_types, q.primary_issue,
                   q.severity_max, q.leverage, d.decision, d.reviewer, d.decided_at,
                   COALESCE(s.n_decided,0) AS n_decided, {self._STATUS_CASE} AS decision_status
            {base} ORDER BY q.leverage DESC LIMIT {int(limit)} OFFSET {int(offset)}""",
            list(params))
        return {"total": total, "rows": rows}

    def facility(self, uid):
        fac = self.query(f"SELECT * FROM {self._t('facilities')} WHERE unique_id = %s LIMIT 1", [uid])
        q = self.query(f"SELECT *, lon AS lng FROM {self._t('review_queue')} WHERE unique_id = %s LIMIT 1", [uid])
        issues = self.query(f"SELECT * FROM {self._t('facility_issues')} WHERE unique_id = %s", [uid])
        claims = self.query(f"""
            SELECT specialty, trust, coherence, tier, same_facility, badge, confidence,
                   confidence_score, n_mentions, citations
            FROM {self._t('claims')} WHERE unique_id = %s ORDER BY trust DESC""", [uid])
        for c in claims:
            c["citations"] = _parse_citations(c.get("citations"))
        decisions = self.query(f"""
            SELECT decision_id, issue_id, issue_type, decision, note, reviewer, decided_at
            FROM {self._t('reviewer_decisions')} WHERE unique_id = %s ORDER BY decided_at DESC""", [uid])
        return {"facility": fac[0] if fac else None, "queue": q[0] if q else None,
                "issues": issues, "claims": claims, "decisions": decisions}

    def add_decision(self, body):
        did = str(uuid.uuid4())
        iid = _issue_id(body.get("unique_id"), body.get("issue_type"))
        ts = _now()
        self.execute(f"""
            INSERT INTO {self._t('reviewer_decisions')}
            (decision_id, unique_id, facility_name, issue_id, issue_type, decision, note, reviewer, decided_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [did, body["unique_id"], body.get("facility_name"), iid, body.get("issue_type"),
             body["decision"], body.get("note", ""), body.get("reviewer", "anonymous"), ts])
        return {"status": "ok", "decision_id": did, "decided_at": ts}

    def list_decisions(self, limit=200):
        return self.query(f"""
            SELECT decision_id, unique_id, facility_name, issue_id, issue_type, decision, note, reviewer, decided_at
            FROM {self._t('reviewer_decisions')} ORDER BY decided_at DESC LIMIT {int(limit)}""")

    def meta(self):
        from backend import DECISION_VALUES
        its = [r["issue_type"] for r in self.query(
            f"SELECT DISTINCT issue_type FROM {self._t('facility_issues')} ORDER BY issue_type")]
        sts = [r["state"] for r in self.query(
            f"SELECT DISTINCT state FROM {self._t('review_queue')} WHERE state <> 'Unknown' ORDER BY state")]
        return {"issue_types": its, "states": sts, "severities": ["high", "med", "low"],
                "decisions": DECISION_VALUES}
