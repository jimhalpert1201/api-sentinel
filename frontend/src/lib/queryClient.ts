import { QueryClient } from '@tanstack/react-query';

export const queryKeys = {
  monitors: {
    all: ['monitors'] as const,
    list: (skip = 0, limit = 100) => ['monitors', 'list', { skip, limit }] as const,
    detail: (id: string) => ['monitors', 'detail', id] as const,
    metrics: (id: string, window: '24h' | '7d' | '30d') =>
      ['monitors', 'metrics', id, window] as const,
    checks: (id: string, page: number, statusFilter: string) =>
      ['monitors', 'checks', id, { page, statusFilter }] as const,
  },
  incidents: {
    all: ['incidents'] as const,
    list: (params?: { monitor_id?: string; limit?: number }) =>
      ['incidents', 'list', params ?? {}] as const,
  },
} as const;

export function createQueryClient(retry: boolean | number = 2): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 10_000,
        gcTime: 5 * 60_000,
        retry,
        refetchOnWindowFocus: true,
        refetchOnReconnect: true,
      },
    },
  });
}

export const queryClient = createQueryClient();
