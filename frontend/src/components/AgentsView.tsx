import { useState, type FormEvent } from "react";
import { api } from "../api";
import type { Agent, Issue, IssueStatus, RuntimeInfo, Workspace } from "../types";
import { AgentAvatar } from "./Avatar";
import { ChatIcon, ClockIcon, CloseIcon, CopyIcon, PlusIcon, PriorityIcon, WrenchIcon } from "./Icons";

interface Props {
  ownerName: string;
  mcpUrlHint: string;
  agents: Agent[];
  issues: Issue[];
  workspaces: Workspace[];
  runtimes: RuntimeInfo[];
  onOpenIssue: (issueId: string, tab: "details" | "thread") => void;
  onOpenDirectChat: (agentId: string) => void;
  onStatusChange: (issueId: string, status: IssueStatus) => void;
  onPromoteToActive: (agentId: string, issueId: string) => void;
  onRefresh: () => Promise<void>;
  onNotify: (msg: string) => void;
}

type SnippetTab = "claude" | "codex" | "cursor" | "http";

function mcpSnippet(tab: SnippetTab, url: string, token: string): string {
  if (tab === "claude") {
    return `claude mcp add --transport http rework ${url} \\\n  --header "Authorization: Bearer ${token}"`;
  }
  if (tab === "codex") {
    return `export REWORK_TOKEN="${token}"\ncodex mcp add rework --url ${url} --bearer-token-env-var REWORK_TOKEN`;
  }
  if (tab === "cursor") {
    return JSON.stringify(
      { mcpServers: { rework: { url, headers: { Authorization: `Bearer ${token}` } } } },
      null,
      2
    );
  }
  return `URL: ${url}\nHeader: Authorization: Bearer ${token}`;
}

