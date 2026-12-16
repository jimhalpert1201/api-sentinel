import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  FC,
  ReactNode,
} from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useAuth } from './AuthContext';
import { queryKeys } from '../lib/queryClient';

export type PollingIntervalMs = 0 | 10000 | 15000 | 30000;
export type ConnectionState = 'live' | 'polling' | 'reconnecting' | 'stale' | 'paused';

export const POLL_INTERVAL_OPTIONS: ReadonlyArray<{
  value: PollingIntervalMs;
  label: string;
}> = [
  { value: 10000, label: '10s' },
  { value: 15000, label: '15s' },
  { value: 30000, label: '30s' },
  { value: 0, label: 'Paused' },
];

const POLL_STORAGE_KEY = 'api_sentinel_poll_interval_ms';

function readInitialPollingInterval(): PollingIntervalMs {
  try {
    const raw = localStorage.getItem(POLL_STORAGE_KEY);
    if (raw === '0' || raw === '10000' || raw === '15000' || raw === '30000') {
      return Number(raw) as PollingIntervalMs;
    }
  } catch {
    // ignore storage access issues
  }
  return 15000;
}

interface TelemetryContextType {
  pollingIntervalMs: PollingIntervalMs;
  setPollingIntervalMs: (interval: PollingIntervalMs) => void;
  connectionState: ConnectionState;
  lastSyncedAt: Date | null;
  isStale: boolean;
  isBrowserOnline: boolean;
  reconnectAttempts: number;
  markSynced: (timestampMs?: number) => void;
  markSyncError: () => void;
  refreshNow: () => Promise<void>;
}

const TelemetryContext = createContext<TelemetryContextType | undefined>(undefined);

interface TelemetryProviderProps {
  children: ReactNode;
  enableSse?: boolean;
}

