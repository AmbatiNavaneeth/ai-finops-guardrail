import { useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";

const PAGE_SIZE = 10;

function CacheBadge({ status }) {
  const styles = {
    HIT: "bg-emerald-500/15 text-emerald-400",
    MISS: "bg-slate-700/50 text-slate-300",
    "n/a": "bg-slate-800 text-slate-500",
  };
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${styles[status] || styles["n/a"]}`}>
      {status}
    </span>
  );
}

function StatusBadge({ code }) {
  const color = code >= 500 ? "bg-rose-500/15 text-rose-400"
    : code >= 400 ? "bg-amber-500/15 text-amber-400"
    : "bg-emerald-500/15 text-emerald-400";
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${color}`}>{code}</span>;
}

/**
 * Paginates CLIENT-SIDE over the already-fetched log sample (see
 * useDashboardData), rather than making a new server request per page.
 * This keeps the table responsive without extra network calls, at the
 * cost of only being able to page through whatever was already fetched
 * (up to 200 of the most recent requests).
 */
export function LogsTable({ items }) {
  const [page, setPage] = useState(0);
  const totalPages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages - 1);
  const pageItems = items.slice(currentPage * PAGE_SIZE, currentPage * PAGE_SIZE + PAGE_SIZE);

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-medium text-slate-200">Request Log</h3>
        <div className="flex items-center gap-2 text-xs text-slate-400">
          <button
            onClick={() => setPage((p) => Math.max(0, p - 1))}
            disabled={currentPage === 0}
            className="rounded p-1 hover:bg-slate-800 disabled:opacity-30"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <span>
            Page {currentPage + 1} of {totalPages}
          </span>
          <button
            onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
            disabled={currentPage >= totalPages - 1}
            className="rounded p-1 hover:bg-slate-800 disabled:opacity-30"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-slate-800 text-slate-500">
              <th className="py-2 pr-4 font-medium">Time</th>
              <th className="py-2 pr-4 font-medium">Session</th>
              <th className="py-2 pr-4 font-medium">Status</th>
              <th className="py-2 pr-4 font-medium">Latency</th>
              <th className="py-2 pr-4 font-medium">Model</th>
              <th className="py-2 pr-4 font-medium">Cache</th>
              <th className="py-2 pr-4 font-medium">Tokens</th>
            </tr>
          </thead>
          <tbody>
            {pageItems.map((item) => (
              <tr key={item.id} className="border-b border-slate-900 text-slate-300">
                <td className="py-2 pr-4 whitespace-nowrap">
                  {item.timestamp ? item.timestamp.replace("T", " ").slice(0, 19) : "—"}
                </td>
                <td className="py-2 pr-4 max-w-[140px] truncate" title={item.session_id}>
                  {item.session_id}
                </td>
                <td className="py-2 pr-4">
                  <StatusBadge code={item.status_code} />
                </td>
                <td className="py-2 pr-4 whitespace-nowrap">
                  {item.latency_ms != null ? `${item.latency_ms.toFixed(0)} ms` : "—"}
                </td>
                <td className="py-2 pr-4 max-w-[160px] truncate" title={item.routed_model}>
                  {item.routed_model || "—"}
                </td>
                <td className="py-2 pr-4">
                  <CacheBadge status={item.cache_status} />
                </td>
                <td className="py-2 pr-4 whitespace-nowrap">{item.total_tokens}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}