function relativeTime(iso: string | null): string {
  if (!iso) return "never";
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

export function AgentsView({
  ownerName,
  mcpUrlHint,
  agents,
  issues,
  workspaces,
  runtimes,
  onOpenIssue,
  onOpenDirectChat,
  onStatusChange,
  onPromoteToActive,
  onRefresh,
  onNotify,
}: Props) {
  const [view, setView] = useState<"lanes" | "org">("lanes");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [expandedQueue, setExpandedQueue] = useState<Record<string, boolean>>({});
  const [mintedToken, setMintedToken] = useState<{ agentName: string; token: string } | null>(null);
  const [snippetTab, setSnippetTab] = useState<SnippetTab>("claude");
  const [creatingSeat, setCreatingSeat] = useState(false);

  const [newName, setNewName] = useState("");
  const [newRole, setNewRole] = useState("");
  const [newReportsTo, setNewReportsTo] = useState("");
  const [newRuntime, setNewRuntime] = useState("none");
  const [newExternalId, setNewExternalId] = useState("");
  const [newChief, setNewChief] = useState(false);
  const [newGates, setNewGates] = useState(true);
  const [newWorkspaces, setNewWorkspaces] = useState<string[]>([]);

  const botAgents = agents.filter((a) => a.runtime !== "human");
  const runtimesByKind = new Map(runtimes.map((r) => [r.kind, r]));

  async function handleSync() {
    const res = await api.syncAgents();
    await onRefresh();
    onNotify(res.synced > 0 ? `Synced ${res.synced} seat(s) from runtime` : "All runtime bots already bound");
  }

  async function handleCreateSeat(e: FormEvent) {
    e.preventDefault();
    if (!newName.trim()) return;
    try {
      await api.createAgent({
        name: newName.trim(),
        role: newRole.trim(),
        description: "",
        reports_to: newReportsTo || null,
        can_manage_epics: newChief,
        can_raise_gates: newGates,
        allowed_workspaces: newWorkspaces.length > 0 ? newWorkspaces : null,
        runtime: newRuntime,
        external_agent_id: newRuntime === "none" ? null : newExternalId.trim() || null,
      });
      setNewName("");
      setNewRole("");
      setNewReportsTo("");
      setNewRuntime("none");
      setNewExternalId("");
      setNewChief(false);
      setNewGates(true);
      setNewWorkspaces([]);
      setCreatingSeat(false);
      await onRefresh();
      onNotify("Agent seat created");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to create seat");
    }
  }

  async function handleUpdateSeat(
    agentId: string,
    patch: Partial<{
      name: string;
      role: string;
      reports_to: string | null;
      can_raise_gates: boolean;
      can_manage_epics: boolean;
      allowed_workspaces: string[] | null;
      runtime: string;
      external_agent_id: string | null;
      paused: boolean;
      archived: boolean;
    }>
  ) {
    try {
      await api.updateAgent(agentId, patch);
      await onRefresh();
      onNotify("Seat updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Update failed");
    }
  }

  async function handleMintToken(ag: Agent) {
    const res = await api.mintAgentToken(ag.id);
    setMintedToken({ agentName: ag.name, token: res.token });
    await onRefresh();
  }

  async function handleRevokeToken(ag: Agent) {
    await api.revokeAgentToken(ag.id);
    await onRefresh();
    onNotify(`Revoked MCP token for ${ag.name}`);
  }

  function renderOrgNode(ag: Agent) {
    const active = issues.find((i) => i.assignee_agent_id === ag.id && i.status === "in_progress");
    const children = botAgents.filter((a) => a.reports_to === ag.id);
    const isEditing = editingId === ag.id;
    const rtInfo = runtimesByKind.get(ag.runtime);

    return (
      <div key={ag.id} className="space-y-3">
        <div className="card-elevated rounded-2xl p-4 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-3 min-w-0">
              <AgentAvatar agent={ag} size="md" />
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap text-sm font-semibold">
                  <span>{ag.name}</span>
                  {ag.can_manage_epics && (
                    <span className="px-2 py-0.5 rounded-md bg-[var(--primary)]/15 text-[var(--primary)] text-[11px]">Chief</span>
                  )}
                  {ag.paused && (
                    <span className="px-2 py-0.5 rounded-md bg-amber-500/15 text-[var(--warning)] text-[11px]">Paused</span>
                  )}
                  {!ag.can_raise_gates && (
                    <span className="px-2 py-0.5 rounded-md bg-[var(--secondary)] text-[var(--muted)] text-[11px]">No gates</span>
                  )}
                  {ag.allowed_workspaces && ag.allowed_workspaces.length > 0 && (
                    <span className="px-2 py-0.5 rounded-md bg-[var(--secondary)] text-[var(--fg)] text-[11px] font-mono uppercase">
                      Scope: {ag.allowed_workspaces.join(", ")}
                    </span>
                  )}
                  <span className="font-mono text-xs text-[var(--muted)] uppercase">{ag.runtime === "none" ? "mcp" : ag.runtime}</span>
                </div>
                <div className="text-xs text-[var(--muted)] truncate mt-0.5">
                  {active ? `${active.key} · ${active.title}` : ag.role || ag.model}
                  {ag.last_seen_at && <span> · seen {relativeTime(ag.last_seen_at)}</span>}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <button
                onClick={() => setEditingId(isEditing ? null : ag.id)}
                className="min-h-[36px] px-3 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium hover:bg-[var(--secondary)]"
              >
                {isEditing ? "Done" : "Manage"}
              </button>
              <button
                onClick={() => onOpenDirectChat(ag.id)}
                className="min-h-[36px] inline-flex items-center gap-1.5 px-3 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium text-[var(--link)] hover:bg-[var(--secondary)]"
              >
                <ChatIcon />
                <span>{ag.capabilities.live_chat && ag.external_agent_id ? "Chat" : "Send"}</span>
              </button>
            </div>
          </div>

          {isEditing && (
            <div className="pt-3 border-t border-[var(--border)] space-y-3 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="space-y-1">
                  <span className="text-[var(--muted)] font-medium">Display name</span>
                  <input
                    defaultValue={ag.name}
                    onBlur={(e) => {
                      const v = e.target.value.trim();
                      if (v && v !== ag.name) handleUpdateSeat(ag.id, { name: v });
                    }}
                    className="w-full min-h-[36px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-sm"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[var(--muted)] font-medium">Role</span>
                  <input
                    defaultValue={ag.role}
                    onBlur={(e) => {
                      const v = e.target.value.trim();
                      if (v !== ag.role) handleUpdateSeat(ag.id, { role: v });
                    }}
                    className="w-full min-h-[36px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-sm"
                  />
                </label>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="space-y-1">
                  <span className="text-[var(--muted)] font-medium">Reports to</span>
                  <select
                    value={ag.reports_to ?? ""}
                    onChange={(e) => handleUpdateSeat(ag.id, { reports_to: e.target.value || null })}
                    className="w-full min-h-[36px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-sm"
                  >
                    <option value="">Top-level (reports to {ownerName})</option>
                    {botAgents
                      .filter((other) => other.id !== ag.id)
                      .map((other) => (
                        <option key={other.id} value={other.id}>
                          {other.name}
                        </option>
                      ))}
                  </select>
                </label>

                <label className="space-y-1">
                  <span className="text-[var(--muted)] font-medium">Runtime adapter</span>
                  <select
                    value={ag.runtime}
                    onChange={(e) =>
                      handleUpdateSeat(ag.id, {
                        runtime: e.target.value,
                        ...(e.target.value === "none" ? { external_agent_id: null } : {}),
                      })
                    }
                    className="w-full min-h-[36px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-sm"
                  >
                    <option value="none">none (MCP / Webhooks)</option>
                    {runtimes.map((rt) => (
                      <option key={rt.kind} value={rt.kind}>
                        {rt.kind}
                      </option>
                    ))}
                    {ag.runtime !== "none" && !runtimesByKind.has(ag.runtime) && (
                      <option value={ag.runtime}>{ag.runtime} (not configured)</option>
                    )}
                  </select>
                </label>
              </div>

              {ag.runtime !== "none" && (
                <label className="block space-y-1">
                  <span className="text-[var(--muted)] font-medium">External runtime bot ID</span>
                  {rtInfo && rtInfo.discovered_bots.length > 0 ? (
                    <select
                      value={ag.external_agent_id ?? ""}
                      onChange={(e) => handleUpdateSeat(ag.id, { external_agent_id: e.target.value || null })}
                      className="w-full min-h-[36px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-sm"
                    >
                      <option value="">Unbound</option>
                      {rtInfo.discovered_bots.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.name} ({b.id.slice(0, 12)})
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      defaultValue={ag.external_agent_id ?? ""}
                      placeholder="External bot ID"
                      onBlur={(e) => {
                        const v = e.target.value.trim() || null;
                        if (v !== ag.external_agent_id) handleUpdateSeat(ag.id, { external_agent_id: v });
                      }}
                      className="w-full min-h-[36px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-sm font-mono"
                    />
                  )}
                </label>
              )}

              <div className="flex flex-wrap gap-4 pt-1">
                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={ag.can_raise_gates}
                    onChange={(e) => handleUpdateSeat(ag.id, { can_raise_gates: e.target.checked })}
                    className="accent-[var(--primary)]"
                  />
                  <span>Can raise Inbox gates</span>
                </label>
                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={ag.can_manage_epics}
                    onChange={(e) => handleUpdateSeat(ag.id, { can_manage_epics: e.target.checked })}
                    className="accent-[var(--primary)]"
                  />
                  <span>Can manage goals/epics</span>
                </label>
                <label className="inline-flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={ag.paused}
                    onChange={(e) => handleUpdateSeat(ag.id, { paused: e.target.checked })}
                    className="accent-[var(--warning)]"
                  />
                  <span>Paused</span>
                </label>
              </div>

              {workspaces.length > 0 && (
                <div className="space-y-1.5 pt-1">
                  <div className="text-[var(--muted)] font-medium">
                    Workspace scope (empty = all workspaces; selecting workspaces creates a fenced pool seat)
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {workspaces.map((ws) => {
                      const current = ag.allowed_workspaces ?? [];
                      const checked = current.includes(ws.id);
                      return (
                        <label
                          key={ws.id}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--bg)] cursor-pointer"
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) => {
                              const next = e.target.checked
                                ? [...current, ws.id]
                                : current.filter((id) => id !== ws.id);
                              handleUpdateSeat(ag.id, { allowed_workspaces: next.length > 0 ? next : null });
                            }}
                            className="accent-[var(--primary)]"
                          />
                          <span className="font-mono">{ws.key}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)]">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={() => handleMintToken(ag)}
                    className="px-3 py-1.5 rounded-xl border border-[var(--border)] bg-[var(--bg)] font-medium text-[var(--link)] hover:bg-[var(--secondary)]"
                  >
                    {ag.has_token ? "Rotate MCP token" : "Generate MCP token"}
                  </button>
                  {ag.has_token && (
                    <button
                      onClick={() => handleRevokeToken(ag)}
                      className="px-3 py-1.5 rounded-xl border border-[var(--border)] bg-[var(--bg)] font-medium text-[var(--error)] hover:bg-[var(--secondary)]"
                    >
                      Revoke token
                    </button>
                  )}
                  {ag.token_last_used_at && (
                    <span className="text-[11px] text-[var(--muted)]">
                      Token used {relativeTime(ag.token_last_used_at)}
                    </span>
                  )}
                </div>

                <button
                  onClick={() => handleUpdateSeat(ag.id, { archived: true })}
                  className="text-xs text-[var(--error)] hover:underline"
                >
                  Archive seat
                </button>
              </div>
            </div>
          )}
        </div>
        {children.length > 0 && (
          <div className="pl-5 border-l-2 border-[var(--border)] space-y-3">{children.map(renderOrgNode)}</div>
        )}
      </div>
    );
  }

  const roots = botAgents.filter((a) => !a.reports_to || !botAgents.some((m) => m.id === a.reports_to));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-[var(--border)] bg-[var(--card)] p-1 text-xs">
          <button
            onClick={() => setView("lanes")}
            className={`px-3.5 py-1.5 rounded-lg font-medium ${
              view === "lanes" ? "bg-[var(--primary)] text-[var(--primary-fg)] shadow-sm" : "text-[var(--muted)] hover:text-[var(--fg)]"
            }`}
          >
            Lanes
          </button>
          <button
            onClick={() => setView("org")}
            className={`px-3.5 py-1.5 rounded-lg font-medium ${
              view === "org" ? "bg-[var(--primary)] text-[var(--primary-fg)] shadow-sm" : "text-[var(--muted)] hover:text-[var(--fg)]"
            }`}
          >
            Org &amp; Policy
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setCreatingSeat(true)}
            className="min-h-[36px] inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium shadow-sm hover:opacity-90"
          >
            <PlusIcon />
            <span>New Seat</span>
          </button>
          {runtimes.length > 0 && (
            <button
              onClick={handleSync}
              className="min-h-[36px] px-3.5 rounded-xl border border-[var(--border)] bg-[var(--card)] text-xs font-medium hover:bg-[var(--secondary)]"
            >
              Sync {runtimes.map((r) => r.kind.toUpperCase()).join(" / ")}
            </button>
          )}
        </div>
      </div>

      {creatingSeat && (
        <div
          className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[1px] flex items-end sm:items-center justify-center p-2.5"
          onClick={(e) => {
            if (e.target === e.currentTarget) setCreatingSeat(false);
          }}
        >
          <form onSubmit={handleCreateSeat} className="w-full max-w-md rounded-2xl border border-[var(--border)] bg-[var(--card)] p-5 space-y-3 shadow-2xl">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold">New agent seat</span>
              <button type="button" onClick={() => setCreatingSeat(false)} className="p-1 rounded-lg text-[var(--muted)] hover:text-[var(--fg)]">
                <CloseIcon />
              </button>
            </div>
            <input
              required
              autoFocus
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Agent name (e.g. Claude Code, Codex, Ops Bot)"
              className="w-full min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
            />
            <input
              value={newRole}
              onChange={(e) => setNewRole(e.target.value)}
              placeholder="Role (optional)"
              className="w-full min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
            />
            <div className="grid grid-cols-2 gap-2">
              <select
                value={newReportsTo}
                onChange={(e) => setNewReportsTo(e.target.value)}
                className="min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-xs"
              >
                <option value="">Reports to {ownerName}</option>
                {botAgents.map((a) => (
                  <option key={a.id} value={a.id}>
                    Reports to {a.name}
                  </option>
                ))}
              </select>
              <select
                value={newRuntime}
                onChange={(e) => {
                  setNewRuntime(e.target.value);
                  setNewExternalId("");
                }}
                className="min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-xs"
              >
                <option value="none">MCP / Webhooks</option>
                {runtimes.map((r) => (
                  <option key={r.kind} value={r.kind}>
                    {r.kind}
                  </option>
                ))}
              </select>
            </div>
            {newRuntime !== "none" && (
              <input
                value={newExternalId}
                onChange={(e) => setNewExternalId(e.target.value)}
                placeholder="External runtime bot ID (optional)"
                className="w-full min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs font-mono"
              />
            )}
            <div className="flex flex-wrap gap-4 text-xs pt-1">
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={newGates} onChange={(e) => setNewGates(e.target.checked)} className="accent-[var(--primary)]" />
                <span>Can raise Inbox gates</span>
              </label>
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={newChief} onChange={(e) => setNewChief(e.target.checked)} className="accent-[var(--primary)]" />
                <span>Chief (goals/epics/all issues)</span>
              </label>
            </div>
            {workspaces.length > 0 && (
              <div className="space-y-1 text-xs">
                <span className="text-[var(--muted)]">Workspace scope (optional)</span>
                <div className="flex flex-wrap gap-1.5">
                  {workspaces.map((ws) => (
                    <label key={ws.id} className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border border-[var(--border)] bg-[var(--bg)] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={newWorkspaces.includes(ws.id)}
                        onChange={(e) =>
                          setNewWorkspaces((prev) =>
                            e.target.checked ? [...prev, ws.id] : prev.filter((id) => id !== ws.id)
                          )
                        }
                        className="accent-[var(--primary)]"
                      />
                      <span className="font-mono">{ws.key}</span>
                    </label>
                  ))}
                </div>
              </div>
            )}
            <button type="submit" className="w-full min-h-[42px] rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium">
              Create seat
            </button>
          </form>
        </div>
      )}

      {mintedToken && (
        <div className="rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4 space-y-3 text-sm max-w-2xl">
          <div className="flex items-center justify-between">
            <span className="font-semibold">New MCP bearer token for {mintedToken.agentName} (shown once)</span>
            <button onClick={() => setMintedToken(null)} className="text-xs text-[var(--muted)] hover:text-[var(--fg)]">
              Dismiss
            </button>
          </div>
          <div className="flex items-center gap-2">
            <code className="flex-1 rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-xs font-mono break-all">
              {mintedToken.token}
            </code>
            <button
              onClick={() => {
                navigator.clipboard?.writeText(mintedToken.token).catch(() => {});
                onNotify("Copied MCP token");
              }}
              className="shrink-0 inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium"
            >
              <CopyIcon />
              <span>Copy</span>
            </button>
          </div>
          <div className="space-y-2 pt-1">
            <div className="flex items-center justify-between gap-2">
              <div className="inline-flex rounded-lg border border-[var(--border)] bg-[var(--card)] p-0.5 text-[11px]">
                {(["claude", "codex", "cursor", "http"] as const).map((t) => (
                  <button
                    key={t}
                    onClick={() => setSnippetTab(t)}
                    className={`px-2.5 py-1 rounded-md capitalize ${
                      snippetTab === t ? "bg-[var(--primary)] text-[var(--primary-fg)]" : "text-[var(--muted)]"
                    }`}
                  >
                    {t}
                  </button>
                ))}
              </div>
              <button
                onClick={() => {
                  navigator.clipboard?.writeText(mcpSnippet(snippetTab, mcpUrlHint, mintedToken.token)).catch(() => {});
                  onNotify("Copied client config");
                }}
                className="text-xs font-medium text-[var(--link)] hover:underline"
              >
                Copy snippet
              </button>
            </div>
            <pre className="rounded-xl border border-[var(--border)] bg-[var(--card)] p-3 text-[11px] font-mono overflow-x-auto m-0">
              {mcpSnippet(snippetTab, mcpUrlHint, mintedToken.token)}
            </pre>
          </div>
        </div>
      )}

      {botAgents.length === 0 ? (
        <div className="card-elevated rounded-2xl p-12 text-center text-sm text-[var(--muted)] space-y-3">
          <div>No agent seats yet. Create an MCP seat or sync from a connected runtime.</div>
          <button
            onClick={() => setCreatingSeat(true)}
            className="min-h-[38px] px-4 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium"
          >
            + Create first seat
          </button>
        </div>
      ) : view === "org" ? (
        <div className="space-y-4 max-w-2xl">
          <div className="rounded-2xl border border-[var(--primary)]/40 bg-[var(--primary)]/10 px-4 py-3 text-sm font-semibold flex items-center justify-between">
            <span>{ownerName}</span>
            <span className="font-normal text-xs text-[var(--muted)]">Owner · Approvals &amp; overrides</span>
          </div>
          <div className="pl-5 border-l-2 border-[var(--border)] space-y-3">{roots.map(renderOrgNode)}</div>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {botAgents.map((ag) => {
            const mine = issues.filter((i) => i.assignee_agent_id === ag.id && i.status !== "done" && i.status !== "backlog");
            const active = mine.find((i) => i.status === "in_progress");
            const todo = mine.filter((i) => i.status === "todo");
            const showAll = !!expandedQueue[ag.id];
            const visibleTodo = showAll ? todo : todo.slice(0, 3);

            return (
              <div key={ag.id} className="card-elevated rounded-2xl p-5 space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    <AgentAvatar agent={ag} size="lg" />
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-base font-semibold">{ag.name}</span>
                        <span className="px-2 py-0.5 rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] text-[11px] font-mono uppercase text-[var(--muted)]">
                          {ag.runtime === "none" ? "mcp" : ag.runtime}
                        </span>
                        {ag.paused && (
                          <span className="px-2 py-0.5 rounded-md bg-amber-500/15 text-[var(--warning)] text-[11px]">Paused</span>
                        )}
                      </div>
                      <div className="text-xs text-[var(--muted)] truncate mt-0.5">
                        {ag.role ? `${ag.role} · ` : ""}{ag.model}
                        {ag.last_seen_at && ` · seen ${relativeTime(ag.last_seen_at)}`}
                      </div>
                    </div>
                  </div>
                  <button
                    onClick={() => onOpenDirectChat(ag.id)}
                    className="shrink-0 min-h-[38px] inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium shadow-sm hover:opacity-90"
                  >
                    <ChatIcon />
                    <span>{ag.capabilities.live_chat && ag.external_agent_id ? "Chat" : "Send"}</span>
                  </button>
                </div>

                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-subtle)] p-3.5 space-y-2">
                  <div className="flex items-center justify-between text-xs text-[var(--muted)]">
                    <span className="font-medium">In Progress</span>
                    <span
                      className={
                        ag.state === "working"
                          ? "text-[var(--success)] font-medium"
                          : ag.state === "error"
                            ? "text-[var(--error)] font-medium"
                            : ""
                      }
                    >
                      {ag.state === "working"
                        ? "Running"
                        : ag.state === "paused"
                          ? "Paused"
                          : ag.state === "error"
                            ? "Error"
                            : ag.state === "unbound"
                              ? "No token"
                              : ag.state === "offline"
                                ? "Offline"
                                : "Idle"}
                    </span>
                  </div>
                  {active ? (
                    <div className="flex items-start justify-between gap-3">
                      <button
                        onClick={() => onOpenIssue(active.id, ag.capabilities.live_chat ? "thread" : "details")}
                        className="text-left text-sm font-medium leading-snug hover:text-[var(--link)]"
                      >
                        <span className="font-mono text-xs text-[var(--muted)] mr-1.5">{active.key}</span>
                        {active.title}
                      </button>
                      <button
                        onClick={() => onStatusChange(active.id, "done")}
                        className="shrink-0 px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--card)] text-xs font-medium hover:bg-[var(--secondary)]"
                      >
                        Done
                      </button>
                    </div>
                  ) : (
                    <div className="text-xs text-[var(--muted)]">Nothing in progress</div>
                  )}
                </div>

                <div className="space-y-2">
                  <div className="text-xs font-medium text-[var(--muted)]">Queue ({todo.length})</div>
                  {todo.length === 0 ? (
                    <div className="text-xs text-[var(--muted)] opacity-75">Queue empty</div>
                  ) : (
                    <div className="space-y-2">
                      {visibleTodo.map((u) => (
                        <div
                          key={u.id}
                          className="flex items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg)]/60 px-3 py-2.5"
                        >
                          <button
                            onClick={() => onOpenIssue(u.id, "details")}
                            className="text-left text-sm truncate hover:text-[var(--link)] flex items-center gap-2 min-w-0"
                          >
                            <PriorityIcon priority={u.priority} />
                            <span className="font-mono text-xs text-[var(--muted)] shrink-0">{u.key}</span>
                            <span className="truncate">{u.title}</span>
                          </button>
                          <button
                            onClick={() => onPromoteToActive(ag.id, u.id)}
                            className="shrink-0 px-3 py-1 rounded-lg bg-[var(--secondary)] text-xs font-medium hover:opacity-85"
                          >
                            Start
                          </button>
                        </div>
                      ))}
                      {todo.length > 3 && (
                        <button
                          onClick={() => setExpandedQueue((m) => ({ ...m, [ag.id]: !showAll }))}
                          className="text-xs font-medium text-[var(--link)] hover:underline px-1 pt-0.5"
                        >
                          {showAll ? "Show fewer" : `Show all ${todo.length} queued`}
                        </button>
                      )}
                    </div>
                  )}
                </div>

                {(ag.capabilities.routines || ag.capabilities.skills) && (
                  <div className="pt-3 border-t border-[var(--border-subtle)] flex flex-wrap items-center gap-4 text-xs text-[var(--muted)]">
                    {ag.capabilities.routines && (
                      <span className="inline-flex items-center gap-1.5" title={ag.routines.join(", ")}>
                        <ClockIcon />
                        <span>{ag.routines_count} routines</span>
                      </span>
                    )}
                    {ag.capabilities.skills && (
                      <span className="inline-flex items-center gap-1.5" title={ag.skills.join(", ")}>
                        <WrenchIcon />
                        <span>{ag.skills_count} skills</span>
                      </span>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
