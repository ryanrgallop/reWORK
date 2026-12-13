export type IssueStatus = "backlog" | "todo" | "in_progress" | "blocked" | "in_review" | "done";
export type IssuePriority = "P0" | "P1" | "P2" | "P3";
export type IssueType = "Task" | "Bug" | "Story" | "Ops";
export type AgentState = "idle" | "working" | "error" | "unbound" | "offline" | "paused";

export const STATUSES: Array<{ id: IssueStatus; label: string; board: boolean }> = [
  { id: "backlog", label: "Backlog", board: false },
  { id: "todo", label: "Todo", board: true },
  { id: "in_progress", label: "In Progress", board: true },
  { id: "blocked", label: "Blocked", board: true },
  { id: "in_review", label: "In Review", board: true },
  { id: "done", label: "Done", board: true },
];

export const WORKSPACE_PALETTE = [
  "#2563eb",
  "#10b981",
  "#06b6d4",
  "#f59e0b",
  "#8b5cf6",
  "#ef4444",
  "#ec4899",
  "#64748b",
];

export interface AuthStatus {
  auth_mode: "password" | "proxy" | "none";
  setup_required: boolean;
  authenticated: boolean;
  owner_name: string;
  principal: string | null;
  mcp_url_hint: string | null;
}

export interface OperatorKey {
  id: string;
  name: string;
  key_prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface OperatorKeyMint extends OperatorKey {
  token: string;
}

export interface Workspace {
  id: string;
  name: string;
  key: string;
  color: string;
  archived: boolean;
}

export interface Goal {
  id: string;
  workspace_id: string;
  title: string;
  target: string;
}

export interface Epic {
  id: string;
  workspace_id: string;
  goal_id: string | null;
  key: string;
  name: string;
  color: string;
  owner_agent_id: string | null;
}

export interface Subissue {
  id: string;
  title: string;
  done: boolean;
  position: number;
}

export interface IssueComment {
  id: string;
  author_type: "user" | "agent" | "system";
  author_agent_id: string | null;
  body: string;
  created_at: string;
}

export interface IssueThreadSummary {
  id: string;
  agent_id: string;
  runtime_kind: string;
  external_thread_id: string;
  status: string;
  created_at: string;
}

export interface Issue {
  id: string;
  workspace_id: string;
  epic_id: string | null;
  key: string;
  title: string;
  description: string;
  issue_type: IssueType;
  priority: IssuePriority;
  status: IssueStatus;
  assignee_agent_id: string | null;
  active_thread_id: string | null;
  active_runtime_kind: string | null;
  checked_out_by: string | null;
  blocked_by: string[];
  blocked_by_keys: string[];
  subissues: Subissue[];
  subissue_done: number;
  subissue_total: number;
  comments: IssueComment[];
  comment_count: number;
  threads: IssueThreadSummary[];
  created_at: string;
  updated_at: string;
}

export interface AvatarMeta {
  has_image: boolean;
  url: string | null;
  zoom: number | null;
  focus_x: number | null;
  focus_y: number | null;
}

export interface RuntimeCapabilities {
  live_chat: boolean;
  stop_run: boolean;
  alerts: boolean;
  routines: boolean;
  skills: boolean;
  avatars: boolean;
}

export interface RuntimeInfo {
  kind: string;
  capabilities: RuntimeCapabilities;
  discovered_bots: Array<{ id: string; name: string }>;
}

export interface Agent {
  id: string;
  slug: string;
  name: string;
  role: string;
  description: string;
  runtime: string;
  external_agent_id: string | null;
  model: string;
  state: AgentState;
  paused: boolean;
  last_seen_at: string | null;
  reports_to: string | null;
  can_raise_gates: boolean;
  can_manage_epics: boolean;
  allowed_workspaces: string[] | null;
  has_token: boolean;
  token_created_at: string | null;
  token_last_used_at: string | null;
  sort_order: number;
  color: string | null;
  main_thread_id: string | null;
  avatar: AvatarMeta;
  capabilities: RuntimeCapabilities;
  routines_count: number;
  routines: string[];
  skills_count: number;
  skills: string[];
}

export interface ThreadMessage {
  id: string;
  role: "user" | "bot" | "system";
  text: string;
  at: number | null;
  kind: string;
  meta?: Record<string, unknown> | null;
}

export interface ThreadView {
  runtime: string;
  agent_id: string;
  thread_id: string | null;
  busy: boolean;
  capabilities: RuntimeCapabilities;
  external_url: string | null;
  messages: ThreadMessage[];
}

export interface GateOption {
  label: string;
  next_status?: IssueStatus | null;
  reply?: string | null;
}

export interface RuntimeDelivery {
  attempted: boolean;
  ok: boolean;
  error: string | null;
}

export interface InboxItem {
  id: string;
  source: "runtime_alert" | "board_review" | "board_stale" | "bot_gate";
  kind: string;
  workspace_id: string | null;
  issue_id: string | null;
  issue_key: string | null;
  agent_id: string | null;
  thread_id: string | null;
  title: string;
  body: string;
  command: string | null;
  options: GateOption[];
  created_at: string | null;
}

export interface Webhook {
  id: string;
  name: string;
  url: string;
  agent_id: string | null;
  events: string[];
  enabled: boolean;
  created_at: string;
}

export interface WebhookMint extends Webhook {
  secret: string;
}

export interface WebhookDelivery {
  id: string;
  webhook_id: string;
  event_type: string;
  status_code: number | null;
  ok: boolean;
  error: string | null;
  attempts: number;
  created_at: string;
  delivered_at: string | null;
}
