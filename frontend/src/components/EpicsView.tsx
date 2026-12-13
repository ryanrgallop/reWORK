import { useState, type FormEvent } from "react";
import type { Agent, Epic, Goal, Issue, Workspace } from "../types";
import { AgentAvatar } from "./Avatar";
import { PlusIcon, StatusIcon, TrashIcon } from "./Icons";

interface Props {
  workspaceId: string;
  workspaces: Workspace[];
  goals: Goal[];
  epics: Epic[];
  issues: Issue[];
  agents: Agent[];
  agentsById: Map<string, Agent>;
  onOpenIssue: (issueId: string, tab: "details" | "thread") => void;
  onCreateGoal: (title: string, target: string) => Promise<void>;
  onDeleteGoal: (goalId: string) => Promise<void>;
  onCreateEpic: (name: string, goalId: string | null, ownerAgentId: string | null) => Promise<void>;
  onDeleteEpic: (epicId: string) => Promise<void>;
}

export function EpicsView({
  workspaceId,
  goals,
  epics,
  issues,
  agents,
  agentsById,
  onOpenIssue,
  onCreateGoal,
  onDeleteGoal,
  onCreateEpic,
  onDeleteEpic,
}: Props) {
  const [addingGoal, setAddingGoal] = useState(false);
  const [goalTitle, setGoalTitle] = useState("");
  const [goalTarget, setGoalTarget] = useState("");

  const [addingEpicForGoal, setAddingEpicForGoal] = useState<string | null>(null);
  const [epicName, setEpicName] = useState("");
  const [epicOwner, setEpicOwner] = useState("");

  const canCreate = workspaceId !== "all";

  async function submitGoal(e: FormEvent) {
    e.preventDefault();
    if (!goalTitle.trim()) return;
    await onCreateGoal(goalTitle.trim(), goalTarget.trim());
    setGoalTitle("");
    setGoalTarget("");
    setAddingGoal(false);
  }

  async function submitEpic(e: FormEvent, goalId: string | null) {
    e.preventDefault();
    if (!epicName.trim()) return;
    await onCreateEpic(epicName.trim(), goalId, epicOwner || null);
    setEpicName("");
    setEpicOwner("");
    setAddingEpicForGoal(null);
  }

  const unassignedEpics = epics.filter((ep) => !ep.goal_id || !goals.some((g) => g.id === ep.goal_id));

  function renderEpicCard(ep: Epic) {
    const epIssues = issues.filter((i) => i.epic_id === ep.id);
    const epDone = epIssues.filter((i) => i.status === "done").length;
    const epActive = epIssues.filter((i) => i.status === "in_progress" || i.status === "in_review").length;
    const epBlocked = epIssues.filter((i) => i.status === "blocked").length;
    const total = epIssues.length || 1;
    const owner = ep.owner_agent_id ? agentsById.get(ep.owner_agent_id) : null;

    return (
      <div key={ep.id} className="card-elevated rounded-2xl overflow-hidden flex flex-col">
        <div className="h-1 w-full" style={{ background: ep.color }} />
        <div className="p-5 space-y-4 flex-1 flex flex-col">
          <div className="flex items-start justify-between gap-3">
            <div className="space-y-1 min-w-0">
              <div className="text-xs font-mono text-[var(--muted)]">{ep.key}</div>
              <h3 className="text-base font-semibold leading-snug">{ep.name}</h3>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <span className="px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--surface-subtle)] text-xs font-mono text-[var(--muted)]">
                {epDone}/{epIssues.length}
              </span>
              <button
                onClick={() => onDeleteEpic(ep.id)}
                title="Delete epic"
                className="p-1.5 rounded-lg text-[var(--muted)] hover:text-[var(--error)] hover:bg-[var(--secondary)]"
              >
                <TrashIcon />
              </button>
            </div>
          </div>

          <div className="flex items-center justify-between gap-3">
            {owner ? (
              <div className="flex items-center gap-2 text-xs text-[var(--muted)]">
                <AgentAvatar agent={owner} size="sm" />
                <span>Lead: {owner.name}</span>
              </div>
            ) : (
              <span className="text-xs text-[var(--muted)]">No lead assigned</span>
            )}
            <div className="w-28 h-1.5 rounded-full bg-[var(--secondary)] overflow-hidden flex gap-0.5">
              {epDone > 0 && <div className="h-full bg-[var(--success)]" style={{ width: `${(epDone / total) * 100}%` }} />}
              {epActive > 0 && <div className="h-full bg-[var(--primary)]" style={{ width: `${(epActive / total) * 100}%` }} />}
              {epBlocked > 0 && <div className="h-full bg-[var(--error)]" style={{ width: `${(epBlocked / total) * 100}%` }} />}
            </div>
          </div>

          <div className="divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)] pt-1">
            {epIssues.length === 0 ? (
              <div className="py-4 text-xs text-[var(--muted)]">No issues in this epic yet.</div>
            ) : (
              epIssues.map((iss) => {
                const assignee = iss.assignee_agent_id ? agentsById.get(iss.assignee_agent_id) : null;
                return (
                  <button
                    key={iss.id}
                    onClick={() => onOpenIssue(iss.id, "details")}
                    className="w-full text-left py-2.5 flex items-center justify-between gap-3 hover:text-[var(--link)] transition-colors"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <StatusIcon status={iss.status} />
                      <span className={`text-sm truncate ${iss.status === "done" ? "line-through text-[var(--muted)]" : ""}`}>
                        {iss.title}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <span className="text-xs font-mono text-[var(--muted)] hidden sm:inline">{iss.key}</span>
                      <AgentAvatar agent={assignee} size="sm" />
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      {canCreate && (
        <div className="flex items-center justify-end gap-2.5">
          <button
            onClick={() => setAddingGoal((v) => !v)}
            className="min-h-[36px] inline-flex items-center gap-1.5 px-3.5 rounded-xl border border-[var(--border)] bg-[var(--card)] text-xs font-medium hover:bg-[var(--secondary)]"
          >
            <PlusIcon />
            <span>New Goal</span>
          </button>
          <button
            onClick={() => setAddingEpicForGoal("__standalone__")}
            className="min-h-[36px] inline-flex items-center gap-1.5 px-3.5 rounded-xl border border-[var(--border)] bg-[var(--card)] text-xs font-medium hover:bg-[var(--secondary)]"
          >
            <PlusIcon />
            <span>New Epic</span>
          </button>
        </div>
      )}

      {addingGoal && (
        <form onSubmit={submitGoal} className="card-elevated rounded-2xl p-5 space-y-3 max-w-lg">
          <div className="text-sm font-semibold">New goal</div>
          <input
            required
            value={goalTitle}
            onChange={(e) => setGoalTitle(e.target.value)}
            placeholder="Goal title"
            className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3.5 text-sm"
          />
          <input
            value={goalTarget}
            onChange={(e) => setGoalTarget(e.target.value)}
            placeholder="Target outcome (optional)"
            className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3.5 text-sm"
          />
          <div className="flex gap-2.5">
            <button type="submit" className="min-h-[38px] px-4 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-sm font-medium">
              Save goal
            </button>
            <button type="button" onClick={() => setAddingGoal(false)} className="min-h-[38px] px-3.5 rounded-xl border border-[var(--border)] text-sm">
              Cancel
            </button>
          </div>
        </form>
      )}

      {addingEpicForGoal !== null && (
        <form
          onSubmit={(e) => submitEpic(e, addingEpicForGoal === "__standalone__" ? null : addingEpicForGoal)}
          className="card-elevated rounded-2xl p-5 space-y-3 max-w-lg"
        >
          <div className="text-sm font-semibold">New epic</div>
          <input
            required
            value={epicName}
            onChange={(e) => setEpicName(e.target.value)}
            placeholder="Epic name"
            className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3.5 text-sm"
          />
          <select
            value={epicOwner}
            onChange={(e) => setEpicOwner(e.target.value)}
            className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-sm"
          >
            <option value="">Unassigned lead</option>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
          <div className="flex gap-2.5">
            <button type="submit" className="min-h-[38px] px-4 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-sm font-medium">
              Save epic
            </button>
            <button type="button" onClick={() => setAddingEpicForGoal(null)} className="min-h-[38px] px-3.5 rounded-xl border border-[var(--border)] text-sm">
              Cancel
            </button>
          </div>
        </form>
      )}

      {goals.length === 0 && epics.length === 0 && (
        <div className="card-elevated rounded-2xl p-12 text-center space-y-2">
          <div className="text-base font-semibold">No goals or epics yet</div>
          <p className="text-sm text-[var(--muted)]">
            {canCreate ? "Add a Goal or Epic above to group issues in this workspace." : "Select a workspace to add goals and epics."}
          </p>
        </div>
      )}

      {goals.map((g) => {
        const gEpics = epics.filter((e) => e.goal_id === g.id);
        const gIssues = issues.filter((i) => gEpics.some((e) => e.id === i.epic_id));
        const done = gIssues.filter((i) => i.status === "done").length;

        return (
          <section key={g.id} className="space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold">{g.title}</h2>
                {g.target && <p className="text-sm text-[var(--muted)] mt-0.5">{g.target}</p>}
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <span className="px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--card)] text-xs font-mono text-[var(--muted)]">
                  {done}/{gIssues.length}
                </span>
                {canCreate && (
                  <button
                    onClick={() => setAddingEpicForGoal(g.id)}
                    className="px-3 py-1 rounded-lg border border-[var(--border)] bg-[var(--card)] text-xs font-medium hover:bg-[var(--secondary)]"
                  >
                    + Epic
                  </button>
                )}
                <button
                  onClick={() => onDeleteGoal(g.id)}
                  title="Delete goal"
                  className="p-1.5 rounded-lg text-[var(--muted)] hover:text-[var(--error)] hover:bg-[var(--secondary)]"
                >
                  <TrashIcon />
                </button>
              </div>
            </div>
            {gEpics.length > 0 && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">{gEpics.map(renderEpicCard)}</div>
            )}
          </section>
        );
      })}

      {unassignedEpics.length > 0 && (
        <section className="space-y-4">
          {goals.length > 0 && <h2 className="text-sm font-semibold text-[var(--muted)]">Standalone Epics</h2>}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">{unassignedEpics.map(renderEpicCard)}</div>
        </section>
      )}
    </div>
  );
}
