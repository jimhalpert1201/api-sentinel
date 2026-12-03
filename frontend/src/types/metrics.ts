export interface MetricSummary {
  total_checks: number;
  successful_checks: number;
  failed_checks: number;
  uptime_percentage: number;
  avg_response_time_ms: number | null;
  p50_response_time_ms: number | null;
  p95_response_time_ms: number | null;
  p99_response_time_ms: number | null;
}

export interface TimeSeriesPoint {
  bucket_start: string;
  bucket_end: string;
  total_checks: number;
  uptime_percentage: number | null;
  avg_response_time_ms: number | null;
}

export interface MonitorMetricsResponse {
  monitor_id: string;
  window: string;
  summary: MetricSummary;
  series: TimeSeriesPoint[];
}

