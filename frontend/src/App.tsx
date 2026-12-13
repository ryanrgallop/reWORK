import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { AgentsView } from "./components/AgentsView";
import { DirectChatDrawer } from "./components/DirectChatDrawer";
import { EpicsView } from "./components/EpicsView";
import { AgentsIcon, EpicsIcon, InboxIcon, IssuesIcon, PlusIcon, SettingsIcon } from "./components/Icons";
import { InboxView, type GateResolvePayload } from "./components/InboxView";
import { IssueDrawer } from "./components/IssueDrawer";
import { IssuesView } from "./components/IssuesView";
import { LoginView } from "./components/LoginView";
import { NewIssueModal } from "./components/NewIssueModal";
import { SettingsView } from "./components/SettingsView";
import { SetupView } from "./components/SetupView";
import { WorkspacesModal } from "./components/WorkspacesModal";
import { useEventStream } from "./hooks/useEventStream";
import type { Agent, AuthStatus, Epic, Goal, InboxItem, Issue, IssueStatus, RuntimeInfo, Workspace } from "./types";

type Tab = "inbox" | "issues" | "epics" | "agents" | "settings";

export default function App() {
  const [dark, setDark] = useState<boolean>(() => {
    const saved = localStorage.getItem("rework-theme");
    if (saved) return saved === "dark";
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? true;
  });

  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [tab, setTab] = useState<Tab>("inbox");
  const [runtimes, setRuntimes] = useState<RuntimeInfo[]>([]);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceId, setWorkspaceId] = useState<string>("all");
  const [goals, setGoals] = useState<Goal[]>([]);
  const [epics, setEpics] = useState<Epic[]>([]);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [allIssues, setAllIssues] = useState<Issue[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [inbox, setInbox] = useState<InboxItem[]>([]);

  const [selectedIssue, setSelectedIssue] = useState<{ id: string; tab: "details" | "thread" } | null>(null);
  const [directChat, setDirectChat] = useState<{ agentId: string; threadId?: string | null } | null>(null);
  const [newIssueDraft, setNewIssueDraft] = useState<{ title?: string; description?: string; agentId?: string | null } | null>(null);
  const [managingWorkspaces, setManagingWorkspaces] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [sseTick, setSseTick] = useState(0);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("rework-theme", dark ? "dark" : "light");
  }, [dark]);

  const notify = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 4000);
  }, []);

  const checkAuth = useCallback(async () => {
    try {
      const status = await api.authStatus();
      setAuth(status);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Failed to reach reWORK server");
    }
  }, [notify]);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  const refreshAll = useCallback(async () => {
    if (!auth || auth.setup_required || !auth.authenticated) return;
    try {
      const [rts, ws, g, e, allIss, ag, inb] = await Promise.all([
        api.listRuntimes(),
        api.listWorkspaces(),
        api.listGoals(workspaceId),
        api.listEpics(workspaceId),
        api.listIssues("all"),
        api.listAgents(),
        api.listInbox(workspaceId),
      ]);
      setRuntimes(rts);
      setWorkspaces(ws);
      setGoals(g);
      setEpics(e);
      setAllIssues(allIss);
      setIssues(workspaceId === "all" ? allIss : allIss.filter((i) => i.workspace_id === workspaceId));
      setAgents(ag);
      setInbox(inb);
    } catch (err) {
      if (err instanceof Error && err.message.includes("Authentication required")) {
        await checkAuth();
        return;
      }
      notify(err instanceof Error ? err.message : "Failed to load data");
    }
  }, [auth, workspaceId, notify, checkAuth]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  const debounceRef = useRef<number | null>(null);
  const sseEnabled = Boolean(auth && !auth.setup_required && auth.authenticated);
  const sseConnected = useEventStream(
    sseEnabled,
    useCallback(() => {
      setSseTick((n) => n + 1);
      if (debounceRef.current !== null) window.clearTimeout(debounceRef.current);
      debounceRef.current = window.setTimeout(() => {
        refreshAll();
      }, 150);
    }, [refreshAll])
  );

  // Low-frequency fallback sync only when SSE is disconnected.
  useEffect(() => {
    if (!sseEnabled || sseConnected) return;
    const timer = window.setInterval(refreshAll, 30000);
    return () => window.clearInterval(timer);
  }, [sseEnabled, sseConnected, refreshAll]);

  const agentsById = useMemo(() => new Map(agents.map((a) => [a.id, a])), [agents]);
  const epicsById = useMemo(() => new Map(epics.map((e) => [e.id, e])), [epics]);
  const workspacesById = useMemo(() => new Map(workspaces.map((w) => [w.id, w])), [workspaces]);
  const activeDirectAgent = useMemo(
    () => (directChat ? agentsById.get(directChat.agentId) ?? null : null),
    [directChat, agentsById]
  );

  const openCountByWorkspace = useMemo(() => {
    const counts = new Map<string, number>();
    for (const iss of allIssues) {
      if (iss.status !== "done" && iss.status !== "backlog") {
        counts.set(iss.workspace_id, (counts.get(iss.workspace_id) ?? 0) + 1);
      }
    }
    return counts;
  }, [allIssues]);

  if (!auth) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[var(--bg)] text-[var(--muted)] text-sm">
        Connecting to reWORK...
      </div>
    );
  }

  if (auth.setup_required) {
    return <SetupView auth={auth} onComplete={(st) => setAuth(st)} />;
  }

  if (!auth.authenticated) {
    return <LoginView auth={auth} onLogin={(st) => setAuth(st)} />;
  }

  async function handleStatusChange(issueId: string, status: IssueStatus) {
    const res = await api.updateIssue(issueId, { status });
    await refreshAll();
    if (res.unblocked_keys.length > 0) {
      notify(`${res.issue.key} Done · Unblocked ${res.unblocked_keys.join(", ")}`);
    } else {
      notify(`${res.issue.key} → ${status.replace("_", " ")}`);
    }
  }

  async function handlePromote(agentId: string, issueId: string) {
    const current = issues.find((i) => i.assignee_agent_id === agentId && i.status === "in_progress");
    if (current && current.id !== issueId) {
      await api.updateIssue(current.id, { status: "todo" });
    }
    const res = await api.updateIssue(issueId, { status: "in_progress" });
    await refreshAll();
    notify(`Started ${res.issue.key} for ${agentsById.get(agentId)?.name ?? "agent"}`);
  }

  async function handleResolveGate(gateId: string, payload: GateResolvePayload) {
    const res = await api.resolveGate(gateId, payload);
    await refreshAll();
    if (res.runtime_delivery.attempted && !res.runtime_delivery.ok) {
      notify(`Decision recorded, but live runtime delivery failed: ${res.runtime_delivery.error}`);
    } else if (res.unblocked_keys.length > 0) {
      notify(`Resolved · Unblocked ${res.unblocked_keys.join(", ")}`);
    } else {
      notify(payload.silent ? "Gate dismissed" : "Decision sent");
    }
  }

  const navItems: Array<{ id: Tab; label: string; icon: JSX.Element; badge: number }> = [
    { id: "inbox", label: "Inbox", icon: <InboxIcon />, badge: inbox.length },
    { id: "issues", label: "Issues", icon: <IssuesIcon />, badge: 0 },
    { id: "epics", label: "Epics", icon: <EpicsIcon />, badge: 0 },
    { id: "agents", label: "Agents", icon: <AgentsIcon />, badge: agents.filter((a) => a.state === "working").length },
    { id: "settings", label: "Settings", icon: <SettingsIcon />, badge: 0 },
  ];

  const activeWorkspace = workspaceId === "all" ? null : workspacesById.get(workspaceId) ?? null;
  const activeOpenCount = issues.filter((i) => i.status !== "done" && i.status !== "backlog").length;
  const activeBacklogCount = issues.filter((i) => i.status === "backlog").length;

  const pageTitle =
    tab === "inbox"
      ? "Inbox"
      : tab === "agents"
        ? "Agents"
        : tab === "settings"
          ? "Settings"
          : tab === "epics"
            ? activeWorkspace
              ? `${activeWorkspace.name} · Epics`
              : "Epics"
            : activeWorkspace
              ? activeWorkspace.name
              : "All Workspaces";

  const pageSubtitle =
    tab === "inbox"
      ? inbox.length === 0
        ? "Clear"
        : `${inbox.length} waiting on you`
      : tab === "agents"
        ? `${agents.filter((a) => a.runtime !== "human").length} agent seats`
        : tab === "settings"
          ? "Auth, operator keys, webhooks, and runtimes"
          : tab === "epics"
            ? `${epics.length} epics · ${activeOpenCount} active issues`
            : `${activeOpenCount} active · ${activeBacklogCount} backlog`;

  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg)] text-[var(--fg)]">
      <header className="sticky top-0 z-20 px-4 sm:px-6 py-3 border-b border-[var(--border)] bg-[var(--card)]/95 backdrop-blur flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <span className="font-bold tracking-tight text-base shrink-0">reWORK</span>
          <select
            value={workspaceId}
            onChange={(e) => setWorkspaceId(e.target.value)}
            className="md:hidden rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-1.5 text-sm font-medium text-[var(--fg)] min-w-0"
          >
            <option value="all">All Workspaces</option>
            {workspaces.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          <button
            onClick={() => setDark((d) => !d)}
            className="min-h-[36px] px-3 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium text-[var(--muted)] hover:text-[var(--fg)]"
          >
            {dark ? "Light" : "Dark"}
          </button>
          <button
            onClick={() => setNewIssueDraft({})}
            className="min-h-[36px] inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-sm font-medium shadow-sm hover:opacity-90"
          >
            <PlusIcon />
            <span>New issue</span>
          </button>
        </div>
      </header>

      <div className="flex flex-1 min-h-0">
        <aside className="hidden md:flex w-60 border-r border-[var(--border)] bg-[var(--sidebar)] p-4 flex-col justify-between gap-6 shrink-0">
          <div className="space-y-6 overflow-y-auto">
            <div className="space-y-1">
              {navItems.map((n) => (
                <button
                  key={n.id}
                  onClick={() => setTab(n.id)}
                  className={`w-full flex items-center justify-between px-3 py-2.5 rounded-xl text-sm font-medium transition-colors ${
                    tab === n.id
                      ? "bg-[var(--card)] text-[var(--fg)] shadow-sm border border-[var(--border)]"
                      : "text-[var(--muted)] hover:text-[var(--fg)] hover:bg-[var(--card)]/50 border border-transparent"
                  }`}
                >
                  <span className="inline-flex items-center gap-2.5">
                    {n.icon}
                    <span>{n.label}</span>
                  </span>
                  {n.badge > 0 && (
                    <span
                      className={`px-2 py-0.5 rounded-full text-xs font-mono ${
                        tab === n.id
                          ? "bg-[var(--primary)] text-[var(--primary-fg)]"
                          : "bg-[var(--card)] border border-[var(--border)] text-[var(--fg)]"
                      }`}
                    >
                      {n.badge}
                    </span>
                  )}
                </button>
              ))}
            </div>

            <div className="space-y-1.5">
              <div className="px-3 flex items-center justify-between">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--muted)]">
                  Workspaces
                </span>
                <button
                  onClick={() => setManagingWorkspaces(true)}
                  className="text-[11px] font-medium text-[var(--link)] hover:underline"
                >
                  Edit
                </button>
              </div>
              <button
                onClick={() => {
                  setWorkspaceId("all");
                  if (tab === "agents" || tab === "settings") setTab("issues");
                }}
                className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-sm transition-colors ${
                  workspaceId === "all"
                    ? "bg-[var(--primary)]/12 text-[var(--primary)] font-medium"
                    : "text-[var(--muted)] hover:text-[var(--fg)] hover:bg-[var(--card)]/50"
                }`}
              >
                <span className="truncate">All Workspaces</span>
                <span className="text-xs font-mono opacity-75">
                  {allIssues.filter((i) => i.status !== "done" && i.status !== "backlog").length}
                </span>
              </button>
              {workspaces.map((w) => {
                const active = workspaceId === w.id;
                const count = openCountByWorkspace.get(w.id) ?? 0;
                return (
                  <button
                    key={w.id}
                    onClick={() => {
                      setWorkspaceId(w.id);
                      if (tab === "inbox" || tab === "agents" || tab === "settings") setTab("issues");
                    }}
                    className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl text-sm transition-colors ${
                      active
                        ? "bg-[var(--primary)]/12 text-[var(--primary)] font-medium"
                        : "text-[var(--muted)] hover:text-[var(--fg)] hover:bg-[var(--card)]/50"
                    }`}
                  >
                    <span className="inline-flex items-center gap-2.5 min-w-0">
                      <span className="w-2 h-2 rounded-full shrink-0" style={{ background: w.color || "#64748b" }} />
                      <span className="truncate">{w.name}</span>
                    </span>
                    <span className="text-xs font-mono opacity-70 shrink-0">{count}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border)] bg-[var(--card)] p-3 space-y-1 text-xs shrink-0">
            <div className="flex items-center justify-between">
              <span className="font-medium">Live Sync</span>
              <span className={`inline-flex items-center gap-1.5 font-mono uppercase ${sseConnected ? "text-[var(--success)]" : "text-[var(--muted)]"}`}>
                <span className={`w-1.5 h-1.5 rounded-full ${sseConnected ? "bg-[var(--success)]" : "bg-[var(--muted)]"}`} />
                {sseConnected ? "SSE" : "Poll"}
              </span>
            </div>
            <div className="text-[var(--muted)]">
              {runtimes.length > 0 ? `MCP + ${runtimes.map((r) => r.kind.toUpperCase()).join(", ")}` : "MCP + Webhooks"}
            </div>
          </div>
        </aside>

        <main className="flex-1 min-w-0 p-4 sm:p-6 lg:p-8 pb-24 md:pb-8 overflow-y-auto">
          <div className="max-w-5xl mx-auto space-y-6">
            <div>
              <h1 className="text-2xl font-bold tracking-tight">{pageTitle}</h1>
              <p className="text-sm text-[var(--muted)] mt-1">{pageSubtitle}</p>
            </div>

            {tab === "inbox" && (
              <InboxView
                items={inbox}
                agentsById={agentsById}
                onOpenIssue={(id, t) => setSelectedIssue({ id, tab: t })}
                onOpenAgentThread={(agentId, threadId) => setDirectChat({ agentId, threadId })}
                onResolveGate={handleResolveGate}
                onDismissAlert={async (key) => {
                  await api.dismissAlert(key);
                  await refreshAll();
                  notify("Alert dismissed");
                }}
                onCreateIssueFromAlert={(item) =>
                  setNewIssueDraft({
                    title: item.title,
                    description: item.body,
                    agentId: item.agent_id,
                  })
                }
                onUpdateIssue={async (id, status, touch) => {
                  await api.updateIssue(id, { ...(status ? { status } : {}), ...(touch ? { touch } : {}) });
                  await refreshAll();
                }}
                onCopy={(txt) => {
                  navigator.clipboard?.writeText(txt).catch(() => {});
                  notify("Copied to clipboard");
                }}
              />
            )}

            {tab === "issues" && (
              <IssuesView
                workspaceId={workspaceId}
                workspaces={workspaces}
                issues={issues}
                agents={agents}
                agentsById={agentsById}
                epicsById={epicsById}
                onOpenIssue={(id, t) => setSelectedIssue({ id, tab: t })}
                onStatusChange={handleStatusChange}
                onNewIssue={() => setNewIssueDraft({})}
              />
            )}

            {tab === "epics" && (
              <EpicsView
                workspaceId={workspaceId}
                workspaces={workspaces}
                goals={goals}
                epics={epics}
                issues={issues}
                agents={agents}
                agentsById={agentsById}
                onOpenIssue={(id, t) => setSelectedIssue({ id, tab: t })}
                onCreateGoal={async (title, target) => {
                  await api.createGoal(workspaceId, title, target);
                  await refreshAll();
                  notify("Goal created");
                }}
                onDeleteGoal={async (goalId) => {
                  await api.deleteGoal(goalId);
                  await refreshAll();
                  notify("Goal deleted");
                }}
                onCreateEpic={async (name, goalId, ownerAgentId) => {
                  await api.createEpic({
                    workspace_id: workspaceId,
                    goal_id: goalId,
                    name,
                    color: "#3b82f6",
                    owner_agent_id: ownerAgentId,
                  });
                  await refreshAll();
                  notify("Epic created");
                }}
                onDeleteEpic={async (epicId) => {
                  await api.deleteEpic(epicId);
                  await refreshAll();
                  notify("Epic deleted");
                }}
              />
            )}

            {tab === "agents" && (
              <AgentsView
                ownerName={auth.owner_name}
                mcpUrlHint={auth.mcp_url_hint || `${window.location.origin}/mcp`}
                agents={agents}
                issues={allIssues}
                workspaces={workspaces}
                runtimes={runtimes}
                onOpenIssue={(id, t) => setSelectedIssue({ id, tab: t })}
                onOpenDirectChat={(agentId) => setDirectChat({ agentId })}
                onStatusChange={handleStatusChange}
                onPromoteToActive={handlePromote}
                onRefresh={refreshAll}
                onNotify={notify}
              />
            )}

            {tab === "settings" && (
              <SettingsView
                auth={auth}
                agents={agents}
                runtimes={runtimes}
                onRefresh={async () => {
                  await Promise.all([checkAuth(), refreshAll()]);
                }}
                onLogout={async () => {
                  await api.logout();
                  await checkAuth();
                }}
                onNotify={notify}
              />
            )}
          </div>
        </main>
      </div>

      {/* Mobile Bottom Nav */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 z-20 border-t border-[var(--border)] bg-[var(--card)]/95 backdrop-blur grid grid-cols-5 py-1.5">
        {navItems.map((n) => (
          <button
            key={n.id}
            onClick={() => setTab(n.id)}
            className={`relative flex flex-col items-center gap-0.5 py-1 text-[11px] font-medium ${
              tab === n.id ? "text-[var(--primary)]" : "text-[var(--muted)]"
            }`}
          >
            {n.icon}
            <span>{n.label}</span>
            {n.badge > 0 && (
              <span className="absolute top-0.5 right-3 min-w-[16px] h-4 px-1 rounded-full bg-[var(--primary)] text-[var(--primary-fg)] text-[10px] font-mono inline-flex items-center justify-center">
                {n.badge}
              </span>
            )}
          </button>
        ))}
      </nav>

      {selectedIssue && (
        <IssueDrawer
          issueId={selectedIssue.id}
          initialTab={selectedIssue.tab}
          ownerName={auth.owner_name}
          agents={agents}
          epics={epics}
          allIssues={allIssues}
          sseTick={sseTick}
          onClose={() => setSelectedIssue(null)}
          onRefresh={refreshAll}
          onDelete={async (id) => {
            await api.deleteIssue(id);
            setSelectedIssue(null);
            await refreshAll();
            notify("Issue deleted");
          }}
          onNotify={notify}
        />
      )}

      {directChat && activeDirectAgent && (
        <DirectChatDrawer
          agent={activeDirectAgent}
          ownerName={auth.owner_name}
          threadId={directChat.threadId}
          sseTick={sseTick}
          onClose={() => setDirectChat(null)}
          onNotify={notify}
        />
      )}

      {newIssueDraft && (
        <NewIssueModal
          workspaces={workspaces}
          defaultWorkspaceId={workspaceId}
          epics={epics}
          agents={agents}
          openIssues={allIssues.filter((i) => i.status !== "done")}
          initialTitle={newIssueDraft.title}
          initialDescription={newIssueDraft.description}
          initialAgentId={newIssueDraft.agentId}
          onClose={() => setNewIssueDraft(null)}
          onCreate={async (payload) => {
            const created = await api.createIssue(payload);
            await refreshAll();
            notify(`Created ${created.key}`);
          }}
        />
      )}

      {managingWorkspaces && (
        <WorkspacesModal
          workspaces={workspaces}
          onClose={() => setManagingWorkspaces(false)}
          onRefresh={refreshAll}
          onNotify={notify}
        />
      )}

      {toast && (
        <div className="fixed bottom-20 md:bottom-6 right-4 z-50 rounded-xl border border-[var(--border)] bg-[var(--card)] px-4 py-2.5 text-xs font-medium shadow-xl max-w-sm">
          {toast}
        </div>
      )}
    </div>
  );
}
