export const ORG_ID = "meridian";
export const CURRENT_USER = "kavya.iyer";

export type EvidenceSpan = {
  start: number;
  end: number;
  text: string;
};

export type ApprovalRecord = {
  user_id: string;
  note: string;
  created_at: string;
};

export type InvoiceSummary = {
  id: number;
  document_id: string;
  document_type?: string | null;
  supplier_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  currency: string | null;
  total: number | null;
  status: string;
  needs_review: number | boolean;
  required_approvals?: number;
};

export type LineItem = {
  description: string;
  quantity: number | null;
  unit_price: number | null;
  amount: number;
};

export type Invoice = InvoiceSummary & {
  raw_text: string;
  supplier_gstin: string | null;
  subtotal: number | null;
  cgst: number | null;
  sgst: number | null;
  igst: number | null;
  round_off: number | null;
  bank_account: string | null;
  ifsc: string | null;
  po_number: string | null;
  notes: string | null;
  line_items: LineItem[];
  warnings: string[];
  review_reasons: string[];
  required_approvals: number;
  evidence?: Record<string, EvidenceSpan>;
  approvals_list?: ApprovalRecord[];
  approvals_count?: number;
  usage?: {
    llm_calls: number;
    input_tokens: number;
    output_tokens: number;
    cost_inr: number;
    latency_ms: number;
  };
};

export type DecisionResult = {
  id: number;
  status: string;
  approvals?: number;
  required_approvals?: number;
};

export type StatsSummary = {
  invoices_processed: number;
  llm_cost_inr: number;
  avg_llm_cost_per_invoice_inr: number;
  total_llm_calls?: number;
  review_rate?: number;
  latency_p50_ms?: number;
  latency_p95_ms?: number;
};

const orgHeaders = { "X-Org-Id": ORG_ID };

export async function listInvoices(): Promise<InvoiceSummary[]> {
  const response = await fetch("/api/invoices", { headers: orgHeaders });
  return response.json();
}

export async function getInvoice(id: number): Promise<Invoice> {
  const response = await fetch(`/api/invoices/${id}`);
  return response.json();
}

export async function getStats(): Promise<StatsSummary> {
  const response = await fetch("/api/stats", { headers: orgHeaders });
  return response.json();
}

export async function uploadInvoice(file: File): Promise<Invoice> {
  const body = new FormData();
  body.append("file", file);
  const response = await fetch("/api/invoices", { method: "POST", headers: orgHeaders, body });
  if (!response.ok) throw new Error(`Couldn't process ${file.name} (HTTP ${response.status})`);
  return response.json();
}

async function decide(
  id: number,
  action: "approve" | "reject",
  note: string,
  userId: string = CURRENT_USER,
): Promise<DecisionResult> {
  const response = await fetch(`/api/invoices/${id}/${action}`, {
    method: "POST",
    headers: { ...orgHeaders, "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId, note }),
  });
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload.detail || `Action ${action} failed (HTTP ${response.status})`);
  }
  return payload;
}

export const approveInvoice = (id: number, note: string, userId: string = CURRENT_USER) =>
  decide(id, "approve", note, userId);
export const rejectInvoice = (id: number, note: string, userId: string = CURRENT_USER) =>
  decide(id, "reject", note, userId);