export const TelemetryProvider: FC<TelemetryProviderProps> = ({
  children,
  enableSse = true,
}) => {
  const { isAuthenticated } = useAuth();
  const qc = useQueryClient();

  const [pollingIntervalMs, setPollingIntervalMsState] = useState<PollingIntervalMs>(
    readInitialPollingInterval
  );
  const [lastSyncedAtMs, setLastSyncedAtMs] = useState<number | null>(null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [isBrowserOnline, setIsBrowserOnline] = useState<boolean>(() =>
    typeof navigator !== 'undefined' ? navigator.onLine : true
  );
  const [sseConnected, setSseConnected] = useState(false);
  const [sseReconnecting, setSseReconnecting] = useState(false);
  const [hasSyncError, setHasSyncError] = useState(false);
  const [reconnectAttempts, setReconnectAttempts] = useState(0);

  const reconnectTimerRef = useRef<number | null>(null);

  const setPollingIntervalMs = useCallback((interval: PollingIntervalMs) => {
    setPollingIntervalMsState(interval);
    try {
      localStorage.setItem(POLL_STORAGE_KEY, String(interval));
    } catch {
      // ignore storage errors
    }
  }, []);

  const markSynced = useCallback((timestampMs?: number) => {
    const ts = timestampMs ?? Date.now();
    setLastSyncedAtMs((prev) => (prev === null || ts >= prev ? ts : prev));
    setNowMs(Date.now());
    setHasSyncError(false);
  }, []);

  const markSyncError = useCallback(() => {
    setHasSyncError(true);
  }, []);

  const refreshNow = useCallback(async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: queryKeys.monitors.all }),
      qc.invalidateQueries({ queryKey: queryKeys.incidents.all }),
    ]);
    markSynced(Date.now());
  }, [qc, markSynced]);

  // Periodic clock tick for "Last updated Xs ago" and staleness detection
  useEffect(() => {
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 5000);
    return () => window.clearInterval(timer);
  }, []);

  // Browser online/offline tracking with immediate catch-up invalidation on reconnect
  useEffect(() => {
    const handleOnline = () => {
      setIsBrowserOnline(true);
      setHasSyncError(false);
      void qc.invalidateQueries({ queryKey: queryKeys.monitors.all });
      void qc.invalidateQueries({ queryKey: queryKeys.incidents.all });
    };
    const handleOffline = () => {
      setIsBrowserOnline(false);
      setSseConnected(false);
    };

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);
    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, [qc]);

  // Authenticated SSE stream subscription with exponential-backoff reconnect
  useEffect(() => {
    if (!enableSse || !isAuthenticated || !isBrowserOnline || pollingIntervalMs === 0) {
      setSseConnected(false);
      setSseReconnecting(false);
      return;
    }

    let cancelled = false;
    let currentController: AbortController | null = null;
    let attempt = 0;

    const parseSseBlock = (block: string) => {
      const lines = block.split(/\r?\n/);
      let eventName = 'message';
      for (const line of lines) {
        if (line.startsWith('event:')) {
          eventName = line.slice(6).trim();
        }
      }
      if (eventName === 'connected') {
        setSseConnected(true);
        setSseReconnecting(false);
        setReconnectAttempts(0);
        attempt = 0;
        markSynced(Date.now());
      } else if (eventName === 'telemetry_update') {
        markSynced(Date.now());
        void qc.invalidateQueries({ queryKey: queryKeys.monitors.all });
        void qc.invalidateQueries({ queryKey: queryKeys.incidents.all });
      }
    };

    const scheduleReconnect = () => {
      if (cancelled) return;
      attempt += 1;
      setReconnectAttempts(attempt);
      setSseConnected(false);
      setSseReconnecting(true);
      const delayMs = Math.min(30_000, 2000 * Math.pow(2, attempt - 1));
      reconnectTimerRef.current = window.setTimeout(() => {
        void connectStream();
      }, delayMs);
    };

    const connectStream = async () => {
      if (cancelled) return;
      const token = localStorage.getItem('access_token');
      if (!token) return;

      currentController = new AbortController();
      try {
        const resp = await fetch('/api/v1/stream/events', {
          method: 'GET',
          headers: {
            Authorization: `Bearer ${token}`,
            Accept: 'text/event-stream',
          },
          signal: currentController.signal,
        });

        if (!resp.ok || !resp.body) {
          scheduleReconnect();
          return;
        }

        setSseConnected(true);
        setSseReconnecting(false);
        setReconnectAttempts(0);
        attempt = 0;

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (!cancelled) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split(/\r?\n\r?\n/);
          buffer = frames.pop() ?? '';
          for (const frame of frames) {
            if (frame.trim() && !frame.trim().startsWith(':')) {
              parseSseBlock(frame);
            }
          }
        }

        if (!cancelled) {
          scheduleReconnect();
        }
      } catch (err) {
        if (!cancelled && !(err instanceof DOMException && err.name === 'AbortError')) {
          scheduleReconnect();
        }
      }
    };

    void connectStream();

    return () => {
      cancelled = true;
      currentController?.abort();
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
    };
  }, [enableSse, isAuthenticated, isBrowserOnline, pollingIntervalMs, qc, markSynced]);

  const staleThresholdMs =
    pollingIntervalMs > 0 ? Math.max(45_000, pollingIntervalMs * 2.5) : 120_000;

  const isStale = useMemo(() => {
    if (!isBrowserOnline || hasSyncError) return true;
    if (sseConnected) return false;
    if (lastSyncedAtMs === null) return false;
    return nowMs - lastSyncedAtMs > staleThresholdMs;
  }, [isBrowserOnline, hasSyncError, sseConnected, lastSyncedAtMs, nowMs, staleThresholdMs]);

  const connectionState: ConnectionState = useMemo(() => {
    if (!isBrowserOnline || isStale) return 'stale';
    if (pollingIntervalMs === 0) return 'paused';
    if (sseConnected) return 'live';
    if (sseReconnecting) return 'reconnecting';
    return 'polling';
  }, [isBrowserOnline, isStale, pollingIntervalMs, sseConnected, sseReconnecting]);

  const lastSyncedAt = useMemo(
    () => (lastSyncedAtMs !== null ? new Date(lastSyncedAtMs) : null),
    [lastSyncedAtMs]
  );

  return (
    <TelemetryContext.Provider
      value={{
        pollingIntervalMs,
        setPollingIntervalMs,
        connectionState,
        lastSyncedAt,
        isStale,
        isBrowserOnline,
        reconnectAttempts,
        markSynced,
        markSyncError,
        refreshNow,
      }}
    >
      {children}
    </TelemetryContext.Provider>
  );
};

export const useTelemetry = (): TelemetryContextType => {
  const ctx = useContext(TelemetryContext);
  if (!ctx) {
    throw new Error('useTelemetry must be used within a TelemetryProvider');
  }
  return ctx;
};
