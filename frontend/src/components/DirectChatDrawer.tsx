import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api";
import type { Agent, ThreadView } from "../types";
import { AgentAvatar } from "./Avatar";
import { CloseIcon, SendIcon, StopIcon } from "./Icons";

interface Props {
  agent: Agent;
  ownerName: string;
  threadId?: string | null;
  sseTick: number;
  onClose: () => void;
  onNotify: (msg: string) => void;
}

export function DirectChatDrawer({ agent, ownerName, threadId, sseTick, onClose, onNotify }: Props) {
  const [activeThreadId, setActiveThreadId] = useState<string | null | undefined>(threadId);
  const [thread, setThread] = useState<ThreadView | null>(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setActiveThreadId(threadId);
  }, [agent.id, threadId]);

  const load = useCallback(async () => {
    try {
      const data = await api.getAgentThread(agent.id, activeThreadId);
      setThread(data);
    } catch {
      // keep previous state on transient hiccup
    }
  }, [agent.id, activeThreadId]);

  useEffect(() => {
    load();
  }, [load, sseTick]);

  // Only poll while the remote runtime reports the thread busy.
  useEffect(() => {
    if (!thread?.busy) return;
    const timer = window.setInterval(load, 2500);
    return () => window.clearInterval(timer);
  }, [thread?.busy, load]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [thread?.messages.length]);

  async function handleSend(e: FormEvent) {
    e.preventDefault();
    if (!text.trim() || sending) return;
    setSending(true);
    try {
      const res = await api.sendAgentMessage(agent.id, text.trim(), activeThreadId ?? thread?.thread_id);
      if (res.thread_id && res.thread_id !== activeThreadId) {
        setActiveThreadId(res.thread_id);
      }
      if (res.queued) {
        onNotify(`Queued message to ${agent.name}'s MCP inbox`);
      }
      setText("");
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to send");
    } finally {
      setSending(false);
    }
  }

  async function handleStop() {
    await api.stopAgentRun(agent.id, activeThreadId ?? thread?.thread_id);
    onNotify("Sent stop signal to runtime");
    await load();
  }

  const isLive = Boolean(agent.capabilities.live_chat && agent.external_agent_id);

  return (
    <div
      className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[1px] flex items-end sm:items-stretch sm:justify-end"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="bg-[var(--card)] border-t sm:border-t-0 sm:border-l border-[var(--border)] w-full sm:w-[460px] h-[85vh] sm:h-full rounded-t-3xl sm:rounded-none flex flex-col overflow-hidden shadow-2xl">
        <div className="p-4 border-b border-[var(--border)] flex items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <AgentAvatar agent={agent} size="md" />
            <div className="min-w-0">
              <div className="text-sm font-semibold">{agent.name}</div>
              <div className="text-xs text-[var(--muted)] truncate">
                {isLive ? `${agent.runtime.toUpperCase()} pass-through · ${agent.model}` : `MCP inbox · ${agent.model}`}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {thread?.busy && thread.capabilities.stop_run && (
              <button
                onClick={handleStop}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-red-500/40 text-xs text-[var(--error)]"
              >
                <StopIcon />
                <span>Stop</span>
              </button>
            )}
            <button onClick={onClose} className="p-1.5 rounded-lg border border-[var(--border)] text-[var(--muted)] hover:text-[var(--fg)]">
              <CloseIcon />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {!isLive ? (
            <div className="text-xs text-[var(--muted)] text-center py-8 px-4 leading-relaxed">
              {agent.name} is an MCP/webhook seat. Messages sent below are queued in{" "}
              <span className="font-mono">list_events</span> and dispatched to matching webhooks.
            </div>
          ) : !thread ? (
            <div className="text-xs text-[var(--muted)] text-center py-8">Loading thread...</div>
          ) : thread.messages.length === 0 ? (
            <div className="text-xs text-[var(--muted)] text-center py-8">No messages in this thread yet.</div>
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
                      {m.role === "user" ? ownerName : agent.name}
                    </span>
                  </>
                )}
              </div>
            ))
          )}
          {thread?.busy && (
            <div className="flex items-center gap-2 text-xs text-[var(--muted)]">
              <span className="pulse-dot w-2 h-2 rounded-full bg-[var(--primary)]" />
              <span>{agent.name} is replying...</span>
            </div>
          )}
          <div ref={endRef} />
        </div>

        <form onSubmit={handleSend} className="p-3 border-t border-[var(--border)] flex gap-2 shrink-0">
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={isLive ? `Message ${agent.name}...` : `Send event to ${agent.name}...`}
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
      </div>
    </div>
  );
}
