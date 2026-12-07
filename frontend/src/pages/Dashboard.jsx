import { Activity, RefreshCw } from "lucide-react";
import { useDashboardData } from "../hooks/useDashboardData";
import { KpiCards } from "../components/KpiCards";
import {
  CachePerformanceChart,
  CostComparisonChart,
  ModelDistributionChart,
  RequestVolumeChart,
} from "../components/Charts";
import { LogsTable } from "../components/LogsTable";
import { EmptyState, ErrorState, LoadingState } from "../components/StatusStates";

export function Dashboard() {
  const { metrics, logs, loading, error, refresh } = useDashboardData();

  return (
    <div className="min-h-screen bg-[#0b0f14] text-slate-100">
      <header className="border-b border-slate-800 bg-slate-950/60 px-4 py-4 sm:px-6">
        <div className="mx-auto flex max-w-7xl items-center justify-between">
          <div className="flex items-center gap-2">
            <Activity className="h-5 w-5 text-sky-400" />
            <h1 className="text-sm font-semibold sm:text-base">AI FinOps &amp; Agent Guardrail Proxy</h1>
          </div>
          <button
            onClick={refresh}
            className="flex items-center gap-1.5 rounded-md border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {loading && <LoadingState />}

        {!loading && error && <ErrorState message={error} onRetry={refresh} />}

        {!loading && !error && metrics?.total_requests === 0 && <EmptyState />}

        {!loading && !error && metrics && metrics.total_requests > 0 && (
          <div className="flex flex-col gap-6">
            <KpiCards metrics={metrics} />

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <RequestVolumeChart logItems={logs?.items ?? []} />
              <CostComparisonChart metrics={metrics} />
              <ModelDistributionChart logItems={logs?.items ?? []} />
              <CachePerformanceChart metrics={metrics} />
            </div>

            <LogsTable items={logs?.items ?? []} />
          </div>
        )}
      </main>

      <footer className="px-4 pb-6 text-center text-xs text-slate-600 sm:px-6">
        Auto-refreshes every 10 seconds. Charts are built from the most recent log sample, not full history.
      </footer>
    </div>
  );
}