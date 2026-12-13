import { useState, type FormEvent } from "react";
import { api } from "../api";
import type { AuthStatus } from "../types";

interface Props {
  auth: AuthStatus;
  onLogin: (status: AuthStatus) => void;
}

export function LoginView({ auth, onLogin }: Props) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const status = await api.login(password);
      onLogin(status);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed");
    } finally {
      setSubmitting(false);
    }
  }

  if (auth.auth_mode === "proxy") {
    return (
      <div className="min-h-screen flex items-center justify-center p-4 bg-[var(--bg)] text-[var(--fg)]">
        <div className="w-full max-w-md card-elevated rounded-2xl p-6 space-y-3">
          <div className="text-lg font-bold tracking-tight">reWORK</div>
          <p className="text-sm text-[var(--muted)] leading-relaxed">
            This instance uses reverse-proxy authentication (<span className="font-mono">REWORK_AUTH_MODE=proxy</span>).
            Access it through your configured identity proxy (such as Tailscale Serve, Authelia, or Cloudflare Access).
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-[var(--bg)] text-[var(--fg)]">
      <form onSubmit={handleSubmit} className="w-full max-w-sm card-elevated rounded-2xl p-6 space-y-4">
        <div className="space-y-1">
          <div className="text-lg font-bold tracking-tight">Sign in to reWORK</div>
          <p className="text-xs text-[var(--muted)]">Operator access for {auth.owner_name}</p>
        </div>

        {error && (
          <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-[var(--error)]">
            {error}
          </div>
        )}

        <input
          required
          autoFocus
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="Operator password"
          className="w-full min-h-[42px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-sm"
        />

        <button
          type="submit"
          disabled={submitting}
          className="w-full min-h-[44px] rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-sm font-medium hover:opacity-90 disabled:opacity-50"
        >
          {submitting ? "Signing in..." : "Sign in"}
        </button>
      </form>
    </div>
  );
}
