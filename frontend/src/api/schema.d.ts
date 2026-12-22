/**
 * Bootstrap OpenAPI schema for all LedgerLens API v1 endpoints.
 * Regenerate from the running API with: pnpm generate:api
 */

export type Role = "admin" | "reviewer" | "viewer";
export type DocumentStatus =
  | "UPLOADED"
  | "QUEUED"
  | "PROCESSING"
  | "READY"
  | "NEEDS_REVIEW"
  | "APPROVED"
  | "REJECTED"
  | "FAILED";

export interface ProblemDetails {
  type: string;
  title: string;
  status: number;
  detail: string;
  instance: string;
  code: string;
  errors?: Array<{ loc: string[]; msg: string; type?: string }>;
}

export interface User {
  id: string;
  org_id: string;
  name: string;
  email: string;
  role: Role;
  active: boolean;
  created_at: string;
}

export interface Organisation {
  id: string;
  name: string;
  gstin: string;
  created_at: string;
}

export interface MeResponse {
  user: User;
  organisation: Organisation;
}

export interface InviteResponse {
  id: string;
  org_id: string;
  email: string;
  role: Role;
  expires_at: string;
  created_at: string;
}

export interface UserListResponse {
  items: User[];
  next_cursor: string | null;
}

export interface DocumentListItem {
  id: string;
  original_name: string;
  mime_type: string;
  size_bytes: number;
  page_count: number;
  status: DocumentStatus;
  version: number;
  blocked_reason: string | null;
  failure_code: string | null;
  supplier_name: string | null;
  supplier_gstin: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  grand_total: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  items: DocumentListItem[];
  next_cursor: string | null;
}

export interface LineItem {
  position: number;
  description: string | null;
  hsn_sac: string | null;
  quantity: string | null;
  unit: string | null;
  unit_rate: string | null;
  discount: string | null;
  taxable_value: string | null;
  tax_rate: string | null;
  cgst: string | null;
  sgst_utgst: string | null;
  igst: string | null;
  cess: string | null;
  line_total: string | null;
}

export interface InvoiceDetail {
  is_tax_invoice: boolean;
  supplier_name: string | null;
  supplier_address: string | null;
  supplier_gstin: string | null;
  buyer_name: string | null;
  buyer_address: string | null;
  buyer_gstin: string | null;
  invoice_number: string | null;
  invoice_number_norm: string | null;
  invoice_date: string | null;
  financial_year: string | null;
  place_of_supply_code: string | null;
  reverse_charge: boolean | null;
  taxable_total: string | null;
  cgst_total: string | null;
  sgst_utgst_total: string | null;
  igst_total: string | null;
  cess_total: string | null;
  round_off: string | null;
  grand_total: string | null;
  irn: string | null;
  override_reason: string | null;
  approved_by: string | null;
  approved_at: string | null;
  rejected_reason: string | null;
}

export interface ValidationIssue {
  rule_id: string;
  rule_version: string;
  severity: "error" | "warning";
  field_path: string;
  message: string;
}

export interface DocumentDetail {
  id: string;
  status: DocumentStatus;
  version: number;
  attempts: number;
  original_name: string;
  mime_type: string;
  size_bytes: number;
  page_count: number;
  blocked_reason: string | null;
  failure_code: string | null;
  created_at: string;
  updated_at: string;
  invoice: InvoiceDetail | null;
  line_items: LineItem[];
  field_meta: Record<string, { flags: string[]; edited: boolean }>;
  original_data: Record<string, unknown> | null;
  issues: ValidationIssue[];
}

export interface AuditEvent {
  id: string;
  org_id: string;
  actor_id: string | null;
  entity_type: string;
  entity_id: string;
  action: string;
  changes: Record<string, unknown>;
  created_at: string;
}

export interface AuditListResponse {
  items: AuditEvent[];
  next_cursor: string | null;
}

export interface MetricsSummary {
  total_documents: number;
  status_counts: Record<string, number>;
  review_rate: number;
  p95_latency_ms: number;
  total_cost_usd: string;
  top_corrected_fields: Array<{ field: string; count: number }>;
}

