import { useState, type FormEvent } from "react";
import type { Agent, Epic, Issue, IssuePriority, IssueStatus, IssueType, Workspace } from "../types";
import { CloseIcon } from "./Icons";

interface Props {
  workspaces: Workspace[];
  defaultWorkspaceId: string;
  epics: Epic[];
  agents: Agent[];
  openIssues: Issue[];
  initialTitle?: string;
  initialDescription?: string;
  initialAgentId?: string | null;
  onClose: () => void;
  onCreate: (payload: {
    workspace_id: string;
    epic_id: string | null;
    title: string;
    description: string;
    issue_type: IssueType;
    priority: IssuePriority;
    status: IssueStatus;
    assignee_agent_id: string | null;
    blocked_by: string[];
  }) => Promise<void>;
}

export function NewIssueModal({
  workspaces,
  defaultWorkspaceId,
  epics,
  agents,
  openIssues,
  initialTitle = "",
  initialDescription = "",
  initialAgentId = null,
  onClose,
  onCreate,
}: Props) {
  const [workspaceId, setWorkspaceId] = useState(
    defaultWorkspaceId !== "all" ? defaultWorkspaceId : workspaces[0]?.id ?? ""
  );
  const [title, setTitle] = useState(initialTitle);
  const [description, setDescription] = useState(initialDescription);
  const [epicId, setEpicId] = useState("");
  const [agentId, setAgentId] = useState(initialAgentId ?? "");
  const [priority, setPriority] = useState<IssuePriority>("P2");
  const [status, setStatus] = useState<IssueStatus>("todo");
  const [issueType, setIssueType] = useState<IssueType>("Task");
  const [blockerId, setBlockerId] = useState("");
  const [saving, setSaving] = useState(false);

  const wsEpics = epics.filter((e) => e.workspace_id === workspaceId);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!title.trim() || !workspaceId || saving) return;
    setSaving(true);
    try {
      await onCreate({
        workspace_id: workspaceId,
        epic_id: epicId || null,
        title: title.trim(),
        description: description.trim(),
        issue_type: issueType,
        priority,
        status,
        assignee_agent_id: agentId || null,
        blocked_by: blockerId ? [blockerId] : [],
      });
      onClose();
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[1px] flex items-end sm:items-center justify-center p-2.5"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <form onSubmit={submit} className="w-full max-w-md rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 space-y-3 shadow-2xl">
        <div className="flex items-center justify-between">
          <span className="text-sm font-semibold">New issue</span>
          <button type="button" onClick={onClose} className="p-1 rounded-lg text-[var(--muted)] hover:text-[var(--fg)]">
            <CloseIcon />
          </button>
        </div>

        <input
          required
          autoFocus
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Issue summary"
          className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
        />

        <textarea
          rows={3}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Details or acceptance criteria (optional)"
          className="w-full rounded-xl border border-[var(--border)] bg-[var(--bg)] p-3 text-xs resize-none"
        />

        <div className="grid grid-cols-2 gap-2">
          <select
            required
            value={workspaceId}
            onChange={(e) => {
              setWorkspaceId(e.target.value);
              setEpicId("");
            }}
            className="min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-xs"
          >
            {workspaces.length === 0 && <option value="">Create a workspace first</option>}
            {workspaces.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>

          <select
            value={agentId}
            onChange={(e) => setAgentId(e.target.value)}
            className="min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-xs"
          >
            <option value="">Unassigned</option>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </div>

        <div className="grid grid-cols-3 gap-2">
          <select
            value={priority}
            onChange={(e) => setPriority(e.target.value as IssuePriority)}
            className="min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
          >
            <option value="P0">P0 Urgent</option>
            <option value="P1">P1 High</option>
            <option value="P2">P2 Normal</option>
            <option value="P3">P3 Low</option>
          </select>

          <select
            value={issueType}
            onChange={(e) => setIssueType(e.target.value as IssueType)}
            className="min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
          >
            <option value="Task">Task</option>
            <option value="Bug">Bug</option>
            <option value="Story">Story</option>
            <option value="Ops">Ops</option>
          </select>

          <select
            value={status}
            onChange={(e) => setStatus(e.target.value as IssueStatus)}
            className="min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
          >
            <option value="todo">Todo</option>
            <option value="backlog">Backlog</option>
            <option value="in_progress">In Progress</option>
          </select>
        </div>

        {wsEpics.length > 0 && (
          <select
            value={epicId}
            onChange={(e) => setEpicId(e.target.value)}
            className="w-full min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-xs"
          >
            <option value="">No epic</option>
            {wsEpics.map((e) => (
              <option key={e.id} value={e.id}>
                {e.key}: {e.name}
              </option>
            ))}
          </select>
        )}

        {openIssues.length > 0 && (
          <select
            value={blockerId}
            onChange={(e) => setBlockerId(e.target.value)}
            className="w-full min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-xs"
          >
            <option value="">No blocker</option>
            {openIssues.map((i) => (
              <option key={i.id} value={i.id}>
                Blocked by {i.key}: {i.title.slice(0, 36)}
              </option>
            ))}
          </select>
        )}

        <button
          type="submit"
          disabled={saving || !workspaceId}
          className="w-full min-h-[42px] rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium disabled:opacity-50"
        >
          {saving ? "Creating..." : "Create issue"}
        </button>
      </form>
    </div>
  );
}
