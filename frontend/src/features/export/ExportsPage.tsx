import { useState } from "react";

import { StatusBanner } from "../../components/StatusBanner";

function readCsrfCookie(): string {
  const match = document.cookie.split(";").map((s) => s.trim()).find((s) => s.startsWith("ll_csrf="));
  return match ? decodeURIComponent(match.slice("ll_csrf=".length)) : "";
}

export function ExportsPage() {
  const [format, setFormat] = useState<"csv" | "xlsx">("csv");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [supplierGstin, setSupplierGstin] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; message: string } | null>(null);

  const handleExport = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await fetch("/api/v1/exports", {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          ...(readCsrfCookie() ? { "X-CSRF-Token": readCsrfCookie() } : {}),
        },
        body: JSON.stringify({
          format,
          date_from: dateFrom || null,
          date_to: dateTo || null,
          supplier_gstin: supplierGstin.trim() || null,
        }),
      });
      if (!res.ok) {
        const err = (await res.json()) as { detail?: string };
        setNotice({ tone: "error", message: err.detail ?? "Export failed." });
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ledgerlens_export.${format}`;
      a.click();
      URL.revokeObjectURL(url);
      const count = res.headers.get("X-Export-Row-Count") ?? "0";
      setNotice({ tone: "success", message: `Exported ${count} approved invoice(s).` });
    } catch {
      setNotice({ tone: "error", message: "Network error during export." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Exports</h1>
        <p className="text-sm text-slate-600">Download approved invoices as CSV or XLSX (max 5,000 rows).</p>
      </div>
      <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-6">
        {notice && <StatusBanner tone={notice.tone} message={notice.message} />}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="exp-from" className="block text-xs font-medium text-slate-700">Invoice date from</label>
            <input id="exp-from" type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm" />
          </div>
          <div>
            <label htmlFor="exp-to" className="block text-xs font-medium text-slate-700">Invoice date to</label>
            <input id="exp-to" type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm" />
          </div>
        </div>
        <div>
          <label htmlFor="exp-gstin" className="block text-xs font-medium text-slate-700">Supplier GSTIN (optional)</label>
          <input id="exp-gstin" type="text" value={supplierGstin} onChange={(e) => setSupplierGstin(e.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 font-mono text-sm uppercase" />
        </div>
        <div>
          <label htmlFor="exp-format" className="block text-xs font-medium text-slate-700">Format</label>
          <select id="exp-format" value={format} onChange={(e) => setFormat(e.target.value as "csv" | "xlsx")} className="mt-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm">
            <option value="csv">CSV</option>
            <option value="xlsx">XLSX</option>
          </select>
        </div>
        <button type="button" disabled={busy} onClick={() => void handleExport()} className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50">
          {busy ? "Generating..." : "Download export"}
        </button>
      </div>
    </div>
  );
}
