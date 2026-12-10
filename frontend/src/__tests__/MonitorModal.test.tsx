import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MonitorModal } from '../components/MonitorModal';
import { monitorsApi } from '../api/monitors';

vi.mock('../api/monitors', () => ({
  monitorsApi: {
    createMonitor: vi.fn(),
    updateMonitor: vi.fn(),
  },
}));

describe('MonitorModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders via portal into document.body without dark backdrop shade and submits http_method', async () => {
    vi.mocked(monitorsApi.createMonitor).mockResolvedValue({
      id: 'mon-1',
      name: 'Orders API',
      url: 'https://api.example.com/orders',
      http_method: 'POST',
      interval_seconds: 60,
      timeout_seconds: 5,
      expected_status_code: 201,
      is_active: true,
      webhook_url: null,
      user_id: 'user-1',
      created_at: '2026-12-03T10:00:00Z',
      updated_at: '2026-12-03T10:00:00Z',
    });

    const onClose = vi.fn();
    const onSuccess = vi.fn();

    const { container } = render(
      <div className="space-y-8">
        <MonitorModal isOpen={true} onClose={onClose} onSuccess={onSuccess} />
      </div>
    );

    // Modal is portaled to document.body rather than trapped inside space-y-8 wrapper
    expect(container.querySelector('[role="dialog"]')).toBeNull();
    const dialog = document.body.querySelector('[role="dialog"]');
    expect(dialog).not.toBeNull();
    expect(dialog?.className).not.toContain('bg-black');

    fireEvent.change(screen.getByPlaceholderText('e.g. Production Auth Gateway'), {
      target: { value: 'Orders API' },
    });
    fireEvent.change(screen.getByPlaceholderText('https://api.example.com/health'), {
      target: { value: 'https://api.example.com/orders' },
    });

    const methodSelect = dialog!.querySelector('select') as HTMLSelectElement;
    fireEvent.change(methodSelect, { target: { value: 'POST' } });

    fireEvent.click(screen.getByRole('button', { name: /continue/i }));
    fireEvent.click(screen.getByRole('button', { name: /continue/i }));
    fireEvent.click(screen.getByRole('button', { name: /deploy monitor/i }));

    await waitFor(() => {
      expect(monitorsApi.createMonitor).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Orders API',
          url: 'https://api.example.com/orders',
          http_method: 'POST',
        })
      );
    });
    expect(onSuccess).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
