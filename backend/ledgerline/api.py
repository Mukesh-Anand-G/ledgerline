"""HTTP API used by the reviewer UI.  Run: uvicorn ledgerline.api:app --reload"""
from __future__ import annotations

import math

from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import db
from .config import POLICY_VERSION, PROMPT_VERSION, USD_TO_INR, get_settings
from .pipeline import process_document
from .reference import load_reference

app = FastAPI(title="Ledgerline API", version="0.4.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def get_conn():
    conn = db.connect(get_settings().db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_org(x_org_id: str = Header(default="meridian")) -> str:
    return x_org_id


class DecisionRequest(BaseModel):
    user_id: str
    note: str = ""


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "policy_version": POLICY_VERSION, "prompt_version": PROMPT_VERSION}


@app.post("/api/invoices")
async def upload_invoice(file: UploadFile, org_id: str = Depends(get_org), conn=Depends(get_conn)):
    raw_text = (await file.read()).decode("utf-8")
    document_id = (file.filename or "upload").rsplit(".", 1)[0]
    return process_document(conn, load_reference(), raw_text, document_id, org_id=org_id, filename=file.filename)


@app.get("/api/invoices")
def list_invoices(org_id: str = Depends(get_org), conn=Depends(get_conn)):
    rows = conn.execute(
        "SELECT id, document_id, document_type, supplier_name, invoice_number, invoice_date, currency, total, "
        "status, needs_review, required_approvals FROM invoices WHERE org_id = ? ORDER BY id DESC",
        (org_id,),
    ).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/invoices/{invoice_id}")
def get_invoice(invoice_id: int, conn=Depends(get_conn)):
    invoice = db.get_invoice(conn, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


@app.post("/api/invoices/{invoice_id}/approve")
def approve_invoice(invoice_id: int, body: DecisionRequest, conn=Depends(get_conn)):
    invoice = db.get_invoice(conn, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")

    user_id = (body.user_id or "").strip()
    note = (body.note or "").strip()
    if not user_id:
        raise HTTPException(status_code=400, detail="user_id is required")

    # AP Policy §2 & §4.1: Credit notes are never approved for payment.
    if invoice.get("document_type") == "credit_note" or invoice.get("required_approvals") == 0:
        raise HTTPException(status_code=400, detail="Credit notes cannot be approved for payment.")

    # AP Policy §4.4: Invoices flagged duplicate cannot be approved.
    if "duplicate" in (invoice.get("review_reasons") or []):
        raise HTTPException(status_code=400, detail="Duplicate invoices cannot be approved; reject instead.")

    # Cannot approve a rejected document
    if invoice["status"] == "rejected":
        raise HTTPException(status_code=400, detail="Rejected invoices cannot be approved.")

    # AP Policy §4.5: An approver must record a note when approving a document that needed review.
    if invoice.get("needs_review") and not note:
        raise HTTPException(status_code=400, detail="A note is required when approving a document that needed review.")

    # AP Policy §4.2 & §4.6: Each approval must come from a different person; one person approving twice counts once.
    conn.execute(
        "INSERT OR IGNORE INTO approvals (invoice_id, user_id, note) VALUES (?, ?, ?)",
        (invoice_id, user_id, note),
    )
    conn.execute(
        "INSERT INTO audit_logs (invoice_id, action, user_id, note) VALUES (?, 'approve', ?, ?)",
        (invoice_id, user_id, note),
    )

    approvals = conn.execute(
        "SELECT COUNT(DISTINCT user_id) FROM approvals WHERE invoice_id = ?",
        (invoice_id,),
    ).fetchone()[0]

    status = invoice["status"]
    if approvals >= invoice["required_approvals"]:
        status = "approved"
        conn.execute("UPDATE invoices SET status = 'approved' WHERE id = ?", (invoice_id,))
        conn.execute(
            "INSERT OR IGNORE INTO payments (invoice_id, amount) VALUES (?, ?)",
            (invoice_id, invoice["total"] or 0.0),
        )
    conn.commit()
    return {
        "id": invoice_id,
        "approvals": approvals,
        "required_approvals": invoice["required_approvals"],
        "status": status,
    }


@app.post("/api/invoices/{invoice_id}/reject")
def reject_invoice(invoice_id: int, body: DecisionRequest, conn=Depends(get_conn)):
    invoice = db.get_invoice(conn, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if invoice["status"] == "approved":
        raise HTTPException(status_code=400, detail="Approved invoices with a payment instruction cannot be rejected.")

    user_id = (body.user_id or "reviewer").strip()
    note = (body.note or "").strip()
    conn.execute("UPDATE invoices SET status = 'rejected' WHERE id = ?", (invoice_id,))
    conn.execute(
        "INSERT INTO audit_logs (invoice_id, action, user_id, note) VALUES (?, 'reject', ?, ?)",
        (invoice_id, user_id, note),
    )
    conn.commit()
    return {"id": invoice_id, "status": "rejected"}


def _percentile(sorted_vals: list[int | float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil((pct / 100.0) * len(sorted_vals)) - 1))
    return float(sorted_vals[idx])


@app.get("/api/stats")
def stats(org_id: str = Depends(get_org), conn=Depends(get_conn)):
    """Feeds the cost and observability dashboard."""
    inv_row = conn.execute(
        "SELECT COUNT(*) AS total_invoices, SUM(CASE WHEN needs_review = 1 THEN 1 ELSE 0 END) AS review_count "
        "FROM invoices WHERE org_id = ?",
        (org_id,),
    ).fetchone()
    total_invoices = inv_row["total_invoices"] or 0
    review_count = inv_row["review_count"] or 0

    call_row = conn.execute(
        "SELECT COUNT(DISTINCT c.invoice_id) AS llm_invoices, COUNT(c.id) AS total_calls, "
        "COALESCE(SUM(c.input_tokens), 0) AS input_tokens, COALESCE(SUM(c.output_tokens), 0) AS output_tokens, "
        "COALESCE(SUM(c.cost_usd), 0) AS cost_usd "
        "FROM llm_calls c JOIN invoices i ON i.id = c.invoice_id WHERE i.org_id = ?",
        (org_id,),
    ).fetchone()

    latencies = [
        r[0]
        for r in conn.execute(
            "SELECT COALESCE(SUM(c.latency_ms), 0) FROM invoices i "
            "LEFT JOIN llm_calls c ON c.invoice_id = i.id WHERE i.org_id = ? GROUP BY i.id ORDER BY 1 ASC",
            (org_id,),
        ).fetchall()
    ]

    total_inr = (call_row["cost_usd"] or 0.0) * USD_TO_INR
    denom = total_invoices or call_row["llm_invoices"] or 0
    return {
        "invoices_processed": total_invoices,
        "llm_cost_inr": round(total_inr, 2),
        "avg_llm_cost_per_invoice_inr": round(total_inr / denom, 4) if denom else 0.0,
        "total_llm_calls": call_row["total_calls"] or 0,
        "total_input_tokens": call_row["input_tokens"] or 0,
        "total_output_tokens": call_row["output_tokens"] or 0,
        "review_rate": round(review_count / total_invoices, 4) if total_invoices else 0.0,
        "latency_p50_ms": round(_percentile(latencies, 50), 1),
        "latency_p95_ms": round(_percentile(latencies, 95), 1),
        "prompt_version": PROMPT_VERSION,
        "policy_version": POLICY_VERSION,
    }
