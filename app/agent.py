"""Readiness Assistant — an OpenAI agent with two tools, streamed over SSE.

Tools:
  * ``web_search``  — OpenAI's hosted web search (live external facts: clinical
                      guidelines, what a specialty is, standards, news).
  * ``genie_query`` — Databricks Genie over the curated facility tables (counts,
                      rankings, states, claims, issues, readiness metrics, …).

``run_chat`` is a generator that yields event dicts as the agent works, so the
FastAPI endpoint can stream them to the chat dock:
    {type:"status", key, text, done?}     tool activity (web search / Genie)
    {type:"genie",  sql, columns, rows, row_count, text, error}
    {type:"sources", items:[{title,url}]} web-search citations
    {type:"answer", text}                 final answer
    {type:"error",  message}              hard failure
    {type:"done"}                         stream complete
"""
from __future__ import annotations

import json
import os

from genie_tool import GenieClient

OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1")
WEB_SEARCH_TYPE = os.environ.get("OPENAI_WEB_SEARCH_TYPE", "web_search")  # or web_search_preview
MAX_TOOL_ROUNDS = 8

SYSTEM = (
    "You are the Readiness Assistant inside the Data Readiness Desk — a tool for reviewing a "
    "scraped India healthcare-facility dataset (a Track-4 data-quality project). The dataset has "
    "facilities, capability claims (facility+specialty with trust scores/badges), a flagged-record "
    "review queue, per-facility data-quality issues, and dataset readiness metrics.\n\n"
    "You have two tools:\n"
    "- genie_query: answer questions about THIS dataset (counts, rankings, by-state, claims, badges, "
    "tiers, disputes, issues, coherence, readiness, reviewer decisions). It runs SQL via Databricks "
    "Genie and returns rows. Prefer it for anything about the data on screen.\n"
    "- web_search: look up EXTERNAL/world facts (clinical guidelines, definitions, standards, news).\n\n"
    "Be concise and concrete. After genie_query, state the finding in a sentence — the UI separately "
    "shows the SQL and a result table, so don't paste large tables. Cite sources when you web search. "
    "If a question mixes both (e.g. 'do our dialysis facilities meet WHO norms?'), use both tools."
)


def agent_health() -> dict:
    return {
        "configured": bool(os.environ.get("OPENAI_API_KEY")),
        "model": OPENAI_MODEL,
        "web_search": True,
        "genie": GenieClient().configured,
    }


def _client():
    if not os.environ.get("OPENAI_API_KEY"):
        return None
    from openai import OpenAI
    return OpenAI()


def _tools(genie_on: bool) -> list:
    tools = [{"type": WEB_SEARCH_TYPE}]
    if genie_on:
        tools.append({
            "type": "function",
            "name": "genie_query",
            "description": ("Query the facility dataset (facilities, capability claims, review_queue, "
                            "data-quality issues, readiness metrics) in natural language. Returns the "
                            "SQL Genie generated and the result rows."),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string",
                                 "description": "A natural-language question about the dataset."},
                },
                "required": ["question"],
                "additionalProperties": False,
            },
        })
    return tools


def _genie_for_model(g: dict) -> dict:
    """Compact view of a Genie result to feed back to the model (keeps tokens sane)."""
    return {
        "sql": g.get("sql"),
        "columns": g.get("columns"),
        "rows": (g.get("data") or [])[:25],
        "row_count": g.get("row_count"),
        "text": g.get("text"),
        "error": g.get("error"),
    }


def _sources(resp) -> list:
    """Pull url_citation annotations off the response message(s)."""
    seen, out = set(), []
    for item in getattr(resp, "output", []) or []:
        for c in getattr(item, "content", None) or []:
            for ann in getattr(c, "annotations", None) or []:
                url = getattr(ann, "url", None)
                if url and url not in seen:
                    seen.add(url)
                    out.append({"title": getattr(ann, "title", None) or url, "url": url})
    return out


def run_chat(messages: list):
    """Generator yielding SSE event dicts for one assistant turn."""
    client = _client()
    if client is None:
        yield {"type": "error", "message": "OPENAI_API_KEY is not set on the server."}
        yield {"type": "done"}
        return

    genie = GenieClient()
    tools = _tools(genie.configured)
    genie_convo = None  # carried across genie calls within this turn

    inp = [{"role": m["role"], "content": m["content"]} for m in messages if m.get("content")]
    kwargs = dict(model=OPENAI_MODEL, instructions=SYSTEM, tools=tools, input=inp)

    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = client.responses.create(**kwargs)
        except Exception as e:
            yield {"type": "error", "message": f"OpenAI error: {e}"}
            yield {"type": "done"}
            return

        fn_calls = []
        for item in getattr(resp, "output", []) or []:
            itype = getattr(item, "type", None)
            if itype == "web_search_call":
                yield {"type": "status", "key": f"ws_{getattr(item, 'id', '')}",
                       "text": "Searched the web", "done": True}
            elif itype == "function_call" and getattr(item, "name", "") == "genie_query":
                fn_calls.append(item)

        if fn_calls:
            tool_outputs = []
            for fc in fn_calls:
                try:
                    q = (json.loads(fc.arguments or "{}")).get("question", "")
                except Exception:
                    q = ""
                label = f"Asking Genie: {q[:64]}" if q else "Asking Genie"
                yield {"type": "status", "key": fc.call_id, "text": label}
                g = genie.ask(q, genie_convo)
                if g.get("conversation_id"):
                    genie_convo = g["conversation_id"]
                yield {"type": "status", "key": fc.call_id, "text": label, "done": True}
                yield {"type": "genie", "sql": g.get("sql"), "columns": g.get("columns", []),
                       "rows": g.get("data", []), "row_count": g.get("row_count"),
                       "text": g.get("text"), "error": g.get("error")}
                tool_outputs.append({
                    "type": "function_call_output", "call_id": fc.call_id,
                    "output": json.dumps(_genie_for_model(g))[:8000],
                })
            kwargs = dict(model=OPENAI_MODEL, tools=tools,
                          previous_response_id=resp.id, input=tool_outputs)
            continue

        # No tool calls -> this is the final answer.
        src = _sources(resp)
        if src:
            yield {"type": "sources", "items": src}
        yield {"type": "answer", "text": getattr(resp, "output_text", "") or ""}
        yield {"type": "done"}
        return

    yield {"type": "answer", "text": "(Stopped after too many tool steps — please rephrase.)"}
    yield {"type": "done"}
