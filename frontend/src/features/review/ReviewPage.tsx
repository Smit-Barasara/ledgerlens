import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { apiClient } from "../../api/client";
import type { DocumentDetail } from "../../api/schema";
import { PdfPreview } from "../../components/PdfPreview";
import { StatusBanner } from "../../components/StatusBanner";
import { formatApiError } from "../../lib/errors";
import { useAuth } from "../auth/AuthContext";

const HEADER_FIELDS: Array<{ key: string; label: string; type?: string }> = [
  { key: "supplier_name", label: "Supplier name" },
  { key: "supplier_gstin", label: "Supplier GSTIN" },
  { key: "buyer_gstin", label: "Buyer GSTIN" },
  { key: "invoice_number", label: "Invoice number" },
  { key: "invoice_date", label: "Invoice date", type: "date" },
  { key: "place_of_supply_code", label: "Place of supply (code)" },
  { key: "taxable_total", label: "Taxable total" },
  { key: "cgst_total", label: "CGST total" },
  { key: "sgst_utgst_total", label: "SGST/UTGST total" },
  { key: "igst_total", label: "IGST total" },
  { key: "cess_total", label: "Cess total" },
  { key: "round_off", label: "Round off" },
  { key: "grand_total", label: "Grand total" },
  { key: "irn", label: "IRN" },
];

