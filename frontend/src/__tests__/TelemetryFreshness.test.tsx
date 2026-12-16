import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { TelemetryProvider } from '../context/TelemetryContext';
import { TelemetryStatusBadge } from '../components/TelemetryStatusBadge';
import { createQueryClient } from '../lib/queryClient';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 'u1', username: 'tester', email: 'tester@example.com', role: 'user' },
    isAuthenticated: true,
    isLoading: false,
    login: vi.fn(),
    register: vi.fn(),
    logout: vi.fn(),
    refreshUser: vi.fn(),
  }),
}));

describe('Dashboard Freshness & Reconnect Behaviour', () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('access_token', 'test-jwt-token');
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('allows changing polling interval presets and forces immediate sync when paused', async () => {
    const qc = createQueryClient(false);
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');

    render(
      <QueryClientProvider client={qc}>
        <TelemetryProvider enableSse={false}>
          <TelemetryStatusBadge />
        </TelemetryProvider>
      </QueryClientProvider>
    );

    const pill = screen.getByTestId('telemetry-status-pill');
    expect(pill).toHaveTextContent('POLLING 15s');

    const select = screen.getByLabelText('Polling interval');
    fireEvent.change(select, { target: { value: '10000' } });
    expect(pill).toHaveTextContent('POLLING 10s');
    expect(localStorage.getItem('api_sentinel_poll_interval_ms')).toBe('10000');

    fireEvent.change(select, { target: { value: '0' } });
    expect(pill).toHaveTextContent('PAUSED');

    const syncButton = screen.getByRole('button', { name: 'Sync now' });
    await act(async () => {
      fireEvent.click(syncButton);
    });

    expect(invalidateSpy).toHaveBeenCalled();
  });

  it('marks telemetry stale when browser goes offline and recovers on reconnect', async () => {
    const qc = createQueryClient(false);
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');

    render(
      <QueryClientProvider client={qc}>
        <TelemetryProvider enableSse={false}>
          <TelemetryStatusBadge />
        </TelemetryProvider>
      </QueryClientProvider>
    );

    const pill = screen.getByTestId('telemetry-status-pill');
    expect(pill).toHaveTextContent('POLLING 15s');

    act(() => {
      window.dispatchEvent(new Event('offline'));
    });
    expect(pill).toHaveTextContent('OFFLINE');

    act(() => {
      window.dispatchEvent(new Event('online'));
    });

    await waitFor(() => {
      expect(pill).toHaveTextContent('POLLING 15s');
    });
    expect(invalidateSpy).toHaveBeenCalled();
  });

  it('connects to SSE stream, invalidates cache on telemetry_update, and enters reconnecting on error', async () => {
    const qc = createQueryClient(false);
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');
    const encoder = new TextEncoder();

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          encoder.encode('event: connected\ndata: {"cursor":"init"}\n\n')
        );
        controller.enqueue(
          encoder.encode('event: telemetry_update\ndata: {"cursor":"next"}\n\n')
        );
        controller.close();
      },
    });

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        body: stream,
      })
    );

    render(
      <QueryClientProvider client={qc}>
        <TelemetryProvider enableSse={true}>
          <TelemetryStatusBadge />
        </TelemetryProvider>
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(invalidateSpy).toHaveBeenCalled();
    });

    // After stream closes unexpectedly, TelemetryProvider transitions to reconnecting
    await waitFor(() => {
      expect(screen.getByTestId('telemetry-status-pill')).toHaveTextContent('RECONNECTING');
    });
  });
});
