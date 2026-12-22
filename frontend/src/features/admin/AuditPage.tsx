import { useQuery } from "@tanstack/react-query";

import { apiClient } from "../../api/client";
import { StatusBanner } from "../../components/StatusBanner";
import { formatApiError } from "../../lib/errors";

export function AuditPage() {
  const query = useQuery({
    queryKey: ["admin", "audit"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/audit", { params: { query: { limit: 50 } } });
      if (error || !data) throw new Error(formatApiError(error, "Unable to load audit log."));
      return data;
    },
  });

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Audit log</h1>
        <p className="text-sm text-slate-600">Immutable record of organisation and document changes.</p>
      </div>
      <section className="rounded-lg border border-slate-200 bg-white">
        {query.isLoading ? (
          <div className="p-6 text-sm text-slate-500">Loading audit events...</div>
        ) : query.isError ? (
          <div className="p-6"><StatusBanner tone="error" message={query.error.message} /></div>
        ) : !query.data || query.data.items.length === 0 ? (
          <div className="p-6 text-sm text-slate-500">No audit events recorded yet.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Time (UTC)</th>
                  <th className="px-4 py-3">Action</th>
                  <th className="px-4 py-3">Entity</th>
                  <th className="px-4 py-3">Changes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {query.data.items.map((ev) => (
                  <tr key={ev.id}>
                    <td className="px-4 py-2.5 text-slate-500">{ev.created_at}</td>
                    <td className="px-4 py-2.5 font-mono font-medium text-slate-900">{ev.action}</td>
                    <td className="px-4 py-2.5 font-mono text-slate-600">{ev.entity_type}</td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-slate-600">{JSON.stringify(ev.changes)}</td>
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
