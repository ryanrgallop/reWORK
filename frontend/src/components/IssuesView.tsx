import { useState } from "react";
import { STATUSES, type Agent, type Epic, type Issue, type IssueStatus, type Workspace } from "../types";
import { AgentAvatar } from "./Avatar";
import { PriorityIcon, StatusIcon } from "./Icons";

interface Props {
  workspaceId: string;
  workspaces: Workspace[];
  issues: Issue[];
  agents: Agent[];
  agentsById: Map<string, Agent>;
  epicsById: Map<string, Epic>;
  onOpenIssue: (issueId: string, tab: "details" | "thread") => void;
  onStatusChange: (issueId: string, status: IssueStatus) => void;
  onNewIssue: () => void;
}

const STATUS_LABELS: Record<IssueStatus, string> = {
  backlog: "Backlog",
  todo: "Todo",
  in_progress: "In Progress",
  blocked: "Blocked",
  in_review: "In Review",
  done: "Done",
};

export function IssuesView({
  workspaceId,
  workspaces,
  issues,
  agents,
  agentsById,
  epicsById,
  onOpenIssue,
  onStatusChange,
  onNewIssue,
}: Props) {
  const [view, setView] = useState<"list" | "board" | "backlog">("list");
  const [groupBy, setGroupBy] = useState<"workspace" | "status">("workspace");
  const [assigneeFilter, setAssigneeFilter] = useState<string>("all");

  const filtered = assigneeFilter === "all" ? issues : issues.filter((i) => i.assignee_agent_id === assigneeFilter);
  const activeIssues = filtered.filter((i) => i.status !== "backlog");
  const backlogIssues = filtered.filter((i) => i.status === "backlog");
  const boardStatuses = STATUSES.filter((s) => s.board);

  const effectiveGroupBy = workspaceId === "all" ? groupBy : "status";

  function renderIssueRow(iss: Issue) {
    const agent = iss.assignee_agent_id ? agentsById.get(iss.assignee_agent_id) : null;
    const epic = iss.epic_id ? epicsById.get(iss.epic_id) : null;
    return (
      <div
        key={iss.id}
        className="px-5 py-3.5 flex items-center justify-between gap-4 hover:bg-[var(--surface-subtle)] transition-colors"
      >
        <button
          onClick={() => onOpenIssue(iss.id, "details")}
          className="text-left min-w-0 flex-1 flex items-start gap-3.5"
        >
          <div className="pt-1 shrink-0" title={STATUS_LABELS[iss.status]}>
            <StatusIcon status={iss.status} />
          </div>
          <div className="min-w-0 space-y-1">
            <div
              className={`text-sm font-medium leading-snug ${
                iss.status === "done" ? "line-through text-[var(--muted)]" : "text-[var(--fg)]"
              }`}
            >
              {iss.title}
            </div>
            <div className="flex items-center gap-2.5 flex-wrap text-xs text-[var(--muted)]">
              <span className="inline-flex items-center gap-1">
                <PriorityIcon priority={iss.priority} />
                <span className="font-mono">{iss.key}</span>
              </span>
              {epic && (
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-1.5 h-1.5 rounded-full" style={{ background: epic.color }} />
                  <span className="truncate max-w-[220px]">{epic.name}</span>
                </span>
              )}
              {iss.subissue_total > 0 && (
                <span className="font-mono">
                  {iss.subissue_done}/{iss.subissue_total} sub
                </span>
              )}
              {iss.comment_count > 0 && <span>{iss.comment_count} notes</span>}
              {iss.blocked_by_keys.length > 0 && (
                <span className="font-mono text-[var(--error)]">Blocked by {iss.blocked_by_keys.join(", ")}</span>
              )}
              {iss.status === "blocked" && iss.blocked_by_keys.length === 0 && (
                <span className="text-[var(--error)] font-medium">Blocked</span>
              )}
              {iss.status === "in_progress" && (
                <span className="text-[var(--primary)] font-medium">In progress</span>
              )}
            </div>
          </div>
        </button>

        <div className="flex items-center gap-3 shrink-0">
          {agent && (
            <div className="flex items-center gap-2" title={agent.name}>
              <AgentAvatar agent={agent} size="sm" />
              <span className="hidden sm:inline text-xs text-[var(--muted)] w-20 truncate">{agent.name}</span>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="inline-flex rounded-xl border border-[var(--border)] bg-[var(--card)] p-1 text-xs">
            {(["list", "board", "backlog"] as const).map((mode) => (
              <button
                key={mode}
                onClick={() => setView(mode)}
                className={`px-3.5 py-1.5 rounded-lg font-medium capitalize transition-colors ${
                  view === mode ? "bg-[var(--primary)] text-[var(--primary-fg)] shadow-sm" : "text-[var(--muted)] hover:text-[var(--fg)]"
                }`}
              >
                {mode === "backlog" ? `Backlog (${backlogIssues.length})` : mode}
              </button>
            ))}
          </div>

          {view === "list" && workspaceId === "all" && (
            <div className="inline-flex rounded-xl border border-[var(--border)] bg-[var(--card)] p-1 text-xs">
              <button
                onClick={() => setGroupBy("workspace")}
                className={`px-3 py-1.5 rounded-lg font-medium transition-colors ${
                  groupBy === "workspace" ? "bg-[var(--secondary)] text-[var(--fg)]" : "text-[var(--muted)] hover:text-[var(--fg)]"
                }`}
              >
                By workspace
              </button>
              <button
                onClick={() => setGroupBy("status")}
                className={`px-3 py-1.5 rounded-lg font-medium transition-colors ${
                  groupBy === "status" ? "bg-[var(--secondary)] text-[var(--fg)]" : "text-[var(--muted)] hover:text-[var(--fg)]"
                }`}
              >
                By status
              </button>
            </div>
          )}
        </div>

        <select
          value={assigneeFilter}
          onChange={(e) => setAssigneeFilter(e.target.value)}
          className="rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-xs font-medium text-[var(--fg)]"
        >
          <option value="all">All owners</option>
          {agents.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </select>
      </div>

      {filtered.length === 0 && (
        <div className="card-elevated rounded-2xl p-12 text-center space-y-3">
          <div className="text-base font-semibold">No issues here yet</div>
          <p className="text-sm text-[var(--muted)]">Create your first issue to start tracking work in this workspace.</p>
          <div className="pt-1">
            <button
              onClick={onNewIssue}
              className="min-h-[40px] px-4 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-sm font-medium"
            >
              + New issue
            </button>
          </div>
        </div>
      )}

      {filtered.length > 0 && view === "list" && (
        <div className="space-y-6">
          {activeIssues.length === 0 ? (
            <div className="card-elevated rounded-2xl p-10 text-center text-sm text-[var(--muted)]">
              No active issues. Check Backlog ({backlogIssues.length}) to pull items forward.
            </div>
          ) : effectiveGroupBy === "workspace" ? (
            workspaces.map((ws) => {
              const group = activeIssues.filter((i) => i.workspace_id === ws.id);
              if (group.length === 0) return null;
              return (
                <section key={ws.id} className="card-elevated rounded-2xl overflow-hidden">
                  <div className="px-5 py-3.5 bg-[var(--surface-subtle)] border-b border-[var(--border)] flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: ws.color || "#64748b" }} />
                      <h2 className="text-sm font-semibold">{ws.name}</h2>
                      <span className="text-xs font-mono text-[var(--muted)]">{ws.key}</span>
                    </div>
                    <span className="px-2 py-0.5 rounded-md bg-[var(--card)] border border-[var(--border)] text-xs font-mono text-[var(--muted)]">
                      {group.length}
                    </span>
                  </div>
                  <div className="divide-y divide-[var(--border-subtle)]">{group.map(renderIssueRow)}</div>
                </section>
              );
            })
          ) : (
            boardStatuses.map((st) => {
              const group = activeIssues.filter((i) => i.status === st.id);
              if (group.length === 0) return null;
              return (
                <section key={st.id} className="card-elevated rounded-2xl overflow-hidden">
                  <div className="px-5 py-3.5 bg-[var(--surface-subtle)] border-b border-[var(--border)] flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <StatusIcon status={st.id} />
                      <h2 className="text-sm font-semibold">{st.label}</h2>
                    </div>
                    <span className="px-2 py-0.5 rounded-md bg-[var(--card)] border border-[var(--border)] text-xs font-mono text-[var(--muted)]">
                      {group.length}
                    </span>
                  </div>
                  <div className="divide-y divide-[var(--border-subtle)]">{group.map(renderIssueRow)}</div>
                </section>
              );
            })
          )}
        </div>
      )}

      {filtered.length > 0 && view === "board" && (
        <div className="flex gap-4 overflow-x-auto pb-3 kanban-scroll">
          {boardStatuses.map((col) => {
            const colIssues = filtered.filter((i) => i.status === col.id);
            return (
              <div
                key={col.id}
                className="kanban-col w-[300px] sm:w-[310px] shrink-0 rounded-2xl border border-[var(--border)] bg-[var(--sidebar)] p-3.5 flex flex-col gap-3"
              >
                <div className="flex items-center justify-between px-1 py-0.5">
                  <div className="flex items-center gap-2">
                    <StatusIcon status={col.id} />
                    <span className="text-sm font-semibold">{col.label}</span>
                  </div>
                  <span className="px-2 py-0.5 rounded-md bg-[var(--card)] border border-[var(--border)] text-xs font-mono text-[var(--muted)]">
                    {colIssues.length}
                  </span>
                </div>

                <div className="space-y-3">
                  {colIssues.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-[var(--border)] p-6 text-center text-xs text-[var(--muted)]">
                      Empty
                    </div>
                  ) : (
                    colIssues.map((iss) => {
                      const agent = iss.assignee_agent_id ? agentsById.get(iss.assignee_agent_id) : null;
                      const epic = iss.epic_id ? epicsById.get(iss.epic_id) : null;
                      return (
                        <div key={iss.id} className="card-elevated rounded-xl p-3.5 space-y-3">
                          <button
                            onClick={() => onOpenIssue(iss.id, "details")}
                            className="w-full text-left space-y-1.5"
                          >
                            <div className="flex items-center justify-between gap-2 text-xs text-[var(--muted)]">
                              <span className="inline-flex items-center gap-1.5 font-mono">
                                <PriorityIcon priority={iss.priority} />
                                {iss.key}
                              </span>
                              <AgentAvatar agent={agent} size="sm" />
                            </div>
                            <div className="text-sm font-medium leading-snug">{iss.title}</div>
                            {epic && (
                              <div className="inline-flex items-center gap-1.5 text-xs text-[var(--muted)]">
                                <span className="w-1.5 h-1.5 rounded-full" style={{ background: epic.color }} />
                                <span className="truncate max-w-[200px]">{epic.name}</span>
                              </div>
                            )}
                          </button>
                          <div className="flex items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)] text-xs">
                            <select
                              value={iss.status}
                              onChange={(e) => onStatusChange(iss.id, e.target.value as IssueStatus)}
                              className="rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-xs"
                            >
                              {STATUSES.map((s) => (
                                <option key={s.id} value={s.id}>
                                  {s.label}
                                </option>
                              ))}
                            </select>
                            <button
                              onClick={() => onOpenIssue(iss.id, "thread")}
                              className="text-[var(--link)] font-medium hover:underline"
                            >
                              Thread
                            </button>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {filtered.length > 0 && view === "backlog" && (
        <section className="card-elevated rounded-2xl overflow-hidden">
          <div className="px-5 py-3.5 bg-[var(--surface-subtle)] border-b border-[var(--border)] flex items-center justify-between">
            <h2 className="text-sm font-semibold">Backlog</h2>
            <span className="text-xs font-mono text-[var(--muted)]">{backlogIssues.length}</span>
          </div>
          {backlogIssues.length === 0 ? (
            <div className="p-10 text-center text-sm text-[var(--muted)]">Backlog is empty.</div>
          ) : (
            <div className="divide-y divide-[var(--border-subtle)]">{backlogIssues.map(renderIssueRow)}</div>
          )}
        </section>
      )}
    </div>
  );
}
