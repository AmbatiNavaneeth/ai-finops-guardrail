import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const PIE_COLORS = ["#38bdf8", "#818cf8", "#34d399", "#fbbf24", "#fb7185", "#a78bfa"];

function ChartCard({ title, subtitle, children }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 shadow-sm">
      <h3 className="text-sm font-medium text-slate-200">{title}</h3>
      {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
      <div className="mt-4 h-64">{children}</div>
    </div>
  );
}

/**
 * Buckets the given log entries by calendar day (using the first 10
 * characters of the ISO timestamp -- "YYYY-MM-DD" -- rather than parsing
 * a JS Date, which sidesteps timezone ambiguity entirely for this simple
 * day-level grouping).
 *
 * NOTE: this is built from the most recently fetched log SAMPLE (see
 * services/api.js), not a dedicated time-series backend endpoint -- real
 * data, but scoped to recent activity rather than full history.
 */
function bucketByDay(logItems) {
  const counts = {};
  for (const item of logItems) {
    const day = (item.timestamp || "").slice(0, 10) || "unknown";
    counts[day] = (counts[day] || 0) + 1;
  }
  return Object.entries(counts)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([day, count]) => ({ day, count }));
}

export function RequestVolumeChart({ logItems }) {
  const data = bucketByDay(logItems);
  return (
    <ChartCard title="Request Volume" subtitle="requests per day, from the most recent log sample">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
          <XAxis dataKey="day" tick={{ fontSize: 11, fill: "#94a3b8" }} />
          <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "#94a3b8" }} />
          <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #1e293b", fontSize: 12 }} />
          <Bar dataKey="count" name="Requests" fill="#38bdf8" radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

export function CostComparisonChart({ metrics }) {
  const cost = metrics?.cost ?? {};
  const data = [
    { name: "Baseline (without optimizations)", value: cost.estimated_baseline_cost ?? 0 },
    { name: "Actual (with caching + routing)", value: cost.estimated_provider_cost ?? 0 },
  ];
  return (
    <ChartCard title="Cost Comparison" subtitle="what you'd have paid vs. what you actually paid">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ left: 24 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
          <XAxis type="number" tick={{ fontSize: 11, fill: "#94a3b8" }} />
          <YAxis
            type="category"
            dataKey="name"
            width={160}
            tick={{ fontSize: 11, fill: "#94a3b8" }}
          />
          <Tooltip
            formatter={(value) => `$${Number(value).toFixed(6)}`}
            contentStyle={{ background: "#0f172a", border: "1px solid #1e293b", fontSize: 12 }}
          />
          <Bar dataKey="value" name="Estimated cost" fill="#34d399" radius={[0, 4, 4, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

export function ModelDistributionChart({ logItems }) {
  const counts = {};
  for (const item of logItems) {
    const model = item.routed_model || "unknown";
    counts[model] = (counts[model] || 0) + 1;
  }
  const data = Object.entries(counts).map(([name, value]) => ({ name, value }));

  return (
    <ChartCard title="Model Distribution" subtitle="which model actually handled each request">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={data} dataKey="value" nameKey="name" innerRadius={50} outerRadius={80} paddingAngle={2}>
            {data.map((entry, index) => (
              <Cell key={entry.name} fill={PIE_COLORS[index % PIE_COLORS.length]} />
            ))}
          </Pie>
          <Legend wrapperStyle={{ fontSize: 11, color: "#94a3b8" }} />
          <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #1e293b", fontSize: 12 }} />
        </PieChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

export function CachePerformanceChart({ metrics }) {
  const cache = metrics?.cache ?? {};
  const hits = cache.hits ?? 0;
  const misses = Math.max((cache.eligible_requests ?? 0) - hits, 0);
  const data = [
    { name: "Cache hits", value: hits },
    { name: "Cache misses", value: misses },
  ];

  return (
    <ChartCard title="Cache Performance" subtitle="of requests eligible for caching">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={data} dataKey="value" nameKey="name" innerRadius={50} outerRadius={80} paddingAngle={2}>
            <Cell fill="#34d399" />
            <Cell fill="#475569" />
          </Pie>
          <Legend wrapperStyle={{ fontSize: 11, color: "#94a3b8" }} />
          <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #1e293b", fontSize: 12 }} />
        </PieChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}