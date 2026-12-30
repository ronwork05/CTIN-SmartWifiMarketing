export interface AdminLocationScope {
  all: boolean;
  location_ids: string[];
}

export interface AdminSessionProfile {
  user_id: string;
  email: string;
  display_name: string;
  tenant_id: string;
  roles: string[];
  permissions: string[];
  location_scope: AdminLocationScope;
  mfa_required: boolean;
}

export interface LoginCredentials {
  email: string;
  passphrase: string;
}

export interface SwmErrorDetail {
  code: string;
  message: string;
  correlation_id?: string;
}

export interface SwmErrorEnvelope {
  error: SwmErrorDetail;
}

export interface HealthPayload {
  status: "ok";
  service: string;
  timestamp_utc: string;
}
