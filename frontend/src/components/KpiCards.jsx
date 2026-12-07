import { DollarSign, Gauge, Layers, ShieldAlert, Zap } from "lucide-react";

function KpiCard({ icon: Icon, label, value, sublabel, accent }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium uppercase tracking-wide text-slate-400">{label}</span>
        <Icon className={`h-4 w-4 ${accent}`} />
      </div>
      <div className="mt-2 text-2xl font-semibold text-slate-100">{value}</div>
      {sublabel && <div className="mt-1 text-xs text-slate-500">{sublabel}</div>}
    </div>
  );
}

function formatDollars(amount) {
  if (amount == null) return "$0.00";
  // Small per-request costs round to $0.00 at 2 decimals; show more
  // precision when the total is itself small, so savings don't silently
  // disappear as "$0.00" even though real (tiny) savings occurred.
  const decimals = amount < 1 ? 6 : 2;
  return `$${amount.toFixed(decimals)}`;
}

function formatTokens(count) {
  if (count == null) return "0";
  if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(2)}M`;
  if (count >= 1_000) return `${(count / 1_000).toFixed(1)}K`;
  return String(count);
}

export function KpiCards({ metrics }) {
  const cost = metrics?.cost ?? {};
  const cache = metrics?.cache ?? {};
  const guardrails = metrics?.guardrails ?? {};

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
      <KpiCard
        icon={DollarSign}
        label="Estimated Cost Saved"
        value={formatDollars(cost.estimated_savings)}
        sublabel={`of ${formatDollars(cost.estimated_baseline_cost)} baseline`}
        accent="text-emerald-400"
      />
      <KpiCard
        icon={Zap}
        label="Tokens Saved"
        value={formatTokens(cache.tokens_saved)}
        sublabel="served from cache, not re-generated"
        accent="text-amber-400"
      />
      <KpiCard
        icon={Gauge}
        label="Cache Hit Rate"
        value={`${Math.round((cache.hit_rate ?? 0) * 100)}%`}
        sublabel={`${cache.hits ?? 0} of ${cache.eligible_requests ?? 0} eligible requests`}
        accent="text-sky-400"
      />
      <KpiCard
        icon={Layers}
        label="Total Requests"
        value={metrics?.total_requests ?? 0}
        sublabel="recorded since the database was created"
        accent="text-indigo-400"
      />
      <KpiCard
        icon={ShieldAlert}
        label="Blocked Loops"
        value={guardrails.blocked_repeated_requests ?? 0}
        sublabel={`+ ${guardrails.blocked_over_budget_requests ?? 0} over budget`}
        accent="text-rose-400"
      />
    </div>
  );
}