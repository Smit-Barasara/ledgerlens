import { useQuery } from "@tanstack/react-query";

import { apiClient } from "../../api/client";
import { StatusBanner } from "../../components/StatusBanner";
import { formatApiError } from "../../lib/errors";

export function DashboardPage() {
  const query = useQuery({
    queryKey: ["metrics", "summary"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/metrics/summary");
      if (error || !data) throw new Error(formatApiError(error, "Unable to load metrics."));
      return data;
    },
  });

  if (query.isLoading) return <div className="p-6 text-sm text-slate-500">Loading dashboard...</div>;
  if (query.isError || !query.data) return <StatusBanner tone="error" message={query.error?.message ?? "Failed to load metrics."} />;

  const m = query.data;
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <h1 className="text-2xl font-bold text-slate-900">Dashboard</h1>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-500">Total documents</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{m.total_documents}</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-500">Review rate</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{(m.review_rate * 100).toFixed(1)}%</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-500">p95 extraction latency</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{m.p95_latency_ms} ms</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="text-xs text-slate-500">Model cost (USD)</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">${Number(m.total_cost_usd).toFixed(4)}</div>
        </div>
      </div>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Top corrected fields</h2>
        {m.top_corrected_fields.length === 0 ? (
          <p className="mt-2 text-xs text-slate-500">No edits recorded yet.</p>
        ) : (
          <ul className="mt-3 space-y-1 text-sm">
            {m.top_corrected_fields.map((item) => (
              <li key={item.field} className="flex justify-between border-b border-slate-100 py-1">
                <span className="font-mono text-xs text-slate-700">{item.field}</span>
                <span className="font-semibold text-slate-900">{item.count}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
