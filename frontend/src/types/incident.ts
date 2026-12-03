export type IncidentStatus = 'open' | 'acknowledged' | 'resolved';

export interface IncidentEvent {
  id: string;
  incident_id: string;
  event_type: string;
  description: string;
  created_at: string;
}

export interface IncidentResponse {
  id: string;
  monitor_id: string;
  status: IncidentStatus;
  cause: string;
  started_at: string;
  acknowledged_at?: string | null;
  resolved_at?: string | null;
  description?: string | null;
  events: IncidentEvent[];
}