export interface paths {
  "/auth/csrf": {
    get: { responses: { 200: { content: { "application/json": { csrf_token: string } } } } };
  };
  "/auth/register": {
    post: {
      requestBody: {
        content: {
          "application/json": {
            organisation_name: string;
            gstin: string;
            name: string;
            email: string;
            password: string;
          };
        };
      };
      responses: {
        201: { content: { "application/json": User } };
        409: { content: { "application/problem+json": ProblemDetails } };
        422: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/auth/login": {
    post: {
      requestBody: { content: { "application/json": { email: string; password: string } } };
      responses: {
        200: { content: { "application/json": User } };
        401: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/auth/refresh": {
    post: {
      responses: {
        200: { content: { "application/json": User } };
        401: { content: { "application/problem+json": ProblemDetails } };
        403: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/auth/logout": {
    post: {
      responses: {
        204: { content: never };
        403: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/auth/me": {
    get: {
      responses: {
        200: { content: { "application/json": MeResponse } };
        401: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/auth/password-reset": {
    post: {
      requestBody: { content: { "application/json": { email: string } } };
      responses: { 202: { content: { "application/json": { status: string } } } };
    };
  };
  "/auth/password-reset/confirm": {
    post: {
      requestBody: { content: { "application/json": { token: string; password: string } } };
      responses: {
        204: { content: never };
        422: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/users/invites": {
    post: {
      requestBody: { content: { "application/json": { email: string; role: Role } } };
      responses: {
        201: { content: { "application/json": InviteResponse } };
        403: { content: { "application/problem+json": ProblemDetails } };
        409: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/invites/accept": {
    post: {
      requestBody: { content: { "application/json": { token: string; name: string; password: string } } };
      responses: {
        201: { content: { "application/json": User } };
        409: { content: { "application/problem+json": ProblemDetails } };
        422: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/users": {
    get: {
      parameters: { query?: { limit?: number; cursor?: string } };
      responses: {
        200: { content: { "application/json": UserListResponse } };
        403: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/users/{user_id}": {
    patch: {
      parameters: { path: { user_id: string } };
      requestBody: { content: { "application/json": { role?: Role; active?: boolean } } };
      responses: {
        200: { content: { "application/json": User } };
        403: { content: { "application/problem+json": ProblemDetails } };
        404: { content: { "application/problem+json": ProblemDetails } };
        409: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/organisation": {
    patch: {
      requestBody: { content: { "application/json": { name?: string; gstin?: string } } };
      responses: {
        200: { content: { "application/json": Organisation } };
        403: { content: { "application/problem+json": ProblemDetails } };
        422: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/documents": {
    get: {
      parameters: {
        query?: { status?: string; q?: string; from?: string; to?: string; limit?: number; cursor?: string };
      };
      responses: {
        200: { content: { "application/json": DocumentListResponse } };
      };
    };
  };
  "/documents/{document_id}": {
    get: {
      parameters: { path: { document_id: string } };
      responses: {
        200: { content: { "application/json": DocumentDetail } };
        404: { content: { "application/problem+json": ProblemDetails } };
      };
    };
    delete: {
      parameters: { path: { document_id: string } };
      responses: {
        204: { content: never };
        409: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/documents/{document_id}/file": {
    get: {
      parameters: { path: { document_id: string } };
      responses: {
        200: { content: { "application/json": { url: string; expires_at: string } } };
      };
    };
  };
  "/documents/{document_id}/retry": {
    post: {
      parameters: { path: { document_id: string } };
      responses: {
        202: { content: { "application/json": { id: string; status: DocumentStatus; duplicate: boolean } } };
      };
    };
  };
  "/documents/{document_id}/fields": {
    patch: {
      parameters: { path: { document_id: string } };
      requestBody: {
        content: {
          "application/json": { version: number; changes: Record<string, unknown> };
        };
      };
      responses: {
        200: { content: { "application/json": DocumentDetail } };
        409: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/documents/{document_id}/approve": {
    post: {
      parameters: { path: { document_id: string } };
      requestBody: {
        content: {
          "application/json": { version: number; override_reason?: string | null };
        };
      };
      responses: {
        200: { content: { "application/json": DocumentDetail } };
        409: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/documents/{document_id}/reject": {
    post: {
      parameters: { path: { document_id: string } };
      requestBody: {
        content: {
          "application/json": { version: number; reason: string };
        };
      };
      responses: {
        200: { content: { "application/json": DocumentDetail } };
        409: { content: { "application/problem+json": ProblemDetails } };
      };
    };
  };
  "/audit": {
    get: {
      parameters: {
        query?: { entity_id?: string; from?: string; to?: string; limit?: number; cursor?: string };
      };
      responses: {
        200: { content: { "application/json": AuditListResponse } };
      };
    };
  };
  "/metrics/summary": {
    get: {
      parameters: { query?: { from?: string; to?: string } };
      responses: {
        200: { content: { "application/json": MetricsSummary } };
      };
    };
  };
}
