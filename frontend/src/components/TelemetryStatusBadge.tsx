import { FC, useEffect, useState } from 'react';
import { AlertTriangle, PauseCircle, Radio, RefreshCw, WifiOff } from 'lucide-react';
import {
  POLL_INTERVAL_OPTIONS,
  PollingIntervalMs,
  useTelemetry,
} from '../context/TelemetryContext';

function formatRelativeAge(lastSyncedAt: Date | null, nowMs: number): string {
  if (!lastSyncedAt) return 'Awaiting sync';
  const diffSec = Math.max(0, Math.floor((nowMs - lastSyncedAt.getTime()) / 1000));
  if (diffSec < 5) return 'Just now';
  if (diffSec < 60) return `${diffSec}s ago`;
  const mins = Math.floor(diffSec / 60);
  return `${mins}m ago`;
}

export const TelemetryStatusBadge: FC = () => {
  const {
    connectionState,
    pollingIntervalMs,
    setPollingIntervalMs,
    lastSyncedAt,
    isBrowserOnline,
    refreshNow,
  } = useTelemetry();

  const [nowMs, setNowMs] = useState(() => Date.now());
  const [isRefreshing, setIsRefreshing] = useState(false);

  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 5000);
    return () => window.clearInterval(id);
  }, []);

  const handleManualSync = async () => {
    setIsRefreshing(true);
    try {
      await refreshNow();
    } finally {
      setIsRefreshing(false);
    }
  };

  const badgeConfig = (() => {
    switch (connectionState) {
      case 'live':
        return {
          label: 'LIVE STREAM',
          classes: 'bg-emerald-500/10 border-emerald-500/20 text-emerald-400',
          icon: <Radio className="w-3.5 h-3.5 animate-pulse" />,
        };
      case 'polling':
        return {
          label: `POLLING ${pollingIntervalMs / 1000}s`,
          classes: 'bg-emerald-500/10 border-emerald-500/20 text-emerald-400',
          icon: <Radio className="w-3.5 h-3.5" />,
        };
      case 'reconnecting':
        return {
          label: 'RECONNECTING',
          classes: 'bg-amber-500/10 border-amber-500/30 text-amber-400',
          icon: <RefreshCw className="w-3.5 h-3.5 animate-spin" />,
        };
      case 'stale':
        return {
          label: isBrowserOnline ? 'STALE DATA' : 'OFFLINE',
          classes: 'bg-rose-500/10 border-rose-500/30 text-rose-400',
          icon: isBrowserOnline ? (
            <AlertTriangle className="w-3.5 h-3.5" />
          ) : (
            <WifiOff className="w-3.5 h-3.5" />
          ),
        };
      case 'paused':
        return {
          label: 'PAUSED',
          classes: 'bg-slate-800/80 border-slate-700 text-slate-300',
          icon: <PauseCircle className="w-3.5 h-3.5" />,
        };
    }
  })();

  const freshnessText = formatRelativeAge(lastSyncedAt, nowMs);

  return (
    <div className="hidden sm:flex items-center gap-2">
      <div
        data-testid="telemetry-status-pill"
        title={`Last updated: ${lastSyncedAt ? lastSyncedAt.toLocaleTimeString() : 'Never'} (${freshnessText})`}
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-mono font-medium transition-colors ${badgeConfig.classes}`}
      >
        {badgeConfig.icon}
        <span>{badgeConfig.label}</span>
        <span className="text-[10px] opacity-75 pl-1 border-l border-current/20 tabular-nums">
          {freshnessText}
        </span>
      </div>

      <select
        aria-label="Polling interval"
        value={pollingIntervalMs}
        onChange={(e) => setPollingIntervalMs(Number(e.target.value) as PollingIntervalMs)}
        className="px-2 py-1 rounded-lg bg-[#080d19] border border-slate-700/80 text-slate-300 text-[11px] font-mono focus:outline-none focus:border-emerald-500/50 cursor-pointer"
        title="Configure automatic dashboard refresh interval"
      >
        {POLL_INTERVAL_OPTIONS.map((opt) => (
          <option key={opt.value} value={opt.value}>
            {opt.label}
          </option>
        ))}
      </select>

      {(connectionState === 'stale' || connectionState === 'paused') && (
        <button
          type="button"
          onClick={handleManualSync}
          disabled={isRefreshing}
          aria-label="Sync now"
          title="Force immediate refresh"
          className="p-1.5 rounded-lg bg-slate-800/80 hover:bg-slate-700 text-slate-300 hover:text-white transition-colors disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${isRefreshing ? 'animate-spin text-emerald-400' : ''}`} />
        </button>
      )}
    </div>
  );
};
