"""Databricks Genie Conversation API wrapper — the agent's structured-data tool.

The chat agent calls ``genie_query`` to answer questions about the facility
dataset. Genie translates the natural-language question into SQL against the
curated Genie Space (built on the ``data_readiness.desk`` tables), runs it on a
SQL warehouse, and returns the rows plus the SQL it generated — which we surface
in the UI so a reviewer can see exactly how the answer was produced.

Auth: uses ``WorkspaceClient()`` (Databricks App service principal in prod, or
the local CLI profile in dev). Configure the space via ``GENIE_SPACE_ID``.
"""
from __future__ import annotations

import os

GENIE_SPACE_ID = os.environ.get("GENIE_SPACE_ID", "")
_MAX_ROWS = 50  # cap rows returned to the UI / model


class GenieClient:
    def __init__(self, space_id: str | None = None):
        self.space_id = space_id if space_id is not None else GENIE_SPACE_ID
        self._w = None

    @property
    def configured(self) -> bool:
        return bool(self.space_id)

    def _client(self):
        if self._w is None:
            from databricks.sdk import WorkspaceClient
            self._w = WorkspaceClient()
        return self._w

    def ask(self, question: str, conversation_id: str | None = None) -> dict:
        """Ask Genie a question. Pass conversation_id to continue a conversation.

        Returns: {status, conversation_id, sql, text, columns, data, row_count, error}
        """
        if not self.configured:
            return {"status": "ERROR", "error": "Genie is not configured (set GENIE_SPACE_ID)."}
        try:
            w = self._client()
            if conversation_id:
                msg = w.genie.create_message_and_wait(self.space_id, conversation_id, question)
            else:
                msg = w.genie.start_conversation_and_wait(self.space_id, question)
        except Exception as e:
            return {"status": "ERROR", "error": f"Genie request failed: {e}"}

        out = {
            "status": str(getattr(msg, "status", "") or ""),
            "conversation_id": getattr(msg, "conversation_id", conversation_id),
            "message_id": getattr(msg, "message_id", None) or getattr(msg, "id", None),
            "sql": None, "text": None, "columns": [], "data": [], "row_count": 0,
            "error": str(msg.error) if getattr(msg, "error", None) else None,
        }

        query_attachment_id = None
        for att in (getattr(msg, "attachments", None) or []):
            q = getattr(att, "query", None)
            if q is not None:
                out["sql"] = getattr(q, "query", None) or out["sql"]
                query_attachment_id = getattr(att, "attachment_id", None) or query_attachment_id
                desc = getattr(q, "description", None)
                if desc and not out["text"]:
                    out["text"] = desc
            t = getattr(att, "text", None)
            if t is not None:
                content = getattr(t, "content", None) or str(t)
                out["text"] = (out["text"] + "\n" + content) if out["text"] else content

        # Genie ran a query -> fetch the tabular result. For multi-attachment
        # messages the rows live behind the attachment-scoped endpoint; the
        # message-level endpoint only returns the schema, so try attachment first.
        if out["sql"] and out["conversation_id"] and out["message_id"]:
            sr = None
            try:
                if query_attachment_id:
                    res = w.genie.get_message_attachment_query_result(
                        self.space_id, out["conversation_id"], out["message_id"], query_attachment_id)
                    sr = getattr(res, "statement_response", None)
                if sr is None or not (getattr(getattr(sr, "result", None), "data_array", None)):
                    res = w.genie.get_message_query_result(
                        self.space_id, out["conversation_id"], out["message_id"])
                    sr = getattr(res, "statement_response", None) or sr
            except Exception as e:
                out["error"] = out["error"] or f"result fetch failed: {e}"
            if sr is not None:
                man = getattr(sr, "manifest", None)
                if man and getattr(man, "schema", None) and man.schema.columns:
                    out["columns"] = [c.name for c in man.schema.columns]
                r = getattr(sr, "result", None)
                rows = (getattr(r, "data_array", None) or []) if r else []
                out["data"] = rows[:_MAX_ROWS]
                out["row_count"] = len(out["data"])
        return out
