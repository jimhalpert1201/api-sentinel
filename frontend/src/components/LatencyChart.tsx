import { FC, useState, useEffect } from 'react';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from 'recharts';
import { TimeSeriesPoint } from '../types/metrics';

interface LatencyChartProps {
  timeSeries: TimeSeriesPoint[];
  currentWindow: '24h' | '7d' | '30d';
  onWindowChange: (window: '24h' | '7d' | '30d') => void;
  isLoading?: boolean;
}

export const LatencyChart: FC<LatencyChartProps> = ({
  timeSeries,
  currentWindow,
  onWindowChange,
  isLoading = false,
}) => {
  const [viewMode, setViewMode] = useState<'latency' | 'uptime'>('latency');
  const [hasUserToggled, setHasUserToggled] = useState(false);

  const formatXAxis = (tickItem: string) => {
    try {
      const date = new Date(tickItem);
      if (isNaN(date.getTime())) return tickItem;
      if (currentWindow === '24h') {
        return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
      }
      return date.toLocaleDateString([], { month: 'short', day: 'numeric' });
    } catch {
      return tickItem;
    }
  };

  const chartData = timeSeries.map((pt) => ({
    timestamp: pt.bucket_start,
    avgLatency: pt.avg_response_time_ms != null ? Number(pt.avg_response_time_ms.toFixed(2)) : null,
    uptime: pt.uptime_percentage != null ? Number(pt.uptime_percentage.toFixed(1)) : null,
    checks: pt.total_checks,
  }));

  const hasLatencyData = chartData.some((pt) => pt.avgLatency != null);
  const hasUptimeData = chartData.some((pt) => pt.uptime != null);

  // Auto-select Uptime % on initial load only if all recorded checks failed
  useEffect(() => {
    if (!hasUserToggled && !hasLatencyData && hasUptimeData) {
      setViewMode('uptime');
    }
  }, [hasUserToggled, hasLatencyData, hasUptimeData]);

  const hasData = viewMode === 'latency' ? hasLatencyData : hasUptimeData;
  const isUptime = viewMode === 'uptime';

  return (
    <div className="surface-card rounded-2xl p-6 space-y-4">
      {/* Top Header & Window Tabs */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-bold text-white tracking-tight uppercase font-mono">
            {isUptime ? 'Availability & Uptime Trends' : 'Response Time & Latency Trends'}
          </h3>
          <p className="text-xs text-slate-400">
            {isUptime
              ? !hasLatencyData && hasUptimeData
                ? 'Showing uptime % (no successful probes recorded for latency)'
                : 'Sliding window availability percentage (%)'
              : 'Sliding window average response time (ms)'}
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap self-start sm:self-auto">
          {/* Metric Mode Toggle */}
          <div className="flex items-center p-1 rounded-xl bg-[#080d19] border border-white/[0.08] text-xs font-mono font-medium">
            <button
              type="button"
              onClick={() => {
                setHasUserToggled(true);
                setViewMode('latency');
              }}
              className={`btn-tactile px-3 py-1.5 rounded-lg ${
                viewMode === 'latency'
                  ? 'bg-slate-800 text-emerald-400 font-semibold shadow-[inset_0_1px_0_0_rgba(255,255,255,0.08)]'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              LATENCY
            </button>
            <button
              type="button"
              onClick={() => {
                setHasUserToggled(true);
                setViewMode('uptime');
              }}
              className={`btn-tactile px-3 py-1.5 rounded-lg ${
                viewMode === 'uptime'
                  ? 'bg-slate-800 text-sky-400 font-semibold shadow-[inset_0_1px_0_0_rgba(255,255,255,0.08)]'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              UPTIME %
            </button>
          </div>

          {/* Window Tabs */}
          <div className="flex items-center p-1 rounded-xl bg-[#080d19] border border-white/[0.08] text-xs font-mono font-medium">
            {(['24h', '7d', '30d'] as const).map((window) => (
              <button
                key={window}
                type="button"
                onClick={() => onWindowChange(window)}
                className={`btn-tactile px-3 py-1.5 rounded-lg ${
                  currentWindow === window
                    ? 'bg-slate-800 text-emerald-400 font-semibold shadow-[inset_0_1px_0_0_rgba(255,255,255,0.08)]'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {window.toUpperCase()}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Chart Canvas */}
      <div className="h-72 w-full pt-4">
        {isLoading ? (
          <div className="h-full flex items-center justify-center text-slate-500 text-sm">
            Updating metrics graph...
          </div>
        ) : !hasData ? (
          <div className="h-full flex flex-col items-center justify-center text-slate-500 text-sm gap-2">
            <p>No check telemetry recorded for this time window.</p>
            <p className="text-xs text-slate-600">Perform manual or scheduled checks to populate charts.</p>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={chartData} margin={{ top: 10, right: 16, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="latencyGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#10b981" stopOpacity={0.4} />
                  <stop offset="95%" stopColor="#10b981" stopOpacity={0.0} />
                </linearGradient>
                <linearGradient id="uptimeGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#38bdf8" stopOpacity={0.35} />
                  <stop offset="95%" stopColor="#38bdf8" stopOpacity={0.0} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
              <XAxis
                dataKey="timestamp"
                tickFormatter={formatXAxis}
                stroke="#64748b"
                tick={{ fill: '#64748b', fontSize: 11 }}
                tickLine={false}
                axisLine={{ stroke: '#334155' }}
              />
              <YAxis
                width={58}
                stroke="#64748b"
                tick={{ fill: '#64748b', fontSize: 11 }}
                tickLine={false}
                axisLine={{ stroke: '#334155' }}
                domain={isUptime ? [0, 100] : ['auto', 'auto']}
                unit={isUptime ? '%' : 'ms'}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#090d16',
                  borderColor: '#1e293b',
                  borderRadius: '0.75rem',
                  fontSize: '0.75rem',
                  boxShadow: '0 10px 15px -3px rgba(0, 0, 0, 0.5)',
                }}
                labelStyle={{ color: '#94a3b8', marginBottom: '0.25rem' }}
                labelFormatter={(label) => {
                  try {
                    return new Date(label).toLocaleString();
                  } catch {
                    return String(label);
                  }
                }}
                formatter={(value: unknown) => [
                  value != null
                    ? isUptime
                      ? `${Number(value).toFixed(1)}%`
                      : `${Number(value).toFixed(2)} ms`
                    : 'No checks recorded',
                  isUptime ? 'Uptime' : 'Avg Latency',
                ]}
              />
              <Area
                type="monotone"
                dataKey={isUptime ? 'uptime' : 'avgLatency'}
                stroke={isUptime ? '#38bdf8' : '#10b981'}
                strokeWidth={2}
                dot={{
                  r: 4,
                  fill: isUptime ? '#38bdf8' : '#10b981',
                  stroke: '#090d16',
                  strokeWidth: 2,
                }}
                activeDot={{
                  r: 6,
                  fill: isUptime ? '#7dd3fc' : '#34d399',
                  stroke: '#090d16',
                  strokeWidth: 2,
                }}
                fillOpacity={1}
                fill={isUptime ? 'url(#uptimeGradient)' : 'url(#latencyGradient)'}
                connectNulls={true}
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  );
};

