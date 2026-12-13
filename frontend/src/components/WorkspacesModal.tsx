import { useState, type FormEvent } from "react";
import { api } from "../api";
import { WORKSPACE_PALETTE, type Workspace } from "../types";
import { CloseIcon } from "./Icons";

interface Props {
  workspaces: Workspace[];
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onNotify: (msg: string) => void;
}

export function WorkspacesModal({ workspaces, onClose, onRefresh, onNotify }: Props) {
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [color, setColor] = useState(WORKSPACE_PALETTE[0]);
  const [saving, setSaving] = useState(false);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (!name.trim() || !key.trim() || saving) return;
    setSaving(true);
    try {
      await api.createWorkspace(name.trim(), key.trim().toUpperCase(), color);
      setName("");
      setKey("");
      await onRefresh();
      onNotify("Workspace created");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to create workspace");
    } finally {
      setSaving(false);
    }
  }

  async function handleUpdate(ws: Workspace, patch: Partial<{ name: string; color: string; archived: boolean }>) {
    try {
      await api.updateWorkspace(ws.id, patch);
      await onRefresh();
      onNotify("Workspace updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Update failed");
    }
  }

  return (
    <div
      className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[1px] flex items-end sm:items-center justify-center p-2.5"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-lg rounded-2xl border border-[var(--border)] bg-[var(--card)] p-5 space-y-5 shadow-2xl max-h-[88vh] overflow-y-auto">
        <div className="flex items-center justify-between">
          <span className="text-sm font-semibold">Manage Workspaces</span>
          <button onClick={onClose} className="p-1.5 rounded-lg text-[var(--muted)] hover:text-[var(--fg)]">
            <CloseIcon />
          </button>
        </div>

        <form onSubmit={handleCreate} className="space-y-3 rounded-xl border border-[var(--border)] bg-[var(--surface-subtle)] p-3.5">
          <div className="text-xs font-medium text-[var(--muted)]">New workspace</div>
          <div className="grid grid-cols-3 gap-2">
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Workspace name"
              className="col-span-2 min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
            />
            <input
              required
              value={key}
              onChange={(e) => setKey(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 12))}
              placeholder="KEY"
              className="min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs font-mono uppercase"
            />
          </div>
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              {WORKSPACE_PALETTE.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setColor(c)}
                  className={`w-5 h-5 rounded-full ${color === c ? "ring-2 ring-offset-2 ring-[var(--primary)]" : ""}`}
                  style={{ background: c }}
                />
              ))}
            </div>
            <button
              type="submit"
              disabled={saving}
              className="min-h-[36px] px-3.5 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium disabled:opacity-50"
            >
              Add
            </button>
          </div>
        </form>

        <div className="space-y-2">
          {workspaces.map((ws) => (
            <div key={ws.id} className="flex items-center justify-between gap-2 rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5">
              <div className="flex items-center gap-2.5 min-w-0 flex-1">
                <input
                  type="color"
                  value={ws.color}
                  onChange={(e) => handleUpdate(ws, { color: e.target.value })}
                  className="w-6 h-6 rounded border-0 bg-transparent cursor-pointer shrink-0"
                  title="Workspace color"
                />
                <input
                  defaultValue={ws.name}
                  onBlur={(e) => {
                    const next = e.target.value.trim();
                    if (next && next !== ws.name) handleUpdate(ws, { name: next });
                  }}
                  className="bg-transparent text-sm font-medium min-w-0 flex-1 focus:outline-none focus:underline"
                />
                <span className="text-xs font-mono text-[var(--muted)] shrink-0">{ws.key}</span>
              </div>
              <button
                onClick={() => handleUpdate(ws, { archived: true })}
                className="text-xs text-[var(--muted)] hover:text-[var(--error)] px-2 py-1"
              >
                Archive
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
