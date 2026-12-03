"""Upload -> validate -> analyze -> persist. Shared by the API, the eval harness and the tests."""
from __future__ import annotations

import time
from typing import Dict

from .agents.analysis import analyze_document
from .guardrails.upload import UploadRejected, validate
from .logging_setup import new_id
from .telemetry import DOCS, span
from .tokens import BudgetExceeded


class IngestError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


async def ingest_document(svc, session_id: str, filename: str, data: bytes, declared_mime: str = "", lang: str = "en") -> Dict:
    s = svc.settings
    existing = svc.store.docs_for_session(session_id)
    if len(existing) >= s.max_docs_per_session:
        svc.guard("upload", "too_many_documents", "block", "low", str(len(existing)), session_id)
        raise IngestError(409, "too_many_documents", f"You can upload up to {s.max_docs_per_session} documents per session.")
    with span("upload_validate"):
        try:
            up = validate(data, filename, s, declared_mime)
        except UploadRejected as e:
            svc.guard("upload", e.rule, "block", "medium", filename[:60], session_id)
            DOCS.inc(outcome="rejected")
            raise IngestError(422, e.rule, e.message)
    doc_id = "doc_" + new_id(10)
    key = f"{session_id}/{doc_id}"
    svc.blobs.put(key, up.data)
    try:
        with span("analyze_document", doc_id=doc_id):
            res = await analyze_document(svc.gw, s, up, session_id=session_id, doc_id=doc_id, lang=lang,
                                         on_event=lambda stage, rule, action, sev, detail: svc.guard(stage, rule, action, sev, detail, session_id))
    except BudgetExceeded as e:
        svc.blobs.delete(key)
        svc.guard("budget", e.scope, "block", "high", e.detail, session_id)
        raise IngestError(429, "budget_exceeded", "This document is too large for the current usage limits.")
    except ValueError as e:
        svc.blobs.delete(key)
        raise IngestError(422, "unreadable_document", str(e))
    except Exception as e:  # noqa: BLE001
        svc.blobs.delete(key)
        raise IngestError(502, "analysis_failed", "We couldn't analyse this document right now. Please try again.") from e
    doc = {"id": doc_id, "session_id": session_id, "filename": up.filename, "mime": up.mime, "size": len(up.data), "pages": res["analysis"]["pages"],
           "sha256": up.sha256, "expires_at": time.time() + s.data_ttl_minutes * 60, "analysis": res["analysis"], "clauses": res["clauses"]}
    svc.store.add_document(doc)
    return doc


def purge(svc) -> int:
    rows = svc.store.purge_expired()
    for r in rows:
        svc.blobs.delete(f"{r['session_id']}/{r['id']}")
        svc.chat.forget(r["session_id"])
    return len(rows)
