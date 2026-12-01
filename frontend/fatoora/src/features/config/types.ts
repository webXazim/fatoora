export interface AppFeatures {
  zatca?: {
    enabled?: boolean;
    phase1_enabled?: boolean;
    phase2_enabled?: boolean;
    phase2_runtime_mode?: "development" | "production" | string;
    phase2_live_transport_allowed?: boolean;
    phase2_runtime_source?: string;
    phase2_runtime_control_id?: string;
  };
}
