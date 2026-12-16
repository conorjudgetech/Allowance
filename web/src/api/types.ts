import type {
  PublicKeyCredentialCreationOptionsJSON,
  PublicKeyCredentialRequestOptionsJSON,
} from '@simplewebauthn/browser'

export type Kind = 'server' | 'database' | 'gpu'
export type Outcome = 'ALLOW' | 'ASK' | 'DENY'
export type Status =
  'PENDING' | 'APPROVED' | 'CREATED' | 'RELEASED' | 'DECLINED' | 'EXPIRED' | 'CANCELLED' | 'DENIED' | 'FAILED'
export type ResourceStatus = 'CREATING' | 'RUNNING' | 'RELEASED' | 'FAILED'
export type ReasonCode =
  | 'FROZEN'
  | 'AGENT_PAUSED'
  | 'AGENT_EXPIRED'
  | 'CURRENCY'
  | 'BAD_AMOUNT'
  | 'KIND_NOT_ALLOWED'
  | 'OVER_PER_RESOURCE'
  | 'OVER_AGENT_LIMIT'
  | 'OVER_OWNER_CAP'
  | 'RATE_LIMIT'
  | 'LOOP'
  | 'ASK_ABOVE'
  | 'WITHIN_ALLOWANCE'
  | 'UNKNOWN_AGENT'
  | 'APPROVED_SMALLER'
  | 'CREATE_FAILED'

export interface Reason {
  code: ReasonCode
  message: string
}

export interface Rules {
  monthly_limit_cents: number
  per_resource_limit_cents: number
  ask_above_cents: number
  kinds: Kind[]
  lease_days: number
  max_per_hour: number
}

export interface Agent {
  id: string
  name: string
  paused: boolean
  paused_reason: string | null
  rules: Rules
  created_at: string
}

export interface Owner {
  id: string
  display_name: string
  frozen: boolean
  monthly_cap_cents: number
  credit_cents: number
  frozen_at?: string | null
}

export interface Size {
  kind: Kind
  size: string
  label: string
  specs: string
  monthly_cents: number
  per_day_cents: number
  hourly_micro: number
  price_source: 'azure' | 'approximate'
  price_checked_at: string | null
}

export interface Request {
  id: string
  agent_id: string
  agent_name: string
  kind: Kind
  size: string
  size_label: string
  region: string
  name: string
  monthly_cents: number
  reason: string
  outcome: Outcome
  status: Status
  reasons: Reason[]
  created_at: string
  expires_at: string | null
  decided_at: string | null
  resource_id: string | null
}

export interface Cheaper {
  size: string
  size_label: string
  monthly_cents: number
  per_day_cents: number
}

export interface Context {
  request: Request
  per_day_cents: number
  cheaper: Cheaper | null
  room_left_cents: number
  share_of_room_pct: number
  lease_days: number
  expires_on: string
}

export interface Resource {
  id: string
  request_id: string
  agent_id: string
  agent_name: string
  name: string
  kind: Kind
  size: string
  size_label: string
  region: string
  monthly_cents: number
  status: ResourceStatus
  created_at: string
  released_at: string | null
  lease_until: string
  cost_so_far_cents: number
}

export interface Spending {
  month: string
  spent_cents: number
  running_monthly_cents: number
  cap_cents: number
  credit_cents: number
  month_end_forecast_cents: number
  credit_runs_out_on: string | null
  per_agent: { agent_id: string; name: string; spent_cents: number; running_monthly_cents: number }[]
  days: { date: string; spent_cents: number }[]
}

export interface Me {
  id: string
  display_name: string
}

export interface AgentKey {
  token: string
  command: string
}

export interface Device {
  id: string
  name: string
  created_at: string
  last_seen_at: string | null
}

export interface DeviceToken {
  device: Device
  token: string
}

export interface Problem {
  code: string
  message: string
  errors?: string[]
}

export type Assertion = Record<string, unknown>
export interface CeremonyOptions<T = PublicKeyCredentialRequestOptionsJSON> {
  public_key: T
}
export type RegisterOptions = CeremonyOptions<PublicKeyCredentialCreationOptionsJSON>
