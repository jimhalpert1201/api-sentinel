import { useState, FC } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  useMonitorQuery,
  useMonitorMetricsQuery,
  useMonitorChecksQuery,
  useIncidentsQuery,
  useTriggerCheckMutation,
  useDeleteMonitorMutation,
} from '../hooks/useTelemetryQueries';
import { queryKeys } from '../lib/queryClient';
import { incidentsApi } from '../api/incidents';
import { LatencyChart } from '../components/LatencyChart';
import { CheckHistoryTable } from '../components/CheckHistoryTable';
import { MonitorModal } from '../components/MonitorModal';
import {
  ArrowLeft,
  Activity,
  Edit2,
  Trash2,
  ExternalLink,
  Loader2,
  Clock,
  BellRing,
  CheckCircle,
  AlertOctagon,
  Percent,
  Timer,
  Zap,
} from 'lucide-react';

export const MonitorDetailPage: FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();

  const [metricWindow, setMetricWindow] = useState<'24h' | '7d' | '30d'>('24h');
  const [currentPage, setCurrentPage] = useState(1);
  const [checkStatusFilter, setCheckStatusFilter] = useState('all');
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);

  const { data: monitor = null, isLoading: isMonitorLoading } = useMonitorQuery(id);
  const { data: monitorIncidents = [] } = useIncidentsQuery(
    id ? { monitor_id: id, limit: 10 } : undefined
  );
  const activeIncident = monitorIncidents.find((inc) => inc.status !== 'resolved') || null;

  const { data: metricsData = null, isFetching: isMetricsLoading } = useMonitorMetricsQuery(
    id,
    metricWindow
  );
  const { data: checksData, isFetching: isChecksLoading } = useMonitorChecksQuery(
    id,
    currentPage,
    checkStatusFilter
  );

  const triggerCheckMutation = useTriggerCheckMutation();
  const deleteMonitorMutation = useDeleteMonitorMutation();

  const checks = checksData?.items ?? [];
  const totalChecks = checksData?.total ?? 0;
  const totalPages =
    checksData?.pages ?? Math.max(1, Math.ceil(totalChecks / (checksData?.page_size || 10)));
  const isLoading = isMonitorLoading;
  const isChecking = triggerCheckMutation.isPending;

  const handleWindowChange = (win: '24h' | '7d' | '30d') => {
    setMetricWindow(win);
  };

  const handlePageChange = (newPage: number) => {
    setCurrentPage(newPage);
  };

  const handleStatusFilterChange = (newFilter: string) => {
    setCheckStatusFilter(newFilter);
    setCurrentPage(1);
  };

  const handleTriggerCheck = async () => {
    if (!id) return;
    try {
      const res = await triggerCheckMutation.mutateAsync(id);
      if (res.is_successful) {
        toast.success('Probe succeeded', {
          description: `Status: ${res.status_code ?? 200} OK • Latency: ${
            res.response_time_ms != null ? `${Math.round(res.response_time_ms)}ms` : 'N/A'
          }`,
        });
      } else {
        let hasActive = false;
        try {
          const incs = await incidentsApi.listIncidents({ monitor_id: id });
          hasActive = incs.some((inc) => inc.monitor_id === id && inc.status !== 'resolved');
        } catch {
          // ignore
        }

        if (hasActive && !activeIncident) {
          toast.error(`🚨 Incident Triggered: ${monitor?.name || 'Monitor'} is DOWN`, {
            description: 'Consecutive failure threshold reached (N=3). Redirecting to Incidents...',
            action: {
              label: 'View Incidents →',
              onClick: () => navigate('/incidents'),
            },
            duration: 5000,
          });
          setTimeout(() => {
            navigate('/incidents');
          }, 1500);
        } else if (hasActive || isDown) {
          toast.error('Probe failed', {
            description: res.error_message || `HTTP ${res.status_code ?? 'Error'}`,
            action: {
              label: 'View Incident →',
              onClick: () => navigate('/incidents'),
            },
          });
        } else {
          toast.error('Probe failed', {
            description: res.error_message || `HTTP ${res.status_code ?? 'Error'}`,
          });
        }
      }
      await Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.monitors.detail(id) }),
        qc.invalidateQueries({ queryKey: queryKeys.monitors.metrics(id, metricWindow) }),
        qc.invalidateQueries({ queryKey: queryKeys.monitors.checks(id, currentPage, checkStatusFilter) }),
        qc.invalidateQueries({ queryKey: queryKeys.incidents.all }),
      ]);
    } catch (err: unknown) {
      console.error('Manual check failed:', err);
      toast.error('Failed to trigger probe');
    }
  };

  const handleDelete = async () => {
    if (!monitor) return;
    if (window.confirm(`Are you sure you want to permanently delete monitor "${monitor.name}"?`)) {
      try {
        await deleteMonitorMutation.mutateAsync(monitor.id);
        toast.success(`Monitor "${monitor.name}" deleted`);
        navigate('/', { replace: true });
      } catch (err) {
        console.error('Failed to delete monitor:', err);
        toast.error('Failed to delete monitor');
      }
    }
  };

  if (isLoading) {
    return (
      <div className="py-24 flex flex-col items-center justify-center text-slate-400 gap-3">
        <Loader2 className="w-8 h-8 animate-spin text-emerald-500" />
        <p className="text-sm font-medium">Loading monitor telemetry...</p>
      </div>
    );
  }

  if (!monitor) {
    return (
      <div className="py-20 text-center space-y-4">
        <p className="text-slate-400 text-sm">Monitor not found or you do not have permission.</p>
        <Link
          to="/"
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-slate-800 text-slate-200 text-xs font-semibold hover:bg-slate-700 transition-colors"
        >
          <ArrowLeft className="w-4 h-4" />
          <span>Back to Dashboard</span>
        </Link>
      </div>
    );
  }

  // Status derivation
  const isPaused = !monitor.is_active;
  const isDown = !isPaused && !!activeIncident;
  const isUp = !isPaused && !isDown;

  const summary = metricsData?.summary;

  return (
    <div className="space-y-8 animate-in fade-in duration-200">
      {/* Top Breadcrumb & Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <Link
          to="/"
          className="inline-flex items-center gap-2 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
        >
          <ArrowLeft className="w-4 h-4" />
          <span>Back to Dashboard</span>
        </Link>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleTriggerCheck}
            disabled={isChecking}
            className="btn-tactile flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-400 text-xs font-semibold disabled:opacity-50"
          >
            {isChecking ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Executing Check...</span>
              </>
            ) : (
              <>
                <Activity className="w-4 h-4" />
                <span>Check Now</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={() => setIsEditModalOpen(true)}
            aria-label="Edit monitor"
            title="Edit monitor"
            className="btn-tactile p-2 rounded-xl bg-slate-900 border border-white/[0.08] text-slate-400 hover:text-white hover:bg-slate-800"
          >
            <Edit2 className="w-4 h-4" />
          </button>

          <button
            type="button"
            onClick={handleDelete}
            aria-label="Delete monitor"
            title="Delete monitor"
            className="btn-tactile p-2 rounded-xl bg-slate-900 border border-white/[0.08] text-slate-400 hover:text-rose-400 hover:bg-rose-500/10"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Monitor Header Card */}
      <div className="surface-card rounded-2xl p-6 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-3 flex-wrap">
              <h1 className="text-xl sm:text-2xl font-bold text-white tracking-tight">
                {monitor.name}
              </h1>

              {isPaused && (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-slate-800 text-slate-400 border border-slate-700 font-mono">
                  <span className="w-2 h-2 rounded-full bg-slate-500" />
                  PAUSED
                </span>
              )}
              {isDown && (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-rose-500/10 text-rose-400 border border-rose-500/30 font-mono">
                  <span className="w-2 h-2 rounded-full bg-rose-500 animate-ping" />
                  DOWN
                </span>
              )}
              {isUp && (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/30 font-mono">
                  <span className="w-2 h-2 rounded-full bg-emerald-500" />
                  HEALTHY
                </span>
              )}

              <span className="px-2 py-0.5 rounded text-xs font-mono font-bold bg-slate-800 text-slate-300 border border-slate-700">
                {monitor.http_method}
              </span>
            </div>

            <div className="flex items-center gap-2 text-xs font-mono text-slate-400 pt-1">
              <span className="truncate max-w-xl">{monitor.url}</span>
              <a
                href={monitor.url}
                target="_blank"
                rel="noreferrer"
                className="text-slate-500 hover:text-slate-300 transition-colors"
              >
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            </div>
          </div>

          {/* Quick config badges */}
          <div className="flex items-center gap-3 text-xs flex-wrap font-mono">
            <div className="px-3 py-1.5 rounded-xl bg-[#080d19] border border-slate-800 flex items-center gap-1.5 text-slate-300">
              <Clock className="w-3.5 h-3.5 text-slate-500" />
              <span>Interval: {monitor.interval_seconds}s</span>
            </div>
            <div className="px-3 py-1.5 rounded-xl bg-[#080d19] border border-slate-800 flex items-center gap-1.5 text-slate-300">
              <Timer className="w-3.5 h-3.5 text-slate-500" />
              <span>Timeout: {monitor.timeout_seconds}s</span>
            </div>
            <div className="px-3 py-1.5 rounded-xl bg-[#080d19] border border-slate-800 flex items-center gap-1.5 text-slate-300">
              <CheckCircle className="w-3.5 h-3.5 text-emerald-400" />
              <span>Expects: {monitor.expected_status_code}</span>
            </div>
            {monitor.webhook_url && (
              <div
                title={monitor.webhook_url}
                className="px-3 py-1.5 rounded-xl bg-amber-500/10 border border-amber-500/20 flex items-center gap-1.5 text-amber-300"
              >
                <BellRing className="w-3.5 h-3.5" />
                <span className="truncate max-w-[140px]">Webhook Enabled</span>
              </div>
            )}
          </div>
        </div>

        {/* Down Banner if active incident */}
        {isDown && activeIncident && (
          <div className="p-4 rounded-xl bg-rose-500/15 border border-rose-500/30 text-rose-300 text-xs sm:text-sm flex flex-col sm:flex-row sm:items-center justify-between gap-3 shadow-md shadow-rose-950/40">
            <div className="flex items-start gap-3">
              <AlertOctagon className="w-5 h-5 flex-shrink-0 mt-0.5 text-rose-400 animate-pulse" />
              <div>
                <p className="font-semibold font-mono text-rose-200">Active Outage Incident</p>
                <p className="text-xs text-rose-300/80 mt-1">
                  Cause: {activeIncident.cause} (Triggered:{' '}
                  {new Date(activeIncident.started_at).toLocaleString()})
                </p>
              </div>
            </div>
            <Link
              to="/incidents"
              className="btn-tactile inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-rose-500/20 hover:bg-rose-500/30 border border-rose-500/40 text-rose-200 text-xs font-semibold self-start sm:self-auto shrink-0 transition-colors"
            >
              <span>View in Incidents</span>
              <span>&rarr;</span>
            </Link>
          </div>
        )}
      </div>

      {/* KPI Metric Summary Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Uptime % */}
        <div className="surface-card rounded-2xl p-5">
          <div className="flex items-center justify-between text-slate-400 mb-2 font-mono">
            <span className="text-[11px] font-semibold uppercase tracking-wider">Uptime ({metricWindow})</span>
            <Percent className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="text-3xl font-extrabold text-white tracking-tight tabular-nums">
            {summary?.uptime_percentage != null
              ? `${summary.uptime_percentage.toFixed(1)}%`
              : 'N/A'}
          </div>
          <p className="mt-1 text-xs text-slate-400 font-mono tabular-nums">
            {summary?.successful_checks ?? 0} pass / {summary?.total_checks ?? 0} total
          </p>
        </div>

        {/* Avg Latency */}
        <div className="surface-card rounded-2xl p-5">
          <div className="flex items-center justify-between text-slate-400 mb-2 font-mono">
            <span className="text-[11px] font-semibold uppercase tracking-wider">Avg Latency</span>
            <Zap className="w-4 h-4 text-amber-400" />
          </div>
          <div className="text-3xl font-extrabold text-white tracking-tight tabular-nums">
            {summary?.avg_response_time_ms != null
              ? `${Math.round(summary.avg_response_time_ms)} ms`
              : 'N/A'}
          </div>
          <p className="mt-1 text-xs text-slate-400 font-mono">Sliding window average</p>
        </div>

        {/* Percentiles (p50 / p95 / p99) */}
        <div className="surface-card rounded-2xl p-5">
          <div className="flex items-center justify-between text-slate-400 mb-2 font-mono">
            <span className="text-[11px] font-semibold uppercase tracking-wider">Percentiles</span>
            <Timer className="w-4 h-4 text-indigo-400" />
          </div>
          <div className="text-lg font-bold text-slate-200 space-y-0.5">
            <div className="flex justify-between text-xs">
              <span className="text-slate-400">p50:</span>
              <span className="font-mono tabular-nums">{summary?.p50_response_time_ms != null ? `${Math.round(summary.p50_response_time_ms)}ms` : '—'}</span>
            </div>
            <div className="flex justify-between text-xs">
              <span className="text-slate-400">p95:</span>
              <span className="font-mono tabular-nums">{summary?.p95_response_time_ms != null ? `${Math.round(summary.p95_response_time_ms)}ms` : '—'}</span>
            </div>
            <div className="flex justify-between text-xs">
              <span className="text-slate-400">p99:</span>
              <span className="font-mono tabular-nums">{summary?.p99_response_time_ms != null ? `${Math.round(summary.p99_response_time_ms)}ms` : '—'}</span>
            </div>
          </div>
        </div>

        {/* Failure Count */}
        <div className="surface-card rounded-2xl p-5">
          <div className="flex items-center justify-between text-slate-400 mb-2 font-mono">
            <span className="text-[11px] font-semibold uppercase tracking-wider">Failed Checks</span>
            <AlertOctagon className="w-4 h-4 text-rose-400" />
          </div>
          <div className="text-3xl font-extrabold text-rose-400 tracking-tight tabular-nums">
            {summary?.failed_checks ?? 0}
          </div>
          <p className="mt-1 text-xs text-slate-400 font-mono">Non-2xx or timeouts</p>
        </div>
      </div>

      {/* Latency Trends Area Chart */}
      <LatencyChart
        timeSeries={metricsData?.series || []}
        currentWindow={metricWindow}
        onWindowChange={handleWindowChange}
        isLoading={isMetricsLoading}
      />

      {/* Check History Execution Table */}
      <CheckHistoryTable
        checks={checks}
        total={totalChecks}
        page={currentPage}
        pages={totalPages}
        statusFilter={checkStatusFilter}
        onPageChange={handlePageChange}
        onStatusFilterChange={handleStatusFilterChange}
        isLoading={isChecksLoading}
      />

      {/* Edit Modal */}
      <MonitorModal
        isOpen={isEditModalOpen}
        onClose={() => setIsEditModalOpen(false)}
        onSuccess={() => void qc.invalidateQueries({ queryKey: queryKeys.monitors.all })}
        initialMonitor={monitor}
      />
    </div>
  );
};
