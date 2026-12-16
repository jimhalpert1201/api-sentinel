import { useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { monitorsApi } from '../api/monitors';
import { incidentsApi } from '../api/incidents';
import { queryKeys } from '../lib/queryClient';
import { useTelemetry } from '../context/TelemetryContext';

function useSyncStatusObserver(dataUpdatedAt: number, isError: boolean) {
  const { markSynced, markSyncError } = useTelemetry();

  useEffect(() => {
    if (dataUpdatedAt > 0 && !isError) {
      markSynced(dataUpdatedAt);
    }
  }, [dataUpdatedAt, isError, markSynced]);

  useEffect(() => {
    if (isError) {
      markSyncError();
    }
  }, [isError, markSyncError]);
}

export function useMonitorsQuery(skip = 0, limit = 100) {
  const { pollingIntervalMs } = useTelemetry();
  const query = useQuery({
    queryKey: queryKeys.monitors.list(skip, limit),
    queryFn: () => monitorsApi.listMonitors(skip, limit),
    refetchInterval: pollingIntervalMs > 0 ? pollingIntervalMs : false,
    refetchIntervalInBackground: false,
  });
  useSyncStatusObserver(query.dataUpdatedAt, query.isError);
  return query;
}

export function useMonitorQuery(id: string | undefined) {
  const { pollingIntervalMs } = useTelemetry();
  const query = useQuery({
    queryKey: queryKeys.monitors.detail(id ?? ''),
    queryFn: () => monitorsApi.getMonitor(id!),
    enabled: Boolean(id),
    refetchInterval: pollingIntervalMs > 0 ? pollingIntervalMs : false,
    refetchIntervalInBackground: false,
  });
  useSyncStatusObserver(query.dataUpdatedAt, query.isError);
  return query;
}

export function useMonitorMetricsQuery(
  id: string | undefined,
  window: '24h' | '7d' | '30d'
) {
  const { pollingIntervalMs } = useTelemetry();
  const query = useQuery({
    queryKey: queryKeys.monitors.metrics(id ?? '', window),
    queryFn: () => monitorsApi.getMetrics(id!, window),
    enabled: Boolean(id),
    refetchInterval: pollingIntervalMs > 0 ? pollingIntervalMs : false,
    refetchIntervalInBackground: false,
  });
  useSyncStatusObserver(query.dataUpdatedAt, query.isError);
  return query;
}

export function useMonitorChecksQuery(
  id: string | undefined,
  page: number,
  statusFilter: string
) {
  const { pollingIntervalMs } = useTelemetry();
  const query = useQuery({
    queryKey: queryKeys.monitors.checks(id ?? '', page, statusFilter),
    queryFn: () => monitorsApi.getChecks(id!, page, 10, statusFilter),
    enabled: Boolean(id),
    refetchInterval: pollingIntervalMs > 0 ? pollingIntervalMs : false,
    refetchIntervalInBackground: false,
  });
  useSyncStatusObserver(query.dataUpdatedAt, query.isError);
  return query;
}

export function useIncidentsQuery(params?: { monitor_id?: string; limit?: number }) {
  const { pollingIntervalMs } = useTelemetry();
  const query = useQuery({
    queryKey: queryKeys.incidents.list(params),
    queryFn: () => incidentsApi.listIncidents(params),
    refetchInterval: pollingIntervalMs > 0 ? pollingIntervalMs : false,
    refetchIntervalInBackground: false,
  });
  useSyncStatusObserver(query.dataUpdatedAt, query.isError);
  return query;
}

export function useDeleteMonitorMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => monitorsApi.deleteMonitor(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.monitors.all });
      void qc.invalidateQueries({ queryKey: queryKeys.incidents.all });
    },
  });
}

export function useTriggerCheckMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => monitorsApi.triggerCheck(id),
    onSuccess: (_data, monitorId) => {
      void qc.invalidateQueries({ queryKey: queryKeys.monitors.detail(monitorId) });
      void qc.invalidateQueries({ queryKey: queryKeys.monitors.all });
      void qc.invalidateQueries({ queryKey: queryKeys.incidents.all });
    },
  });
}

export function useAcknowledgeIncidentMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, notes }: { id: string; notes?: string }) =>
      incidentsApi.acknowledgeIncident(id, notes),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.incidents.all });
      void qc.invalidateQueries({ queryKey: queryKeys.monitors.all });
    },
  });
}
