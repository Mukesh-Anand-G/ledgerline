import json

import pytest
from fastapi.testclient import TestClient

from ledgerline.api import app
from ledgerline.llm.fake import CANNED_EXTRACTION, FakeClient


@pytest.fixture
def client(tmp_path, monkeypatch, fake_llm):
    monkeypatch.setenv("LEDGERLINE_DB", str(tmp_path / "api.db"))
    return TestClient(app)


def test_upload_list_get_approve(client):
    uploaded = client.post("/api/invoices", files={"file": ("dev_001.txt", b"some invoice text", "text/plain")})
    assert uploaded.status_code == 200
    invoice_id = uploaded.json()["id"]

    listed = client.get("/api/invoices").json()
    assert [row["id"] for row in listed] == [invoice_id]

    detail = client.get(f"/api/invoices/{invoice_id}").json()
    assert detail["invoice_number"] == "SIS/26-27/0042"

    approved = client.post(f"/api/invoices/{invoice_id}/approve", json={"user_id": "kavya", "note": "ok"})
    assert approved.json()["status"] == "approved"


def test_approve_is_idempotent_and_creates_single_payment(tmp_path, monkeypatch):
    db_file = str(tmp_path / "idem.db")
    monkeypatch.setenv("LEDGERLINE_DB", db_file)
    llm = FakeClient([json.dumps(CANNED_EXTRACTION)] * 4)
    monkeypatch.setattr("ledgerline.extraction.get_client", lambda: llm)
    tc = TestClient(app)

    res = tc.post("/api/invoices", files={"file": ("dev_001.txt", b"invoice text", "text/plain")})
    inv_id = res.json()["id"]

    # Double-clicking approve by the same or another user must create only ONE payment instruction
    r1 = tc.post(f"/api/invoices/{inv_id}/approve", json={"user_id": "kavya", "note": "ok"})
    r2 = tc.post(f"/api/invoices/{inv_id}/approve", json={"user_id": "kavya", "note": "ok"})
    assert r1.status_code == 200
    assert r2.status_code == 200

    from ledgerline import db
    conn = db.connect(db_file)
    payments = conn.execute("SELECT COUNT(*) FROM payments WHERE invoice_id = ?", (inv_id,)).fetchone()[0]
    assert payments == 1


def test_two_approval_invoice_requires_distinct_approvers(tmp_path, monkeypatch):
    db_file = str(tmp_path / "two_app.db")
    monkeypatch.setenv("LEDGERLINE_DB", db_file)
    high_val = dict(
        CANNED_EXTRACTION,
        subtotal="5,00,000.00",
        cgst="0.00",
        sgst="0.00",
        igst="0.00",
        round_off="0.00",
        total="5,00,000.00",
        line_items=[{"description": "Machinery", "quantity": "1", "unit_price": "500000.00", "amount": "500000.00"}],
    )
    llm = FakeClient([json.dumps(high_val)])
    monkeypatch.setattr("ledgerline.extraction.get_client", lambda: llm)
    tc = TestClient(app)

    inv = tc.post("/api/invoices", files={"file": ("high.txt", b"text", "text/plain")}).json()
    inv_id = inv["id"]
    assert inv["required_approvals"] == 2

    # First approval by kavya
    a1 = tc.post(f"/api/invoices/{inv_id}/approve", json={"user_id": "kavya", "note": "checked"}).json()
    assert a1["approvals"] == 1
    assert a1["status"] != "approved"

    # Second click by same user (kavya) still counts as 1 approval
    a1_dup = tc.post(f"/api/invoices/{inv_id}/approve", json={"user_id": "kavya", "note": "checked again"}).json()
    assert a1_dup["approvals"] == 1
    assert a1_dup["status"] != "approved"

    # Second distinct user (sunil) completes approval
    a2 = tc.post(f"/api/invoices/{inv_id}/approve", json={"user_id": "sunil", "note": "second signoff"}).json()
    assert a2["approvals"] == 2
    assert a2["status"] == "approved"


def test_cannot_approve_duplicate_or_credit_note_or_review_without_note(tmp_path, monkeypatch):
    db_file = str(tmp_path / "policy_enf.db")
    monkeypatch.setenv("LEDGERLINE_DB", db_file)

    dup_doc = dict(CANNED_EXTRACTION, invoice_number="SIS/26-27/0018", invoice_date="02/04/2026")
    cn_doc = dict(CANNED_EXTRACTION, document_type="credit_note", invoice_number="CN-01")
    review_doc = dict(CANNED_EXTRACTION, ifsc="ORBK0009999")  # triggers bank_details_changed

    llm = FakeClient([json.dumps(dup_doc), json.dumps(cn_doc), json.dumps(review_doc)])
    monkeypatch.setattr("ledgerline.extraction.get_client", lambda: llm)
    tc = TestClient(app)

    dup_id = tc.post("/api/invoices", files={"file": ("dup.txt", b"t", "text/plain")}).json()["id"]
    assert tc.post(f"/api/invoices/{dup_id}/approve", json={"user_id": "kavya", "note": "override"}).status_code == 400

    cn_id = tc.post("/api/invoices", files={"file": ("cn.txt", b"t", "text/plain")}).json()["id"]
    assert tc.post(f"/api/invoices/{cn_id}/approve", json={"user_id": "kavya", "note": "override"}).status_code == 400

    rev_id = tc.post("/api/invoices", files={"file": ("rev.txt", b"t", "text/plain")}).json()["id"]
    # Missing note on needs_review document -> 400
    assert tc.post(f"/api/invoices/{rev_id}/approve", json={"user_id": "kavya", "note": "   "}).status_code == 400
    # With note -> 200
    assert (
        tc.post(f"/api/invoices/{rev_id}/approve", json={"user_id": "kavya", "note": "verified by phone"}).status_code
        == 200
    )


def test_stats_counts_processed_documents(client):
    client.post("/api/invoices", files={"file": ("a.txt", b"text", "text/plain")})
    assert client.get("/api/stats").json()["invoices_processed"] == 1
