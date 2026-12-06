import { useEffect, useState, type ChangeEvent } from "react";
import {
  approveInvoice,
  CURRENT_USER,
  getInvoice,
  getStats,
  listInvoices,
  rejectInvoice,
  uploadInvoice,
  type EvidenceSpan,
  type Invoice,
  type InvoiceSummary,
  type StatsSummary,
} from "./api";

function money(value: number | null | undefined, currency: string | null) {
  if (value === null || value === undefined) return "–";
  const symbol = currency === "USD" ? "$" : "₹";
  return symbol + value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

const label = (status: string) => status.replace(/_/g, " ");

const REASON_DESCRIPTIONS: Record<string, string> = {
  credit_note: "Credit note (reduces payable balance; cannot be approved for payment).",
  duplicate: "Duplicate invoice (same supplier key, normalized invoice number, and FY already recorded).",
  gstin_invalid: "Supplier GSTIN is missing, malformed, or fails the 15-character Mod-36 checksum.",
  gstin_ocr_suspect: "GSTIN fails checksum by 1 character vs known vendor master (likely OCR garble).",
  vendor_unknown: "Supplier key does not match any active vendor in vendors.csv.",
  vendor_new: "Vendor was onboarded fewer than 90 days before the invoice date.",
  bank_details_changed: "Bank account number or IFSC on the document differs from the vendor master on file.",
  tax_type_mismatch: "Intra-state (Maharashtra 27) invoice charged IGST, or inter-state invoice charged CGST/SGST.",
  totals_mismatch: "Line items + taxes + round-off differ from the stated total by more than ₹1.00.",
  foreign_currency: "Invoice is billed in a foreign currency (requires 2 approvals).",
  domestic_foreign_currency: "Indian GST-registered vendor billing in foreign currency with dual-currency tax values.",
  suspicious_content: "Document contains prompt-injection instructions to automated systems or embedded HTML/script markup.",
  future_invoice_date: "Invoice date is post-dated significantly after document receipt date.",
  processing_error: "Document could not be parsed reliably and was routed to human review.",
};

export default function App() {
  const [invoices, setInvoices] = useState<InvoiceSummary[]>([]);
  const [selected, setSelected] = useState<Invoice | null>(null);
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const [currentUser, setCurrentUser] = useState(CURRENT_USER);
  const [filter, setFilter] = useState<"all" | "needs_review" | "ready_for_approval">("all");
  const [activeField, setActiveField] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [stats, setStats] = useState<StatsSummary | null>(null);

  async function refreshQueue() {
    try {
      const [invList, st] = await Promise.all([listInvoices(), getStats()]);
      setInvoices(invList);
      setStats(st);
    } catch {
      // ignore transient network errors during background poll
    }
  }

  useEffect(() => {
    refreshQueue();
    const timer = setInterval(refreshQueue, 3000);
    return () => clearInterval(timer);
  }, []);

  async function open(id: number) {
    setSelected(await getInvoice(id));
    setNote("");
    setMessage("");
    setActiveField(null);
  }

  async function onUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setMessage(`Processing ${file.name}…`);
    try {
      const created = await uploadInvoice(file);
      setSelected(created);
      setMessage(`Processed ${file.name}`);
      await refreshQueue();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
    event.target.value = "";
  }

  async function approve() {
    if (!selected || submitting) return;
    setSubmitting(true);
    try {
      const result = await approveInvoice(selected.id, note, currentUser);
      setMessage(`Approval recorded (${result.approvals} of ${result.required_approvals})`);
      setSelected(await getInvoice(selected.id));
      await refreshQueue();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setSubmitting(false);
    }
  }

  async function reject() {
    if (!selected || submitting) return;
    setSubmitting(true);
    try {
      await rejectInvoice(selected.id, note, currentUser);
      setMessage("Document rejected");
      setSelected(await getInvoice(selected.id));
      await refreshQueue();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setSubmitting(false);
    }
  }

  const filteredInvoices = invoices.filter((inv) => {
    if (filter === "needs_review") return Boolean(inv.needs_review) && inv.status === "needs_review";
    if (filter === "ready_for_approval") return inv.status === "ready_for_approval";
    return true;
  });

  function renderEvidenceBadge(fieldKey: string) {
    const span: EvidenceSpan | undefined = selected?.evidence?.[fieldKey];
    if (!span) {
      return (
        <span className="ev-badge unverified" title="Not verified by exact character span in source">
          unverified
        </span>
      );
    }
    const isActive = activeField === fieldKey;
    return (
      <button
        type="button"
        className={`ev-badge verified ${isActive ? "active" : ""}`}
        onClick={() => setActiveField(isActive ? null : fieldKey)}
        title={`Source [${span.start}:${span.end}]: "${span.text}"`}
      >
        src [{span.start}:{span.end}]
      </button>
    );
  }

  function renderHighlightedDocument(rawText: string) {
    const span = activeField ? selected?.evidence?.[activeField] : undefined;
    if (!span || span.start < 0 || span.end > rawText.length || span.start >= span.end) {
      return <pre className="document">{rawText}</pre>;
    }
    const before = rawText.slice(0, span.start);
    const match = rawText.slice(span.start, span.end);
    const after = rawText.slice(span.end);
    return (
      <pre className="document">
        {before}
        <mark className="ev-highlight">{match}</mark>
        {after}
      </pre>
    );
  }

  const cannotApprove =
    !selected ||
    submitting ||
    selected.status === "approved" ||
    selected.status === "rejected" ||
    selected.document_type === "credit_note" ||
    selected.required_approvals === 0 ||
    selected.review_reasons.includes("duplicate");

  return (
    <div className="app">
      <header className="topbar">
        <h1>Ledgerline</h1>
        <span className="org">Meridian Precision Components</span>
        {stats && (
          <span className="stats-bar" title="Live observability metrics">
            Docs: {stats.invoices_processed} | Avg LLM cost: ₹{stats.avg_llm_cost_per_invoice_inr.toFixed(2)} | p95:{" "}
            {((stats.latency_p95_ms ?? 0) / 1000).toFixed(1)}s
          </span>
        )}
        <label className="user-switch">
          Reviewer:{" "}
          <select value={currentUser} onChange={(e) => setCurrentUser(e.target.value)}>
            <option value="kavya.iyer">Kavya Iyer (AP Lead)</option>
            <option value="sunil.joshi">Sunil Joshi (Controller)</option>
            <option value="farhan.sheikh">Farhan Sheikh (Head of AP)</option>
          </select>
        </label>
        <label className="upload">
          Upload document
          <input type="file" accept=".txt,.eml,.json" onChange={onUpload} />
        </label>
      </header>
      {message && (
        <p className="message" role="status">
          {message}
        </p>
      )}

      <main className="layout">
        <section className="queue" aria-label="Documents">
          <div className="queue-filters">
            <button
              type="button"
              className={filter === "all" ? "active" : ""}
              onClick={() => setFilter("all")}
            >
              All ({invoices.length})
            </button>
            <button
              type="button"
              className={filter === "needs_review" ? "active" : ""}
              onClick={() => setFilter("needs_review")}
            >
              Needs review ({invoices.filter((i) => i.status === "needs_review").length})
            </button>
            <button
              type="button"
              className={filter === "ready_for_approval" ? "active" : ""}
              onClick={() => setFilter("ready_for_approval")}
            >
              Ready ({invoices.filter((i) => i.status === "ready_for_approval").length})
            </button>
          </div>
          <table>
            <thead>
              <tr>
                <th>Supplier</th>
                <th>Invoice</th>
                <th className="num">Total</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {filteredInvoices.map((inv) => (
                <tr key={inv.id} onClick={() => open(inv.id)} className={selected?.id === inv.id ? "active" : ""}>
                  <td>{inv.supplier_name ?? "Unknown supplier"}</td>
                  <td>
                    {inv.invoice_number}
                    <small>{inv.invoice_date}</small>
                  </td>
                  <td className="num">{money(inv.total, inv.currency)}</td>
                  <td>
                    <span className={`badge ${inv.status}`}>{label(inv.status)}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {filteredInvoices.length === 0 && (
            <p className="empty">No documents match this filter. Upload one from data/invoices/dev.</p>
          )}
        </section>

        <section className="detail" aria-label="Selected document">
          {selected ? (
            <>
              <h2>
                {selected.supplier_name ?? "Unknown supplier"}{" "}
                {renderEvidenceBadge("supplier_name")}
              </h2>
              <dl className="fields">
                <dt>Document type</dt>
                <dd>{selected.document_type ?? "invoice"}</dd>
                <dt>GSTIN</dt>
                <dd>
                  {selected.supplier_gstin ?? "–"} {renderEvidenceBadge("supplier_gstin")}
                </dd>
                <dt>Invoice number</dt>
                <dd>
                  {selected.invoice_number ?? "–"} {renderEvidenceBadge("invoice_number")}
                </dd>
                <dt>Date</dt>
                <dd>
                  {selected.invoice_date ?? "–"} {renderEvidenceBadge("invoice_date")}
                </dd>
                <dt>PO</dt>
                <dd>
                  {selected.po_number ?? "–"} {renderEvidenceBadge("po_number")}
                </dd>
                <dt>Subtotal</dt>
                <dd>
                  {money(selected.subtotal, selected.currency)} {renderEvidenceBadge("subtotal")}
                </dd>
                <dt>CGST</dt>
                <dd>
                  {money(selected.cgst, selected.currency)} {renderEvidenceBadge("cgst")}
                </dd>
                <dt>SGST</dt>
                <dd>
                  {money(selected.sgst, selected.currency)} {renderEvidenceBadge("sgst")}
                </dd>
                <dt>IGST</dt>
                <dd>
                  {money(selected.igst, selected.currency)} {renderEvidenceBadge("igst")}
                </dd>
                <dt>Round off</dt>
                <dd>
                  {money(selected.round_off, selected.currency)} {renderEvidenceBadge("round_off")}
                </dd>
                <dt>Total</dt>
                <dd className="total">
                  {money(selected.total, selected.currency)} {renderEvidenceBadge("total")}
                </dd>
                <dt>Bank</dt>
                <dd>
                  {selected.bank_account ?? "–"} {renderEvidenceBadge("bank_account")} {selected.ifsc}{" "}
                  {renderEvidenceBadge("ifsc")}
                </dd>
              </dl>

              {selected.review_reasons.length > 0 && (
                <div className="callout review">
                  <h3>Needs review</h3>
                  <ul>
                    {selected.review_reasons.map((reason) => (
                      <li key={reason}>
                        <strong>{reason}</strong>: {REASON_DESCRIPTIONS[reason] ?? reason}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {selected.notes && (
                <div className="callout">
                  <h3>Notes on the document</h3>
                  <p>{selected.notes}</p>
                </div>
              )}

              <h3>Line items</h3>
              <table className="lines">
                <thead>
                  <tr>
                    <th>Description</th>
                    <th className="num">Qty</th>
                    <th className="num">Rate</th>
                    <th className="num">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.line_items.map((item, i) => (
                    <tr key={i}>
                      <td>{item.description}</td>
                      <td className="num">{item.quantity}</td>
                      <td className="num">{money(item.unit_price, selected.currency)}</td>
                      <td className="num">{money(item.amount, selected.currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <h3>
                Original document{" "}
                {activeField && (
                  <small className="ev-active-hint">
                    Highlighting source for <strong>{activeField}</strong> (click badge again to clear)
                  </small>
                )}
              </h3>
              {renderHighlightedDocument(selected.raw_text)}

              <div className="decision">
                <textarea
                  placeholder={
                    selected.needs_review
                      ? "Mandatory audit note required to approve a document flagged for review"
                      : "Note for the audit log (optional)"
                  }
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
                <div className="actions">
                  <button onClick={approve} disabled={cannotApprove}>
                    {submitting ? "Submitting…" : "Approve"}
                  </button>
                  <button
                    className="secondary"
                    onClick={reject}
                    disabled={submitting || selected.status === "approved" || selected.status === "rejected"}
                  >
                    Reject
                  </button>
                </div>
                <p className="hint">
                  Status: {label(selected.status)}. Approvals recorded: {selected.approvals_count ?? 0} of{" "}
                  {selected.required_approvals}.
                  {selected.usage && (
                    <>
                      {" "}
                      | LLM calls: {selected.usage.llm_calls}, Cost: ₹{selected.usage.cost_inr.toFixed(3)}, Latency:{" "}
                      {selected.usage.latency_ms}ms
                    </>
                  )}
                </p>
              </div>
            </>
          ) : (
            <p className="empty">Choose a document from the queue to review it.</p>
          )}
        </section>
      </main>
    </div>
  );
}
