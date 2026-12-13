import { useState, type FormEvent } from "react";
import { api } from "../api";
import type { AuthStatus } from "../types";

interface Props {
  auth: AuthStatus;
  onComplete: (status: AuthStatus) => void;
}

export function SetupView({ auth, onComplete }: Props) {
  const [ownerName, setOwnerName] = useState(auth.owner_name || "Owner");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [workspaceName, setWorkspaceName] = useState("Operations");
  const [workspaceKey, setWorkspaceKey] = useState("OPS");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const needsPassword = auth.auth_mode === "password";

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (needsPassword) {
      if (password.length < 8) {
        setError("Password must be at least 8 characters.");
        return;
      }
      if (password !== confirmPassword) {
        setError("Passwords do not match.");
        return;
      }
    }
    setSubmitting(true);
    try {
      const status = await api.completeSetup({
        owner_name: ownerName.trim(),
        ...(needsPassword ? { password } : {}),
        ...(workspaceName.trim() && workspaceKey.trim()
          ? { workspace_name: workspaceName.trim(), workspace_key: workspaceKey.trim().toUpperCase() }
          : {}),
      });
      onComplete(status);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Setup failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-[var(--bg)] text-[var(--fg)]">
      <form onSubmit={handleSubmit} className="w-full max-w-md card-elevated rounded-2xl p-6 space-y-5">
        <div className="space-y-1">
          <div className="text-lg font-bold tracking-tight">Set up reWORK</div>
          <p className="text-xs text-[var(--muted)]">
            Configure your operator profile and first workspace. Auth mode:{" "}
            <span className="font-mono uppercase">{auth.auth_mode}</span>.
          </p>
        </div>

        {error && (
          <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-[var(--error)]">
            {error}
          </div>
        )}

        <div className="space-y-3">
          <label className="block space-y-1 text-xs">
            <span className="font-medium text-[var(--muted)]">Owner display name</span>
            <input
              required
              value={ownerName}
              onChange={(e) => setOwnerName(e.target.value)}
              placeholder="Alex"
              className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-sm"
            />
          </label>

          {needsPassword && (
            <>
              <label className="block space-y-1 text-xs">
                <span className="font-medium text-[var(--muted)]">Operator password (min 8 chars)</span>
                <input
                  required
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-sm"
                />
              </label>
              <label className="block space-y-1 text-xs">
                <span className="font-medium text-[var(--muted)]">Confirm password</span>
                <input
                  required
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-sm"
                />
              </label>
            </>
          )}

          <div className="pt-2 border-t border-[var(--border)] grid grid-cols-3 gap-2">
            <label className="col-span-2 block space-y-1 text-xs">
              <span className="font-medium text-[var(--muted)]">First workspace</span>
              <input
                value={workspaceName}
                onChange={(e) => setWorkspaceName(e.target.value)}
                placeholder="Operations"
                className="w-full min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-sm"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--muted)]">Key</span>
              <input
                value={workspaceKey}
                onChange={(e) => setWorkspaceKey(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 12))}
                placeholder="OPS"
                className="w-full min-h-[40px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-sm font-mono uppercase"
              />
            </label>
          </div>
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="w-full min-h-[44px] rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-sm font-medium hover:opacity-90 disabled:opacity-50"
        >
          {submitting ? "Initializing..." : "Finish setup"}
        </button>
      </form>
    </div>
  );
}
