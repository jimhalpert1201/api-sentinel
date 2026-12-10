import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { LatencyChart } from '../components/LatencyChart';
import { TimeSeriesPoint } from '../types/metrics';

describe('LatencyChart', () => {
  it('auto-selects Uptime % when all recorded probes failed and allows toggling back to Latency', () => {
    const failedSeries: TimeSeriesPoint[] = [
      {
        bucket_start: '2026-12-03T14:00:00Z',
        bucket_end: '2026-12-03T15:00:00Z',
        total_checks: 4,
        uptime_percentage: 0,
        avg_response_time_ms: null,
      },
    ];

    render(
      <LatencyChart
        timeSeries={failedSeries}
        currentWindow="24h"
        onWindowChange={vi.fn()}
      />
    );

    expect(screen.getByText('Availability & Uptime Trends')).toBeInTheDocument();

    // User must be able to toggle manually back to LATENCY
    fireEvent.click(screen.getByRole('button', { name: 'LATENCY' }));
    expect(screen.getByText('Response Time & Latency Trends')).toBeInTheDocument();
    expect(
      screen.getByText('No check telemetry recorded for this time window.')
    ).toBeInTheDocument();
  });

  it('defaults to Latency view when successful latency metrics exist and switches windows', () => {
    const onWindowChange = vi.fn();
    const healthySeries: TimeSeriesPoint[] = [
      {
        bucket_start: '2026-12-03T14:00:00Z',
        bucket_end: '2026-12-03T15:00:00Z',
        total_checks: 3,
        uptime_percentage: 100,
        avg_response_time_ms: 145.5,
      },
    ];

    render(
      <LatencyChart
        timeSeries={healthySeries}
        currentWindow="24h"
        onWindowChange={onWindowChange}
      />
    );

    expect(screen.getByText('Response Time & Latency Trends')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '7D' }));
    expect(onWindowChange).toHaveBeenCalledWith('7d');

    fireEvent.click(screen.getByRole('button', { name: 'UPTIME %' }));
    expect(screen.getByText('Availability & Uptime Trends')).toBeInTheDocument();
  });
});
