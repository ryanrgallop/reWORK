import { useState } from "react";
import type { Agent, InboxItem, IssueStatus } from "../types";
import { AgentAvatar } from "./Avatar";
import { ChatIcon, CopyIcon, InboxIcon } from "./Icons";

export interface GateResolvePayload {
  option_index?: number;
  reply?: string;
  next_status?: IssueStatus;
  silent?: boolean;
}

interface Props {
  items: InboxItem[];
  agentsById: Map<string, Agent>;
  onOpenIssue: (issueId: string, tab: "details" | "thread") => void;
  onOpenAgentThread: (agentId: string, threadId?: string | null) => void;
  onResolveGate: (gateId: string, payload: GateResolvePayload) => Promise<void> | void;
  onDismissAlert: (alertKey: string) => void;
  onCreateIssueFromAlert: (item: InboxItem) => void;
  onUpdateIssue: (issueId: string, status?: IssueStatus, touch?: boolean) => void;
  onCopy: (text: string) => void;
}

function accentFor(item: InboxItem): string {
  if (item.source === "runtime_alert") return "var(--error)";
  if (item.source === "bot_gate") return "var(--warning)";
  if (item.source === "board_review") return "var(--success)";
  return "var(--muted)";
}

export function InboxView({
  items,
  agentsById,
  onOpenIssue,
  onOpenAgentThread,
  onResolveGate,
  onDismissAlert,
  onCreateIssueFromAlert,
  onUpdateIssue,
  onCopy,
}: Props) {
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  async function submitGate(itemId: string, payload: GateResolvePayload) {
    const gateId = itemId.replace(/^gate:/, "");
    setBusyId(itemId);
    try {
      await onResolveGate(gateId, payload);
      setDrafts((prev) => {
        if (!(itemId in prev)) return prev;
        const next = { ...prev };
        delete next[itemId];
        return next;
      });
    } finally {
      setBusyId(null);
    }
  }

  if (items.length === 0) {
    return (
      <div className="card-elevated rounded-2xl p-12 text-center space-y-3 max-w-xl">
        <div className="inline-flex items-center justify-center w-11 h-11 rounded-full bg-green-500/15 text-[var(--success)] mx-auto">
          <InboxIcon />
        </div>
        <div className="text-base font-semibold">Inbox clear</div>
        <p className="text-sm text-[var(--muted)]">
          No open decisions, runtime alerts, reviews, or stale issues right now.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-5 max-w-3xl">
      {items.map((item) => {
        const agent = item.agent_id ? agentsById.get(item.agent_id) : null;
        return (
          <article key={item.id} className="card-elevated rounded-2xl overflow-hidden flex">
            <div className="w-1.5 shrink-0" style={{ background: accentFor(item) }} />
            <div className="flex-1 p-5 sm:p-6 space-y-4 min-w-0">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 min-w-0">
                  <AgentAvatar agent={agent} size="sm" />
                  <div className="flex items-center gap-2 flex-wrap text-xs min-w-0">
                    <span className="font-semibold text-[var(--fg)]">{item.kind}</span>
                    {item.issue_key && item.issue_id && (
                      <>
                        <span className="text-[var(--muted)]">·</span>
                        <button
                          onClick={() => onOpenIssue(item.issue_id!, "details")}
                          className="font-mono text-[var(--link)] hover:underline"
                        >
                          {item.issue_key}
                        </button>
                      </>
                    )}
                    {agent && <span className="text-[var(--muted)]">· {agent.name}</span>}
                  </div>
                </div>

                {(item.issue_id || item.agent_id) && (
                  <button
                    onClick={() => {
                      if (item.issue_id) onOpenIssue(item.issue_id, "thread");
                      else if (item.agent_id) onOpenAgentThread(item.agent_id, item.thread_id);
                    }}
                    className="shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium text-[var(--link)] hover:bg-[var(--secondary)]"
                  >
                    <ChatIcon />
                    <span>Thread</span>
                  </button>
                )}
              </div>

              <div className="space-y-2">
                <h2 className="text-base font-semibold leading-snug">{item.title}</h2>
                {item.body && (
                  <p className="text-sm text-[var(--muted)] leading-relaxed whitespace-pre-wrap">{item.body}</p>
                )}
              </div>

              {item.command && (
                <div className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-3.5 space-y-2.5">
                  <pre className="text-xs font-mono overflow-x-auto whitespace-pre-wrap break-all m-0">{item.command}</pre>
                  <button
                    onClick={() => onCopy(item.command!)}
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--link)] hover:underline"
                  >
                    <CopyIcon />
                    <span>Copy command</span>
                  </button>
                </div>
              )}

              <div className="space-y-3 pt-1">
                <div className="flex flex-wrap items-center gap-2.5">
                  {item.source === "bot_gate" && (
                    <>
                      {item.options.map((opt, idx) => (
                        <button
                          key={opt.label}
                          disabled={busyId === item.id}
                          onClick={() => submitGate(item.id, { option_index: idx })}
                          className={`min-h-[40px] px-4 py-2 rounded-xl text-sm font-medium border transition-opacity disabled:opacity-50 ${
                            idx === 0
                              ? "bg-[var(--primary)] text-[var(--primary-fg)] border-transparent hover:opacity-90"
                              : "bg-[var(--bg)] text-[var(--fg)] border-[var(--border)] hover:bg-[var(--secondary)]"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                      <button
                        disabled={busyId === item.id}
                        onClick={() => submitGate(item.id, { silent: true, reply: "Dismissed" })}
                        className="min-h-[40px] px-3.5 py-2 rounded-xl text-sm font-medium text-[var(--muted)] hover:text-[var(--fg)] hover:bg-[var(--secondary)] disabled:opacity-50"
                        title="Clear from Inbox without messaging the agent"
                      >
                        Dismiss
                      </button>
                    </>
                  )}

                  {item.source === "runtime_alert" && (
                    <>
                      <button
                        onClick={() => onCreateIssueFromAlert(item)}
                        className="min-h-[40px] px-4 py-2 rounded-xl text-sm font-medium bg-[var(--primary)] text-[var(--primary-fg)] hover:opacity-90"
                      >
                        Create issue
                      </button>
                      <button
                        onClick={() => onDismissAlert(item.id.replace(/^alert:/, ""))}
                        className="min-h-[40px] px-4 py-2 rounded-xl text-sm font-medium border border-[var(--border)] bg-[var(--bg)] hover:bg-[var(--secondary)]"
                      >
                        Dismiss
                      </button>
                    </>
                  )}

                  {item.source === "board_review" && item.issue_id && (
                    <>
                      <button
                        onClick={() => onUpdateIssue(item.issue_id!, "done")}
                        className="min-h-[40px] px-4 py-2 rounded-xl text-sm font-medium bg-[var(--primary)] text-[var(--primary-fg)] hover:opacity-90"
                      >
                        Approve &amp; Done
                      </button>
                      <button
                        onClick={() => onUpdateIssue(item.issue_id!, "in_progress")}
                        className="min-h-[40px] px-4 py-2 rounded-xl text-sm font-medium border border-[var(--border)] bg-[var(--bg)] hover:bg-[var(--secondary)]"
                      >
                        Send back
                      </button>
                    </>
                  )}

                  {item.source === "board_stale" && item.issue_id && (
                    <>
                      <button
                        onClick={() => onUpdateIssue(item.issue_id!, undefined, true)}
                        className="min-h-[40px] px-4 py-2 rounded-xl text-sm font-medium bg-[var(--primary)] text-[var(--primary-fg)] hover:opacity-90"
                      >
                        Keep active
                      </button>
                      <button
                        onClick={() => onUpdateIssue(item.issue_id!, "backlog")}
                        className="min-h-[40px] px-4 py-2 rounded-xl text-sm font-medium border border-[var(--border)] bg-[var(--bg)] hover:bg-[var(--secondary)]"
                      >
                        Backlog
                      </button>
                      <button
                        onClick={() => onUpdateIssue(item.issue_id!, "done")}
                        className="min-h-[40px] px-4 py-2 rounded-xl text-sm font-medium border border-[var(--border)] bg-[var(--bg)] hover:bg-[var(--secondary)]"
                      >
                        Close
                      </button>
                    </>
                  )}
                </div>

                {item.source === "bot_gate" && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const text = (drafts[item.id] ?? "").trim();
                      if (!text || busyId === item.id) return;
                      submitGate(item.id, { reply: text, next_status: "in_progress" });
                    }}
                    className="flex items-center gap-2"
                  >
                    <input
                      type="text"
                      value={drafts[item.id] ?? ""}
                      onChange={(e) => setDrafts((prev) => ({ ...prev, [item.id]: e.target.value }))}
                      placeholder="Or reply with your own call..."
                      disabled={busyId === item.id}
                      className="flex-1 min-w-0 min-h-[38px] px-3 py-1.5 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-sm text-[var(--fg)] placeholder:text-[var(--muted)] focus:outline-none focus:ring-2 focus:ring-[var(--primary)]/40"
                    />
                    <button
                      type="submit"
                      disabled={busyId === item.id || !(drafts[item.id] ?? "").trim()}
                      className="shrink-0 min-h-[38px] px-3.5 py-1.5 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-sm font-medium text-[var(--fg)] hover:bg-[var(--secondary)] disabled:opacity-40"
                    >
                      Send
                    </button>
                  </form>
                )}
              </div>
            </div>
          </article>
        );
      })}
    </div>
  );
}
