import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { apiClient } from "../../api/client";
import type { DocumentStatus } from "../../api/schema";
import { StatusBanner } from "../../components/StatusBanner";
import { formatApiError } from "../../lib/errors";
import { useAuth } from "../auth/AuthContext";

const STATUS_BADGE: Record<DocumentStatus, string> = {
  UPLOADED: "bg-slate-100 text-slate-700",
  QUEUED: "bg-blue-50 text-blue-700",
  PROCESSING: "bg-indigo-50 text-indigo-700",
  READY: "bg-emerald-50 text-emerald-700",
  NEEDS_REVIEW: "bg-amber-50 text-amber-800",
  APPROVED: "bg-green-100 text-green-800",
  REJECTED: "bg-red-50 text-red-700",
  FAILED: "bg-red-100 text-red-800",
};

function readCsrfCookie(): string {
  const match = document.cookie.split(";").map((s) => s.trim()).find((s) => s.startsWith("ll_csrf="));
  return match ? decodeURIComponent(match.slice("ll_csrf=".length)) : "";
}

export function DocumentsPage() {
  const { user } = useAuth();
  const canUpload = user?.role === "admin" || user?.role === "reviewer";
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const statusFilter = searchParams.get("status") ?? "";
  const searchQuery = searchParams.get("q") ?? "";
  const [uploadNotices, setUploadNotices] = useState<Array<{ name: string; ok: boolean; msg: string }>>([]);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const docsQuery = useQuery({
    queryKey: ["documents", statusFilter, searchQuery],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/documents", {
        params: {
          query: {
            ...(statusFilter ? { status: statusFilter } : {}),
            ...(searchQuery ? { q: searchQuery } : {}),
            limit: 50,
          },
        },
      });
      if (error || !data) throw new Error(formatApiError(error, "Unable to load documents."));
      return data;
    },
  });

  // Live SSE updates with automatic refetch on reconnect.
  useEffect(() => {
    const es = new EventSource("/api/v1/events", { withCredentials: true });
    es.onmessage = () => {
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    };
    es.onopen = () => {
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    };
    return () => es.close();
  }, [queryClient]);

  const uploadFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList).slice(0, 20);
    setUploading(true);
    const notices: Array<{ name: string; ok: boolean; msg: string }> = [];
    const csrf = readCsrfCookie();

    // At most 3 concurrent uploads per docs/PRD.md section 6.1.
    let idx = 0;
    const workers = Array.from({ length: Math.min(3, files.length) }, async () => {
      while (idx < files.length) {
        const file = files[idx++];
        if (!file) continue;
        const form = new FormData();
        form.append("file", file);
        try {
          const res = await fetch("/api/v1/documents", {
            method: "POST",
            credentials: "include",
            headers: csrf ? { "X-CSRF-Token": csrf } : {},
            body: form,
          });
          const body = (await res.json()) as { duplicate?: boolean; status?: string; detail?: string };
          if (res.ok) {
            notices.push({
              name: file.name,
              ok: true,
              msg: body.duplicate ? "Duplicate — linked to existing document." : `Uploaded (${body.status ?? "QUEUED"}).`,
            });
          } else {
            notices.push({ name: file.name, ok: false, msg: body.detail ?? `Upload failed (${res.status}).` });
          }
        } catch {
          notices.push({ name: file.name, ok: false, msg: "Network error during upload." });
        }
      }
    });

    await Promise.all(workers);
    setUploadNotices(notices);
    setUploading(false);
    if (fileInputRef.current) fileInputRef.current.value = "";
    void queryClient.invalidateQueries({ queryKey: ["documents"] });
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Documents</h1>
          <p className="text-sm text-slate-600">Upload GST invoices and track live review status.</p>
        </div>

        {canUpload && (
          <div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.jpg,.jpeg,.png"
              multiple
              className="hidden"
              onChange={(e) => void uploadFiles(e.target.files)}
            />
            <button
              type="button"
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
              className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {uploading ? "Uploading..." : "Upload invoices"}
            </button>
          </div>
        )}
      </div>

      {uploadNotices.length > 0 && (
        <div className="space-y-1.5">
          {uploadNotices.map((n, i) => (
            <StatusBanner key={`${n.name}-${i}`} tone={n.ok ? "success" : "error"} message={`${n.name}: ${n.msg}`} />
          ))}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <input
          type="search"
          placeholder="Search file, supplier, GSTIN, invoice #"
          value={searchQuery}
          onChange={(e) => {
            const next = new URLSearchParams(searchParams);
            if (e.target.value) next.set("q", e.target.value);
            else next.delete("q");
            setSearchParams(next);
          }}
          className="w-72 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
        />
        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => {
            const next = new URLSearchParams(searchParams);
            if (e.target.value) next.set("status", e.target.value);
            else next.delete("status");
            setSearchParams(next);
          }}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
        >
          <option value="">All statuses</option>
          {(["UPLOADED", "QUEUED", "PROCESSING", "READY", "NEEDS_REVIEW", "APPROVED", "REJECTED", "FAILED"] as const).map(
            (s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ),
          )}
        </select>
      </div>

      <section className="rounded-lg border border-slate-200 bg-white">
        {docsQuery.isLoading ? (
          <div className="p-8 text-center text-sm text-slate-500">Loading documents...</div>
        ) : docsQuery.isError ? (
          <div className="p-6">
            <StatusBanner tone="error" message={docsQuery.error.message} />
          </div>
        ) : !docsQuery.data || docsQuery.data.items.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No documents yet. Upload PDF, JPG, or PNG invoices (up to 10 MB, 5 pages).
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">File</th>
                  <th className="px-4 py-3">Supplier</th>
                  <th className="px-4 py-3">Invoice #</th>
                  <th className="px-4 py-3 text-right">Total (INR)</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Date</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {docsQuery.data.items.map((doc) => (
                  <tr key={doc.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-medium">
                      <Link to={`/documents/${doc.id}`} className="text-slate-900 hover:underline">
                        {doc.original_name}
                      </Link>
                    </td>
                    <td className="px-4 py-3 text-slate-600">{doc.supplier_name ?? "—"}</td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600">{doc.invoice_number ?? "—"}</td>
                    <td className="px-4 py-3 text-right font-mono text-slate-800">{doc.grand_total ?? "—"}</td>
                    <td className="px-4 py-3">
                      <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_BADGE[doc.status]}`}>
                        {doc.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">{doc.invoice_date ?? doc.created_at.slice(0, 10)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
