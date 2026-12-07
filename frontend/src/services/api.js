/**
 * Thin fetch wrapper around the backend's /api/metrics and /api/logs
 * endpoints (milestone 5). No mock data anywhere in this file -- every
 * function here either returns real data from the real backend, or
 * throws, so the UI can show an honest error/empty state.
 */

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

async function getJson(path) {
  const response = await fetch(`${API_BASE}${path}`);
  if (!response.ok) {
    throw new Error(`Request to ${path} failed with status ${response.status}`);
  }
  return response.json();
}

export function fetchMetrics() {
  return getJson("/api/metrics");
}

export function fetchLogs({ limit = 200, offset = 0, sessionId, cacheStatus, statusCode } = {}) {
  const params = new URLSearchParams();
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  if (sessionId) params.set("session_id", sessionId);
  if (cacheStatus) params.set("cache_status", cacheStatus);
  if (statusCode) params.set("status_code", String(statusCode));
  return getJson(`/api/logs?${params.toString()}`);
}

export function fetchHealth() {
  return getJson("/health");
}