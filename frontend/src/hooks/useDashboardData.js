import { useCallback, useEffect, useRef, useState } from "react";
import { fetchLogs, fetchMetrics } from "../services/api";

const POLL_INTERVAL_MS = 10_000; // refresh every 10 seconds
const LOGS_SAMPLE_LIMIT = 200; // max allowed by the backend's /api/logs endpoint

/**
 * Fetches /api/metrics and /api/logs together, polls on an interval, and
 * cleans the interval up on unmount (and whenever this hook re-runs) so
 * it never leaks a timer running after the page is gone.
 *
 * Deliberately simple: one hook, one loading/error/data state, used by
 * the whole dashboard page. No fake data is ever substituted here -- a
 * fetch failure surfaces as `error`, and the page is responsible for
 * showing that honestly.
 */
export function useDashboardData() {
  const [metrics, setMetrics] = useState(null);
  const [logs, setLogs] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const isFirstLoad = useRef(true);

  const load = useCallback(async () => {
    try {
      const [metricsData, logsData] = await Promise.all([
        fetchMetrics(),
        fetchLogs({ limit: LOGS_SAMPLE_LIMIT }),
      ]);
      setMetrics(metricsData);
      setLogs(logsData);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (isFirstLoad.current) {
        setLoading(false);
        isFirstLoad.current = false;
      }
    }
  }, []);

  useEffect(() => {
    load(); // fetch immediately on mount
    const intervalId = setInterval(load, POLL_INTERVAL_MS);
    return () => clearInterval(intervalId); // cleanup: no leaked timers
  }, [load]);

  return { metrics, logs, loading, error, refresh: load };
}