export function ReviewPage() {
  const { id = "" } = useParams();
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const isReadOnlyRole = user?.role === "viewer";

  const [draft, setDraft] = useState<Record<string, string>>({});
  const [dirty, setDirty] = useState(false);
  const [banner, setBanner] = useState<{ tone: "success" | "error" | "info"; message: string } | null>(null);
  const [conflict, setConflict] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [rotation, setRotation] = useState(0);
  const [overrideReason, setOverrideReason] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [showReject, setShowReject] = useState(false);

  const detailQuery = useQuery({
    queryKey: ["document", id],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/documents/{document_id}", {
        params: { path: { document_id: id } },
      });
      if (error || !data) throw new Error(formatApiError(error, "Unable to load document."));
      return data;
    },
    enabled: Boolean(id),
  });

  const fileQuery = useQuery({
    queryKey: ["document-file", id],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/documents/{document_id}/file", {
        params: { path: { document_id: id } },
      });
      if (error || !data) throw new Error("Unable to load file preview.");
      return data;
    },
    enabled: Boolean(id),
  });

  const doc: DocumentDetail | undefined = detailQuery.data;
  const editable =
    !isReadOnlyRole && (doc?.status === "READY" || doc?.status === "NEEDS_REVIEW");

  useEffect(() => {
    if (doc?.invoice && !dirty) {
      const next: Record<string, string> = {};
      for (const f of HEADER_FIELDS) {
        const val = (doc.invoice as unknown as Record<string, unknown>)[f.key];
        next[f.key] = val == null ? "" : String(val);
      }
      setDraft(next);
    }
  }, [doc, dirty]);

  // Warn before closing tab with unsaved changes.
  useEffect(() => {
    if (!dirty) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty]);

  const handleSave = useCallback(async () => {
    if (!doc || !editable) return;
    setBanner(null);
    setConflict(false);
    const changes: Record<string, unknown> = {};
    for (const f of HEADER_FIELDS) {
      const prev = (doc.invoice as unknown as Record<string, unknown> | null)?.[f.key];
      const prevStr = prev == null ? "" : String(prev);
      const currStr = draft[f.key] ?? "";
      if (currStr !== prevStr) {
        changes[f.key] = currStr === "" ? null : currStr;
      }
    }
    const { data, error, response } = await apiClient.PATCH("/documents/{document_id}/fields", {
      params: { path: { document_id: doc.id } },
      body: { version: doc.version, changes },
    });
    if (response.status === 409) {
      setConflict(true);
      setBanner({
        tone: "error",
        message: "Version conflict: another user updated this document. Your input is preserved — reload when ready.",
      });
      return;
    }
    if (error || !data) {
      setBanner({ tone: "error", message: formatApiError(error, "Unable to save changes.") });
      return;
    }
    setDirty(false);
    queryClient.setQueryData(["document", id], data);
    setBanner({ tone: "success", message: "Changes saved and rules re-evaluated." });
  }, [doc, editable, draft, queryClient, id]);

  // Ctrl+S shortcut.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void handleSave();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleSave]);

  const handleApprove = async () => {
    if (!doc) return;
    setBanner(null);
    const { data, error } = await apiClient.POST("/documents/{document_id}/approve", {
      params: { path: { document_id: doc.id } },
      body: {
        version: doc.version,
        override_reason: overrideReason.trim() || null,
      },
    });
    if (error || !data) {
      setBanner({ tone: "error", message: formatApiError(error, "Approval failed.") });
      return;
    }
    setDirty(false);
    queryClient.setQueryData(["document", id], data);
    setBanner({ tone: "success", message: "Invoice approved." });
  };

  const handleReject = async () => {
    if (!doc || !rejectReason.trim()) return;
    setBanner(null);
    const { data, error } = await apiClient.POST("/documents/{document_id}/reject", {
      params: { path: { document_id: doc.id } },
      body: { version: doc.version, reason: rejectReason.trim() },
    });
    if (error || !data) {
      setBanner({ tone: "error", message: formatApiError(error, "Rejection failed.") });
      return;
    }
    setShowReject(false);
    setDirty(false);
    queryClient.setQueryData(["document", id], data);
    setBanner({ tone: "info", message: "Invoice rejected." });
  };

  if (detailQuery.isLoading) {
    return <div className="p-8 text-sm text-slate-500">Loading document...</div>;
  }
  if (detailQuery.isError || !doc) {
    return <StatusBanner tone="error" message={detailQuery.error?.message ?? "Document not found."} />;
  }

  const hasErrors = doc.issues.some((i) => i.severity === "error");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link to="/documents" className="text-xs text-slate-500 hover:underline">
            ← Back to documents
          </Link>
          <h1 className="text-xl font-bold text-slate-900">
            {doc.original_name}{" "}
            <span className="ml-2 rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
              {doc.status}
            </span>
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {conflict && (
            <button
              type="button"
              onClick={() => {
                setDirty(false);
                setConflict(false);
                void detailQuery.refetch();
              }}
              className="rounded-md border border-amber-400 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900"
            >
              Reload latest
            </button>
          )}
          {editable && (
            <>
              <button
                type="button"
                onClick={() => void handleSave()}
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 hover:bg-slate-50"
              >
                Save (Ctrl+S)
              </button>
              <button
                type="button"
                onClick={() => setShowReject((v) => !v)}
                className="rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50"
              >
                Reject
              </button>
              <button
                type="button"
                onClick={() => void handleApprove()}
                className="rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800"
              >
                Approve
              </button>
            </>
          )}
        </div>
      </div>

      {banner && <StatusBanner tone={banner.tone} message={banner.message} />}

      {hasErrors && editable && (
        <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <label htmlFor="override-reason" className="block font-medium">
            Open errors exist. Override reason (10+ characters) required to approve:
          </label>
          <input
            id="override-reason"
            type="text"
            value={overrideReason}
            onChange={(e) => setOverrideReason(e.target.value)}
            className="mt-1 w-full rounded-md border border-amber-300 bg-white px-3 py-1.5 text-sm"
            placeholder="Explain why you are approving despite open errors..."
          />
        </div>
      )}

      {showReject && (
        <div className="flex items-end gap-2 rounded-md border border-red-200 bg-red-50 p-3">
          <div className="flex-1">
            <label htmlFor="reject-reason" className="block text-xs font-medium text-red-800">
              Rejection reason
            </label>
            <input
              id="reject-reason"
              type="text"
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              className="mt-1 w-full rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm"
            />
          </div>
          <button
            type="button"
            onClick={() => void handleReject()}
            className="rounded-md bg-red-700 px-3 py-1.5 text-sm font-medium text-white"
          >
            Confirm reject
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Left pane: document preview */}
        <section className="flex flex-col rounded-lg border border-slate-200 bg-white">
          <div className="flex items-center justify-between border-b border-slate-200 px-3 py-2 text-xs">
            <span className="font-medium text-slate-600">Preview ({doc.page_count} page{doc.page_count > 1 ? "s" : ""})</span>
            <div className="flex gap-1.5">
              <button type="button" onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))} className="rounded border px-2 py-0.5">-</button>
              <span className="px-1 py-0.5">{Math.round(zoom * 100)}%</span>
              <button type="button" onClick={() => setZoom((z) => Math.min(2.5, z + 0.25))} className="rounded border px-2 py-0.5">+</button>
              <button type="button" onClick={() => setRotation((r) => (r + 90) % 360)} className="rounded border px-2 py-0.5">Rotate</button>
            </div>
          </div>
          <div className="flex min-h-[540px] items-center justify-center overflow-auto bg-slate-100 p-4">
            {fileQuery.data ? (
              doc.mime_type === "application/pdf" ? (
                <PdfPreview url={fileQuery.data.url} zoom={zoom} rotation={rotation} />
              ) : (
                <img
                  src={fileQuery.data.url}
                  alt={doc.original_name}
                  className="max-w-full rounded shadow"
                  style={{ transform: `rotate(${rotation}deg) scale(${zoom})` }}
                />
              )
            ) : (
              <span className="text-sm text-slate-500">Loading preview...</span>
            )}
          </div>
        </section>

        {/* Right pane: issues + fields + line items */}
        <section className="space-y-4">
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-slate-900">
              Validation issues ({doc.issues.length})
            </h2>
            {doc.issues.length === 0 ? (
              <p className="mt-2 text-xs text-emerald-700">No open validation issues.</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {doc.issues.map((issue, idx) => (
                  <li key={`${issue.rule_id}-${idx}`}>
                    <button
                      type="button"
                      onClick={() => document.getElementById(`field-${issue.field_path}`)?.focus()}
                      className={`w-full rounded-md border px-3 py-1.5 text-left text-xs ${
                        issue.severity === "error"
                          ? "border-red-200 bg-red-50 text-red-800"
                          : "border-amber-200 bg-amber-50 text-amber-900"
                      }`}
                    >
                      <span className="font-semibold">
                        [{issue.severity.toUpperCase()} {issue.rule_id}]
                      </span>{" "}
                      {issue.message}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-slate-900">Invoice header</h2>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              {HEADER_FIELDS.map((f) => {
                const meta = doc.field_meta[f.key];
                const flags = meta?.flags ?? [];
                return (
                  <div key={f.key}>
                    <label htmlFor={`field-${f.key}`} className="flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>{f.label}</span>
                      {flags.length > 0 && (
                        <span className="text-[10px] font-semibold text-amber-700">
                          ⚠ {flags.join(", ")}
                        </span>
                      )}
                    </label>
                    <input
                      id={`field-${f.key}`}
                      type={f.type ?? "text"}
                      disabled={!editable}
                      value={draft[f.key] ?? ""}
                      onChange={(e) => {
                        setDraft((d) => ({ ...d, [f.key]: e.target.value }));
                        setDirty(true);
                      }}
                      className="mt-1 block w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm disabled:bg-slate-50"
                    />
                  </div>
                );
              })}
            </div>
          </div>

          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-slate-900">
              Line items ({doc.line_items.length})
            </h2>
            {doc.line_items.length === 0 ? (
              <p className="mt-2 text-xs text-slate-500">No line items extracted.</p>
            ) : (
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b text-slate-500">
                    <tr>
                      <th className="py-1.5 pr-2">#</th>
                      <th className="py-1.5 pr-2">Description</th>
                      <th className="py-1.5 pr-2">HSN</th>
                      <th className="py-1.5 pr-2 text-right">Taxable</th>
                      <th className="py-1.5 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {doc.line_items.map((li) => (
                      <tr key={li.position}>
                        <td className="py-1.5 pr-2">{li.position}</td>
                        <td className="py-1.5 pr-2">{li.description ?? "—"}</td>
                        <td className="py-1.5 pr-2 font-mono">{li.hsn_sac ?? "—"}</td>
                        <td className="py-1.5 pr-2 text-right font-mono">{li.taxable_value ?? "—"}</td>
                        <td className="py-1.5 text-right font-mono">{li.line_total ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
