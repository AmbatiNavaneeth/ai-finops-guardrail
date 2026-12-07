import { AlertTriangle, Inbox, Loader2 } from "lucide-react";

export function LoadingState() {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-24 text-slate-400">
      <Loader2 className="h-8 w-8 animate-spin" />
      <p className="text-sm">Loading dashboard data…</p>
    </div>
  );
}

export function ErrorState({ message, onRetry }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-24 text-center">
      <AlertTriangle className="h-8 w-8 text-amber-400" />
      <p className="text-sm text-slate-300">
        Couldn't reach the backend API.
      </p>
      <p className="max-w-md text-xs text-slate-500">{message}</p>
      <p className="max-w-md text-xs text-slate-500">
        Make sure the server is running (<code className="rounded bg-slate-800 px-1">uvicorn app.main:app</code>) at the
        address this dashboard is configured to use.
      </p>
      {onRetry && (
        <button
          onClick={onRetry}
          className="mt-2 rounded-md bg-slate-800 px-4 py-2 text-sm text-slate-200 hover:bg-slate-700"
        >
          Try again
        </button>
      )}
    </div>
  );
}

export function EmptyState() {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-24 text-center text-slate-400">
      <Inbox className="h-8 w-8" />
      <p className="text-sm">No requests have been logged yet.</p>
      <p className="max-w-md text-xs text-slate-500">
        Send a request through the proxy (try one of the scripts in{" "}
        <code className="rounded bg-slate-800 px-1">dummy_agent/</code>) and this page will update automatically
        within a few seconds.
      </p>
    </div>
  );
}