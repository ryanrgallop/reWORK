import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api";
import { STATUSES, type Agent, type Epic, type Issue, type IssuePriority, type IssueStatus, type IssueType, type ThreadView } from "../types";
import { ChatIcon, CloseIcon, SendIcon, StatusIcon, StopIcon, TrashIcon } from "./Icons";

interface Props {
  issueId: string;
  initialTab: "details" | "thread";
  ownerName: string;
  agents: Agent[];
  epics: Epic[];
  allIssues: Issue[];
  sseTick: number;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onDelete: (issueId: string) => Promise<void>;
  onNotify: (msg: string) => void;
}

export function IssueDrawer({
  issueId,
  initialTab,
  ownerName,
  agents,
  epics,
  allIssues,
  sseTick,
  onClose,
  onRefresh,
  onDelete,
  onNotify,
}: Props) {
  const [issue, setIssue] = useState<Issue | null>(null);
  const [tab, setTab] = useState<"details" | "thread">(initialTab);
  const [thread, setThread] = useState<ThreadView | null>(null);
  const [selectedThreadRecordId, setSelectedThreadRecordId] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [msgText, setMsgText] = useState("");
  const [noteText, setNoteText] = useState("");
  const [newSubTitle, setNewSubTitle] = useState("");
  const [editingMeta, setEditingMeta] = useState(false);
  const [titleDraft, setTitleDraft] = useState("");
  const [descDraft, setDescDraft] = useState("");
  const endRef = useRef<HTMLDivElement>(null);

  const loadIssue = useCallback(async () => {
    try {
      const full = await api.getIssue(issueId);
      setIssue(full);
      setTitleDraft((cur) => (editingMeta ? cur : full.title));
      setDescDraft((cur) => (editingMeta ? cur : full.description));
    } catch {
      // ignore transient error
    }
  }, [issueId, editingMeta]);

  useEffect(() => {
    setTab(initialTab);
    setSelectedThreadRecordId(null);
  }, [issueId, initialTab]);

  useEffect(() => {
    loadIssue();
  }, [loadIssue, sseTick]);

  const agentsById = new Map(agents.map((a) => [a.id, a]));
  const assignee = issue?.assignee_agent_id ? agentsById.get(issue.assignee_agent_id) ?? null : null;
  const canLiveChat = Boolean(assignee && assignee.capabilities.live_chat && assignee.external_agent_id);
  const wsEpics = issue ? epics.filter((e) => e.workspace_id === issue.workspace_id) : [];

  const loadThread = useCallback(async () => {
    if (!issue) return;
    try {
      const data = await api.getIssueThread(issue.id, selectedThreadRecordId);
      setThread(data);
    } catch {
      // keep previous messages
    }
  }, [issue, selectedThreadRecordId]);

  useEffect(() => {
    if (tab !== "thread" || !issue) return;
    if (!canLiveChat && !selectedThreadRecordId) return;
    loadThread();
  }, [tab, issue?.id, canLiveChat, selectedThreadRecordId, sseTick, loadThread]);

  // Only poll while the remote agent is actively running.
  useEffect(() => {
    if (tab !== "thread" || !thread?.busy) return;
    const timer = window.setInterval(loadThread, 2500);
    return () => window.clearInterval(timer);
  }, [tab, thread?.busy, loadThread]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [thread?.messages.length]);

  async function patchIssue(
    patch: Partial<{
      title: string;
      description: string;
      status: IssueStatus;
      assignee_agent_id: string | null;
      priority: IssuePriority;
      issue_type: IssueType;
      epic_id: string | null;
      blocked_by: string[];
    }>
  ) {
    if (!issue) return;
    try {
      const res = await api.updateIssue(issue.id, patch);
      setIssue(res.issue);
      await onRefresh();
      if (res.unblocked_keys.length > 0) {
        onNotify(`${res.issue.key} Done · Unblocked ${res.unblocked_keys.join(", ")}`);
      }
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Update failed");
    }
  }

  async function handleSaveMeta(e: FormEvent) {
    e.preventDefault();
    if (!titleDraft.trim()) return;
    await patchIssue({ title: titleDraft.trim(), description: descDraft });
    setEditingMeta(false);
    onNotify("Issue updated");
  }

  async function handleSend(e?: FormEvent, preset?: string) {
    if (e) e.preventDefault();
    if (!issue) return;
    const text = (preset ?? msgText).trim();
    if (!text || sending) return;
    setSending(true);
    try {
      await api.sendIssueMessage(issue.id, text);
      if (!preset) setMsgText("");
      setSelectedThreadRecordId(null);
      await Promise.all([loadThread(), loadIssue(), onRefresh()]);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to send");
    } finally {
      setSending(false);
    }
  }

  async function handleStop() {
    if (!issue) return;
    await api.stopIssueThread(issue.id);
    onNotify("Sent stop signal to runtime");
    await loadThread();
  }

  async function handleAddNote(e: FormEvent) {
    e.preventDefault();
    if (!issue || !noteText.trim()) return;
    await api.addComment(issue.id, noteText.trim());
    setNoteText("");
    await Promise.all([loadIssue(), onRefresh()]);
    if (assignee && !canLiveChat) {
      onNotify(`Note saved and queued to ${assignee.name}'s MCP inbox`);
    }
  }

  async function handleAddSubissue(e: FormEvent) {
    e.preventDefault();
    if (!issue || !newSubTitle.trim()) return;
    await api.addSubissue(issue.id, newSubTitle.trim());
    setNewSubTitle("");
    await Promise.all([loadIssue(), onRefresh()]);
  }

  async function handleToggleSub(subId: string, done: boolean) {
    await api.updateSubissue(subId, done);
    await Promise.all([loadIssue(), onRefresh()]);
  }

  async function handleDeleteSub(subId: string) {
    await api.deleteSubissue(subId);
    await Promise.all([loadIssue(), onRefresh()]);
  }

  if (!issue) {
    return (
      <div className="fixed inset-0 z-40 bg-black/50 flex items-end sm:items-stretch sm:justify-end" onClick={onClose}>
        <div className="bg-[var(--card)] w-full sm:w-[500px] h-[85vh] sm:h-full p-6 text-xs text-[var(--muted)]">
          Loading issue...
        </div>
      </div>
    );
  }

  const dependents = allIssues.filter((other) => other.blocked_by.includes(issue.id));
  const candidateBlockers = allIssues.filter((other) => other.id !== issue.id && other.status !== "done");
  const isViewingHistory = Boolean(selectedThreadRecordId);

  return (
    <div
      className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[1px] flex items-end sm:items-stretch sm:justify-end"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="bg-[var(--card)] border-t sm:border-t-0 sm:border-l border-[var(--border)] w-full sm:w-[500px] max-h-[92vh] sm:max-h-none sm:h-full rounded-t-3xl sm:rounded-none flex flex-col overflow-hidden shadow-2xl">
        <div className="p-4 border-b border-[var(--border)] space-y-3 shrink-0">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 text-xs text-[var(--muted)]">
                <StatusIcon status={issue.status} />
                <span className="font-mono">{issue.key}</span>
                <span>· {issue.issue_type}</span>
              </div>
              <div className="text-sm font-semibold mt-1 leading-snug">{issue.title}</div>
            </div>
            <button onClick={onClose} className="p-1.5 rounded-lg border border-[var(--border)] text-[var(--muted)] hover:text-[var(--fg)]">
              <CloseIcon />
            </button>
          </div>

          <div className="flex items-center justify-between gap-2">
            <div className="inline-flex rounded-xl border border-[var(--border)] bg-[var(--bg)] p-0.5 text-xs">
              <button
                onClick={() => setTab("details")}
                className={`px-3 py-1.5 rounded-lg font-medium ${
                  tab === "details" ? "bg-[var(--primary)] text-[var(--primary-fg)] shadow-sm" : "text-[var(--muted)]"
                }`}
              >
                Details
              </button>
              <button
                onClick={() => setTab("thread")}
                className={`px-3 py-1.5 rounded-lg font-medium ${
                  tab === "thread" ? "bg-[var(--primary)] text-[var(--primary-fg)] shadow-sm" : "text-[var(--muted)]"
                }`}
              >
                Live Thread
              </button>
            </div>
            {tab === "details" && (
              <button
                onClick={() => {
                  setTitleDraft(issue.title);
                  setDescDraft(issue.description);
                  setEditingMeta((v) => !v);
                }}
                className="text-xs font-medium text-[var(--link)] hover:underline"
              >
                {editingMeta ? "Cancel edit" : "Edit title & description"}
              </button>
            )}
          </div>
        </div>

        <div className="p-4 overflow-y-auto flex-1">
          {tab === "details" ? (
            <div className="space-y-4">
              {editingMeta && (
                <form onSubmit={handleSaveMeta} className="space-y-2.5 rounded-xl border border-[var(--border)] bg-[var(--surface-subtle)] p-3">
                  <input
                    required
                    value={titleDraft}
                    onChange={(e) => setTitleDraft(e.target.value)}
                    className="w-full min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs font-medium"
                  />
                  <textarea
                    rows={4}
                    value={descDraft}
                    onChange={(e) => setDescDraft(e.target.value)}
                    placeholder="Description / acceptance criteria..."
                    className="w-full rounded-xl border border-[var(--border)] bg-[var(--bg)] p-2.5 text-xs"
                  />
                  <button
                    type="submit"
                    className="min-h-[34px] px-3.5 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium"
                  >
                    Save changes
                  </button>
                </form>
              )}

              <div className="grid grid-cols-3 gap-2">
                <label className="space-y-1 text-xs">
                  <span className="text-[var(--muted)]">Status</span>
                  <select
                    value={issue.status}
                    onChange={(e) => patchIssue({ status: e.target.value as IssueStatus })}
                    className="w-full min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                  >
                    {STATUSES.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1 text-xs">
                  <span className="text-[var(--muted)]">Assignee</span>
                  <select
                    value={issue.assignee_agent_id ?? ""}
                    onChange={(e) => patchIssue({ assignee_agent_id: e.target.value || null })}
                    className="w-full min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                  >
                    <option value="">Unassigned</option>
                    {agents.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1 text-xs">
                  <span className="text-[var(--muted)]">Priority</span>
                  <select
                    value={issue.priority}
                    onChange={(e) => patchIssue({ priority: e.target.value as IssuePriority })}
                    className="w-full min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                  >
                    {(["P0", "P1", "P2", "P3"] as const).map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <label className="space-y-1 text-xs">
                  <span className="text-[var(--muted)]">Type</span>
                  <select
                    value={issue.issue_type}
                    onChange={(e) => patchIssue({ issue_type: e.target.value as IssueType })}
                    className="w-full min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                  >
                    {(["Task", "Bug", "Story", "Ops"] as const).map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1 text-xs">
                  <span className="text-[var(--muted)]">Epic</span>
                  <select
                    value={issue.epic_id ?? ""}
                    onChange={(e) => patchIssue({ epic_id: e.target.value || null })}
                    className="w-full min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                  >
                    <option value="">No epic</option>
                    {wsEpics.map((ep) => (
                      <option key={ep.id} value={ep.id}>
                        {ep.key}: {ep.name}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="block space-y-1 text-xs">
                <span className="text-[var(--muted)]">Blocker</span>
                <select
                  value={issue.blocked_by[0] ?? ""}
                  onChange={(e) => patchIssue({ blocked_by: e.target.value ? [e.target.value] : [] })}
                  className="w-full min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                >
                  <option value="">None</option>
                  {candidateBlockers.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.key}: {b.title.slice(0, 44)}
                    </option>
                  ))}
                </select>
              </label>

              {dependents.length > 0 && (
                <div className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-3 text-xs space-y-1">
                  <div className="text-[var(--muted)]">Auto-unblocks when Done:</div>
                  {dependents.map((d) => (
                    <div key={d.id} className="font-mono">
                      {d.key} · {d.title}
                    </div>
                  ))}
                </div>
              )}

              {!editingMeta && (
                <div className="space-y-1.5">
                  <div className="text-xs font-medium text-[var(--muted)]">Description</div>
                  <div className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-3 text-xs leading-relaxed whitespace-pre-wrap">
                    {issue.description || "No description yet."}
                  </div>
                </div>
              )}

              <div className="space-y-2">
                <div className="text-xs font-medium text-[var(--muted)]">
                  Sub-issues ({issue.subissues.filter((s) => s.done).length}/{issue.subissues.length})
                </div>
                {issue.subissues.length > 0 && (
                  <div className="rounded-xl border border-[var(--border)] bg-[var(--bg)] divide-y divide-[var(--border)] overflow-hidden">
                    {issue.subissues.map((s) => (
                      <div key={s.id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                        <label className="flex items-center gap-2.5 cursor-pointer min-w-0 flex-1">
                          <input
                            type="checkbox"
                            checked={s.done}
                            onChange={() => handleToggleSub(s.id, !s.done)}
                            className="accent-[var(--primary)]"
                          />
                          <span className={s.done ? "line-through text-[var(--muted)]" : ""}>{s.title}</span>
                        </label>
                        <button
                          onClick={() => handleDeleteSub(s.id)}
                          className="p-1 text-[var(--muted)] hover:text-[var(--error)]"
                          title="Delete sub-issue"
                        >
                          <TrashIcon />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                <form onSubmit={handleAddSubissue} className="flex gap-2">
                  <input
                    value={newSubTitle}
                    onChange={(e) => setNewSubTitle(e.target.value)}
                    placeholder="Add sub-issue..."
                    className="flex-1 min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
                  />
                  <button type="submit" className="min-h-[38px] px-3 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium">
                    Add
                  </button>
                </form>
              </div>

              <div className="space-y-2">
                <div className="text-xs font-medium text-[var(--muted)]">
                  Notes &amp; Activity ({issue.comments.length})
                </div>
                {issue.comments.length > 0 && (
                  <div className="space-y-2">
                    {issue.comments.map((c) => {
                      const authorLabel =
                        c.author_type === "system"
                          ? "Board"
                          : c.author_agent_id
                            ? agentsById.get(c.author_agent_id)?.name ?? c.author_agent_id
                            : ownerName;
                      return (
                        <div key={c.id} className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-2.5 space-y-1 text-xs">
                          <div className="font-medium text-[var(--muted)]">{authorLabel}</div>
                          <div className="whitespace-pre-wrap leading-relaxed">{c.body}</div>
                        </div>
                      );
                    })}
                  </div>
                )}
                <form onSubmit={handleAddNote} className="flex gap-2">
                  <input
                    value={noteText}
                    onChange={(e) => setNoteText(e.target.value)}
                    placeholder={
                      assignee && !canLiveChat
                        ? `Post note (notifies ${assignee.name} via MCP/webhook)...`
                        : "Add durable board note..."
                    }
                    className="flex-1 min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
                  />
                  <button type="submit" className="min-h-[38px] px-3 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium">
                    Post
                  </button>
                </form>
              </div>

              <div className="flex gap-2 pt-2">
                {canLiveChat && (
                  <button
                    onClick={() => setTab("thread")}
                    className="min-h-[42px] flex-1 inline-flex items-center justify-center gap-1.5 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium text-[var(--link)] hover:bg-[var(--secondary)]"
                  >
                    <ChatIcon />
                    <span>Live thread</span>
                  </button>
                )}
                {issue.status !== "done" && (
                  <button
                    onClick={() => patchIssue({ status: "done" })}
                    className="min-h-[42px] flex-1 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium"
                  >
                    Mark Done
                  </button>
                )}
              </div>

              <div className="pt-2 border-t border-[var(--border)] flex justify-end">
                <button onClick={() => onDelete(issue.id)} className="text-xs text-[var(--error)] hover:underline">
                  Delete issue
                </button>
              </div>
            </div>
          ) : (
            <div className="flex flex-col h-[55vh] sm:h-full">
              {issue.threads.length > 1 && (
                <div className="pb-2 mb-2 border-b border-[var(--border)] flex items-center gap-2 text-xs">
                  <span className="text-[var(--muted)]">Thread:</span>
                  <select
                    value={selectedThreadRecordId ?? ""}
                    onChange={(e) => setSelectedThreadRecordId(e.target.value || null)}
                    className="flex-1 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-xs"
                  >
                    <option value="">Active ({assignee?.name ?? "current"})</option>
                    {issue.threads.map((t) => (
                      <option key={t.id} value={t.id}>
                        {agentsById.get(t.agent_id)?.name ?? t.agent_id} ({t.runtime_kind}:{t.external_thread_id.slice(0, 8)}) [{t.status}]
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {!assignee && !isViewingHistory ? (
                <div className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-6 text-center text-xs text-[var(--muted)]">
                  Assign an agent seat on the Details tab to message on {issue.key}.
                </div>
              ) : !canLiveChat && !isViewingHistory ? (
                <div className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-6 text-center text-xs text-[var(--muted)] space-y-2">
                  <div>
                    {assignee?.name} uses MCP/webhooks (runtime <span className="font-mono">{assignee?.runtime}</span>) without a live chat hub.
                  </div>
                  <div>Post a note on the Details tab to enqueue an event into their MCP inbox and fire configured webhooks.</div>
                </div>
              ) : (
                <>
                  <div className="flex items-center justify-between pb-2.5 mb-2.5 border-b border-[var(--border)] text-xs text-[var(--muted)]">
                    <span className="inline-flex items-center gap-1.5 truncate">
                      <span className={`w-2 h-2 rounded-full ${thread?.busy ? "bg-[var(--success)] pulse-dot" : "bg-[var(--muted)]/50"}`} />
                      <span className="font-mono truncate">
                        {thread?.thread_id ? `${thread.runtime}:${thread.thread_id.slice(0, 12)}` : `New ${assignee?.runtime ?? ""} thread`}
                      </span>
                    </span>
                    {!isViewingHistory && thread?.busy && thread.capabilities.stop_run && (
                      <button
                        onClick={handleStop}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg border border-red-500/40 text-[var(--error)]"
                      >
                        <StopIcon />
                        <span>Stop</span>
                      </button>
                    )}
                  </div>

                  <div className="flex-1 overflow-y-auto space-y-3 pr-1">
                    {!thread || thread.messages.length === 0 ? (
                      <div className="text-xs text-[var(--muted)] text-center py-10">
                        No messages yet. Send one below to open a bound {assignee?.runtime} thread for {assignee?.name}.
                      </div>
                    ) : (
                      thread.messages.map((m) => (
                        <div key={m.id} className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}>
                          {m.role === "system" ? (
                            <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-subtle)] px-2.5 py-1 text-[11px] font-mono text-[var(--muted)]">
                              [{m.kind}] {m.text}
                            </div>
                          ) : (
                            <>
                              <div
                                className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed whitespace-pre-wrap break-words ${
                                  m.role === "user"
                                    ? "bg-[var(--primary)] text-[var(--primary-fg)] rounded-br-sm"
                                    : "bg-[var(--bg)] border border-[var(--border)] rounded-bl-sm"
                                }`}
                              >
                                {m.text}
                              </div>
                              <span className="text-[11px] text-[var(--muted)] mt-1 px-1">
                                {m.role === "user" ? ownerName : agentsById.get(thread.agent_id)?.name ?? assignee?.name ?? "Agent"}
                              </span>
                            </>
                          )}
                        </div>
                      ))
                    )}
                    {thread?.busy && (
                      <div className="flex items-center gap-2 text-xs text-[var(--muted)]">
                        <span className="pulse-dot w-2 h-2 rounded-full bg-[var(--primary)]" />
                        <span>{assignee?.name} is working...</span>
                      </div>
                    )}
                    <div ref={endRef} />
                  </div>

                  {!isViewingHistory && (
                    <>
                      <div className="flex gap-1.5 pt-2 overflow-x-auto no-scrollbar">
                        <button
                          type="button"
                          onClick={() => handleSend(undefined, "Status update?")}
                          className="shrink-0 px-2.5 py-1 rounded-full border border-[var(--border)] bg-[var(--bg)] text-xs text-[var(--muted)] hover:text-[var(--fg)]"
                        >
                          Status update?
                        </button>
                        <button
                          type="button"
                          onClick={() => handleSend(undefined, "What is blocking this?")}
                          className="shrink-0 px-2.5 py-1 rounded-full border border-[var(--border)] bg-[var(--bg)] text-xs text-[var(--muted)] hover:text-[var(--fg)]"
                        >
                          What is blocking this?
                        </button>
                      </div>

                      <form onSubmit={handleSend} className="pt-2.5 flex gap-2 shrink-0">
                        <input
                          value={msgText}
                          onChange={(e) => setMsgText(e.target.value)}
                          placeholder={`Message ${assignee?.name}...`}
                          className="flex-1 min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
                        />
                        <button
                          type="submit"
                          disabled={sending}
                          className="min-h-[42px] px-3.5 inline-flex items-center rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium disabled:opacity-50"
                        >
                          <SendIcon />
                        </button>
                      </form>
                    </>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
