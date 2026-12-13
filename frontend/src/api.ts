import type {
  Agent,
  AuthStatus,
  Epic,
  Goal,
  InboxItem,
  Issue,
  IssueComment,
  IssuePriority,
  IssueStatus,
  IssueType,
  OperatorKey,
  OperatorKeyMint,
  RuntimeDelivery,
  RuntimeInfo,
  Subissue,
  ThreadView,
  Webhook,
  WebhookDelivery,
  WebhookMint,
  Workspace,
} from "./types";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text();
    let msg = `HTTP ${res.status}`;
    try {
      const parsed = JSON.parse(text);
      msg = parsed.detail || parsed.error || msg;
    } catch {
      if (text) msg = text.slice(0, 200);
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => req<{ status: string; app: string; version: string; auth_mode: string; runtime: string; runtimes: string[] }>("/api/health"),
  authStatus: () => req<AuthStatus>("/api/auth/status"),
  completeSetup: (payload: { owner_name: string; password?: string; workspace_name?: string; workspace_key?: string }) =>
    req<AuthStatus>("/api/auth/setup", { method: "POST", body: JSON.stringify(payload) }),
  login: (password: string) =>
    req<AuthStatus>("/api/auth/login", { method: "POST", body: JSON.stringify({ password }) }),
  logout: () => req<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
  changePassword: (current_password: string | undefined, new_password: string) =>
    req<{ ok: boolean }>("/api/auth/password", { method: "POST", body: JSON.stringify({ current_password, new_password }) }),
  updateSettings: (payload: { owner_name?: string }) =>
    req<{ owner_name: string }>("/api/settings", { method: "PATCH", body: JSON.stringify(payload) }),

  listOperatorKeys: () => req<OperatorKey[]>("/api/operator-keys"),
  createOperatorKey: (name: string) =>
    req<OperatorKeyMint>("/api/operator-keys", { method: "POST", body: JSON.stringify({ name }) }),
  revokeOperatorKey: (id: string) => req<{ ok: boolean }>(`/api/operator-keys/${id}`, { method: "DELETE" }),

  listRuntimes: () => req<RuntimeInfo[]>("/api/runtimes"),

  listWorkspaces: () => req<Workspace[]>("/api/workspaces"),
  createWorkspace: (name: string, key: string, color: string) =>
    req<Workspace>("/api/workspaces", { method: "POST", body: JSON.stringify({ name, key, color }) }),
  updateWorkspace: (id: string, payload: Partial<{ name: string; color: string; archived: boolean }>) =>
    req<Workspace>(`/api/workspaces/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),

  listGoals: (workspaceId: string) =>
    req<Goal[]>(`/api/goals?workspace_id=${encodeURIComponent(workspaceId)}`),
  createGoal: (workspace_id: string, title: string, target: string) =>
    req<Goal>("/api/goals", { method: "POST", body: JSON.stringify({ workspace_id, title, target }) }),
  deleteGoal: (id: string) => req<{ ok: boolean }>(`/api/goals/${id}`, { method: "DELETE" }),

  listEpics: (workspaceId: string) =>
    req<Epic[]>(`/api/epics?workspace_id=${encodeURIComponent(workspaceId)}`),
  createEpic: (payload: { workspace_id: string; goal_id: string | null; name: string; color: string; owner_agent_id: string | null }) =>
    req<Epic>("/api/epics", { method: "POST", body: JSON.stringify(payload) }),
  deleteEpic: (id: string) => req<{ ok: boolean }>(`/api/epics/${id}`, { method: "DELETE" }),

  listIssues: (workspaceId: string) =>
    req<Issue[]>(`/api/issues?workspace_id=${encodeURIComponent(workspaceId)}`),
  getIssue: (ref: string) => req<Issue>(`/api/issues/${encodeURIComponent(ref)}`),
  createIssue: (payload: {
    workspace_id: string;
    epic_id: string | null;
    title: string;
    description: string;
    issue_type: IssueType;
    priority: IssuePriority;
    status: IssueStatus;
    assignee_agent_id: string | null;
    blocked_by: string[];
  }) => req<Issue>("/api/issues", { method: "POST", body: JSON.stringify(payload) }),
  updateIssue: (
    id: string,
    payload: Partial<{
      epic_id: string | null;
      title: string;
      description: string;
      issue_type: IssueType;
      priority: IssuePriority;
      status: IssueStatus;
      assignee_agent_id: string | null;
      blocked_by: string[];
      touch: boolean;
    }>
  ) => req<{ issue: Issue; unblocked_keys: string[] }>(`/api/issues/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteIssue: (id: string) => req<{ ok: boolean }>(`/api/issues/${id}`, { method: "DELETE" }),

  addComment: (issueId: string, body: string) =>
    req<IssueComment>(`/api/issues/${issueId}/comments`, { method: "POST", body: JSON.stringify({ body }) }),

  addSubissue: (issueId: string, title: string) =>
    req<Subissue>(`/api/issues/${issueId}/subissues`, { method: "POST", body: JSON.stringify({ title }) }),
  updateSubissue: (subId: string, done: boolean) =>
    req<Subissue>(`/api/subissues/${subId}`, { method: "PATCH", body: JSON.stringify({ done }) }),
  deleteSubissue: (subId: string) => req<{ ok: boolean }>(`/api/subissues/${subId}`, { method: "DELETE" }),

  listAgents: () => req<Agent[]>("/api/agents"),
  syncAgents: () => req<{ synced: number }>("/api/agents/sync", { method: "POST" }),
  createAgent: (payload: {
    name: string;
    slug?: string;
    role: string;
    description: string;
    color?: string | null;
    reports_to: string | null;
    can_raise_gates: boolean;
    can_manage_epics: boolean;
    allowed_workspaces?: string[] | null;
    runtime: string;
    external_agent_id: string | null;
  }) => req<Agent>("/api/agents", { method: "POST", body: JSON.stringify(payload) }),
  updateAgent: (
    id: string,
    payload: Partial<{
      name: string;
      role: string;
      description: string;
      color: string | null;
      reports_to: string | null;
      can_raise_gates: boolean;
      can_manage_epics: boolean;
      allowed_workspaces: string[] | null;
      runtime: string;
      external_agent_id: string | null;
      paused: boolean;
      archived: boolean;
    }>
  ) => req<Agent>(`/api/agents/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  mintAgentToken: (id: string) => req<{ agent_id: string; token: string }>(`/api/agents/${id}/token`, { method: "POST" }),
  revokeAgentToken: (id: string) => req<{ ok: boolean }>(`/api/agents/${id}/token`, { method: "DELETE" }),

  getAgentThread: (agentId: string, threadId?: string | null) =>
    req<ThreadView>(
      `/api/agents/${agentId}/thread${threadId ? `?thread_id=${encodeURIComponent(threadId)}` : ""}`
    ),
  sendAgentMessage: (agentId: string, text: string, threadId?: string | null) =>
    req<{ ok: boolean; thread_id?: string; queued?: boolean }>(
      `/api/agents/${agentId}/messages${threadId ? `?thread_id=${encodeURIComponent(threadId)}` : ""}`,
      { method: "POST", body: JSON.stringify({ text }) }
    ),
  stopAgentRun: (agentId: string, threadId?: string | null) =>
    req<{ ok: boolean }>(
      `/api/agents/${agentId}/stop${threadId ? `?thread_id=${encodeURIComponent(threadId)}` : ""}`,
      { method: "POST" }
    ),

  getIssueThread: (issueId: string, threadRecordId?: string | null) =>
    req<ThreadView>(
      `/api/issues/${issueId}/thread${threadRecordId ? `?thread_record_id=${encodeURIComponent(threadRecordId)}` : ""}`
    ),
  sendIssueMessage: (issueId: string, text: string) =>
    req<{ ok: boolean; thread_id: string }>(`/api/issues/${issueId}/thread/messages`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  stopIssueThread: (issueId: string) =>
    req<{ ok: boolean }>(`/api/issues/${issueId}/thread/stop`, { method: "POST" }),

  listInbox: (workspaceId: string) =>
    req<InboxItem[]>(`/api/inbox?workspace_id=${encodeURIComponent(workspaceId)}`),
  resolveGate: (
    gateId: string,
    payload: { option_index?: number; reply?: string; next_status?: IssueStatus; silent?: boolean }
  ) =>
    req<{ ok: boolean; unblocked_keys: string[]; runtime_delivery: RuntimeDelivery }>(`/api/gates/${gateId}/resolve`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  dismissAlert: (alert_key: string) =>
    req<{ ok: boolean }>("/api/alerts/dismiss", { method: "POST", body: JSON.stringify({ alert_key }) }),

  listWebhooks: () => req<Webhook[]>("/api/webhooks"),
  createWebhook: (payload: { name: string; url: string; agent_id: string | null; events: string[]; enabled: boolean }) =>
    req<WebhookMint>("/api/webhooks", { method: "POST", body: JSON.stringify(payload) }),
  updateWebhook: (id: string, payload: Partial<{ name: string; url: string; enabled: boolean; events: string[] }>) =>
    req<Webhook>(`/api/webhooks/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteWebhook: (id: string) => req<{ ok: boolean }>(`/api/webhooks/${id}`, { method: "DELETE" }),
  testWebhook: (id: string) => req<WebhookDelivery>(`/api/webhooks/${id}/test`, { method: "POST" }),
  listWebhookDeliveries: (id: string) => req<WebhookDelivery[]>(`/api/webhooks/${id}/deliveries`),
};
