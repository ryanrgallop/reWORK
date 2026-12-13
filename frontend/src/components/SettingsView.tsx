import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import type { Agent, AuthStatus, OperatorKey, RuntimeInfo, Webhook, WebhookDelivery } from "../types";
import { CopyIcon, TrashIcon } from "./Icons";

interface Props {
  auth: AuthStatus;
  agents: Agent[];
  runtimes: RuntimeInfo[];
  onRefresh: () => Promise<void>;
  onLogout: () => Promise<void>;
  onNotify: (msg: string) => void;
}

export function SettingsView({ auth, agents, runtimes, onRefresh, onLogout, onNotify }: Props) {
  const [ownerName, setOwnerName] = useState(auth.owner_name);
  const [curPwd, setCurPwd] = useState("");
  const [newPwd, setNewPwd] = useState("");

  const [keys, setKeys] = useState<OperatorKey[]>([]);
  const [keyName, setKeyName] = useState("");
  const [mintedKey, setMintedKey] = useState<string | null>(null);

  const [webhooks, setWebhooks] = useState<Webhook[]>([]);
  const [whName, setWhName] = useState("");
  const [whUrl, setWhUrl] = useState("");
  const [whAgent, setWhAgent] = useState("");
  const [whEvents, setWhEvents] = useState("*");
  const [mintedSecret, setMintedSecret] = useState<{ name: string; secret: string } | null>(null);
  const [deliveries, setDeliveries] = useState<Record<string, WebhookDelivery[]>>({});

  async function loadAdmin() {
    try {
      const [k, w] = await Promise.all([api.listOperatorKeys(), api.listWebhooks()]);
      setKeys(k);
      setWebhooks(w);
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    loadAdmin();
  }, []);

  async function saveOwner(e: FormEvent) {
    e.preventDefault();
    if (!ownerName.trim()) return;
    await api.updateSettings({ owner_name: ownerName.trim() });
    await onRefresh();
    onNotify("Owner name updated");
  }

  async function submitPassword(e: FormEvent) {
    e.preventDefault();
    if (newPwd.length < 8) {
      onNotify("Password must be at least 8 characters");
      return;
    }
    try {
      await api.changePassword(curPwd || undefined, newPwd);
      setCurPwd("");
      setNewPwd("");
      onNotify("Password updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Password change failed");
    }
  }

  async function createKey(e: FormEvent) {
    e.preventDefault();
    if (!keyName.trim()) return;
    const res = await api.createOperatorKey(keyName.trim());
    setMintedKey(res.token);
    setKeyName("");
    await loadAdmin();
  }

  async function revokeKey(id: string) {
    await api.revokeOperatorKey(id);
    await loadAdmin();
    onNotify("Operator key revoked");
  }

  async function createWebhook(e: FormEvent) {
    e.preventDefault();
    if (!whName.trim() || !whUrl.trim()) return;
    try {
      const events = whEvents
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await api.createWebhook({
        name: whName.trim(),
        url: whUrl.trim(),
        agent_id: whAgent || null,
        events: events.length ? events : ["*"],
        enabled: true,
      });
      setMintedSecret({ name: res.name, secret: res.secret });
      setWhName("");
      setWhUrl("");
      setWhAgent("");
      setWhEvents("*");
      await loadAdmin();
      onNotify("Webhook created");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to create webhook");
    }
  }

  async function testWebhook(id: string) {
    const res = await api.testWebhook(id);
    onNotify(res.ok ? `Webhook delivered (HTTP ${res.status_code})` : `Delivery failed: ${res.error}`);
    const list = await api.listWebhookDeliveries(id);
    setDeliveries((prev) => ({ ...prev, [id]: list }));
  }

  async function toggleDeliveries(id: string) {
    if (deliveries[id]) {
      setDeliveries((prev) => {
        const next = { ...prev };
        delete next[id];
        return next;
      });
      return;
    }
    const list = await api.listWebhookDeliveries(id);
    setDeliveries((prev) => ({ ...prev, [id]: list }));
  }

  return (
    <div className="space-y-6 max-w-3xl">
      {/* Profile & Auth */}
      <section className="card-elevated rounded-2xl p-5 space-y-4">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold">Instance &amp; Authentication</h2>
            <p className="text-xs text-[var(--muted)] mt-0.5">
              Auth mode: <span className="font-mono uppercase">{auth.auth_mode}</span>
              {auth.principal && <> · Principal: <span className="font-mono">{auth.principal}</span></>}
            </p>
          </div>
          {auth.auth_mode === "password" && (
            <button
              onClick={onLogout}
              className="px-3 py-1.5 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium hover:bg-[var(--secondary)]"
            >
              Sign out
            </button>
          )}
        </div>

        <form onSubmit={saveOwner} className="flex gap-2">
          <input
            value={ownerName}
            onChange={(e) => setOwnerName(e.target.value)}
            placeholder="Owner display name"
            className="flex-1 min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
          />
          <button type="submit" className="min-h-[38px] px-4 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium">
            Save name
          </button>
        </form>

        {auth.auth_mode === "password" && (
          <form onSubmit={submitPassword} className="pt-3 border-t border-[var(--border)] grid grid-cols-1 sm:grid-cols-3 gap-2">
            <input
              type="password"
              value={curPwd}
              onChange={(e) => setCurPwd(e.target.value)}
              placeholder="Current password"
              className="min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
            />
            <input
              type="password"
              value={newPwd}
              onChange={(e) => setNewPwd(e.target.value)}
              placeholder="New password (min 8)"
              className="min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
            />
            <button type="submit" className="min-h-[38px] px-3 rounded-xl border border-[var(--border)] bg-[var(--bg)] text-xs font-medium hover:bg-[var(--secondary)]">
              Update password
            </button>
          </form>
        )}
      </section>

      {/* Operator API Keys */}
      <section className="card-elevated rounded-2xl p-5 space-y-4">
        <div>
          <h2 className="text-sm font-semibold">Operator API Keys</h2>
          <p className="text-xs text-[var(--muted)] mt-0.5">
            Bearer keys (<span className="font-mono">rwo_...</span>) for automation scripts and headless CLI access.
          </p>
        </div>

        {mintedKey && (
          <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 space-y-2 text-xs">
            <div className="flex justify-between font-semibold">
              <span>New operator key (shown once)</span>
              <button onClick={() => setMintedKey(null)} className="text-[var(--muted)]">Dismiss</button>
            </div>
            <div className="flex gap-2 items-center">
              <code className="flex-1 bg-[var(--card)] border border-[var(--border)] rounded-lg px-2.5 py-1.5 font-mono break-all">
                {mintedKey}
              </code>
              <button
                onClick={() => {
                  navigator.clipboard?.writeText(mintedKey).catch(() => {});
                  onNotify("Copied key");
                }}
                className="px-2.5 py-1.5 rounded-lg bg-[var(--primary)] text-[var(--primary-fg)] inline-flex items-center gap-1"
              >
                <CopyIcon /> Copy
              </button>
            </div>
          </div>
        )}

        <form onSubmit={createKey} className="flex gap-2">
          <input
            value={keyName}
            onChange={(e) => setKeyName(e.target.value)}
            placeholder="Key label (e.g. Deploy script)"
            className="flex-1 min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
          />
          <button type="submit" className="min-h-[38px] px-4 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium">
            Create key
          </button>
        </form>

        {keys.length > 0 && (
          <div className="divide-y divide-[var(--border-subtle)] border border-[var(--border)] rounded-xl overflow-hidden text-xs">
            {keys.map((k) => (
              <div key={k.id} className="px-3.5 py-2.5 flex items-center justify-between gap-2 bg-[var(--bg)]">
                <div>
                  <span className="font-medium">{k.name}</span>{" "}
                  <span className="font-mono text-[var(--muted)]">{k.key_prefix}...</span>
                  {k.revoked_at && <span className="ml-2 text-[var(--error)]">Revoked</span>}
                </div>
                {!k.revoked_at && (
                  <button onClick={() => revokeKey(k.id)} className="text-[var(--error)] hover:underline">
                    Revoke
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Webhooks */}
      <section className="card-elevated rounded-2xl p-5 space-y-4">
        <div>
          <h2 className="text-sm font-semibold">Outbound Webhooks</h2>
          <p className="text-xs text-[var(--muted)] mt-0.5">
            HMAC-SHA256 signed POST notifications (<span className="font-mono">X-Rework-Signature-256</span>) on assignments, comments, and resolved gates.
          </p>
        </div>

        {mintedSecret && (
          <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 space-y-2 text-xs">
            <div className="flex justify-between font-semibold">
              <span>Signing secret for {mintedSecret.name} (shown once)</span>
              <button onClick={() => setMintedSecret(null)} className="text-[var(--muted)]">Dismiss</button>
            </div>
            <div className="flex gap-2 items-center">
              <code className="flex-1 bg-[var(--card)] border border-[var(--border)] rounded-lg px-2.5 py-1.5 font-mono break-all">
                {mintedSecret.secret}
              </code>
              <button
                onClick={() => {
                  navigator.clipboard?.writeText(mintedSecret.secret).catch(() => {});
                  onNotify("Copied webhook secret");
                }}
                className="px-2.5 py-1.5 rounded-lg bg-[var(--primary)] text-[var(--primary-fg)] inline-flex items-center gap-1"
              >
                <CopyIcon /> Copy
              </button>
            </div>
          </div>
        )}

        <form onSubmit={createWebhook} className="space-y-2">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <input
              required
              value={whName}
              onChange={(e) => setWhName(e.target.value)}
              placeholder="Name (e.g. Wake runner)"
              className="min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs"
            />
            <input
              required
              value={whUrl}
              onChange={(e) => setWhUrl(e.target.value)}
              placeholder="https://example.com/hooks/rework"
              className="min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs font-mono"
            />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <select
              value={whAgent}
              onChange={(e) => setWhAgent(e.target.value)}
              className="min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-2.5 text-xs"
            >
              <option value="">All seats (global)</option>
              {agents
                .filter((a) => a.runtime !== "human")
                .map((a) => (
                  <option key={a.id} value={a.id}>
                    Seat: {a.name}
                  </option>
                ))}
            </select>
            <input
              value={whEvents}
              onChange={(e) => setWhEvents(e.target.value)}
              placeholder="Events: * or gate.resolved,issue.assigned"
              className="min-h-[38px] rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 text-xs font-mono"
            />
            <button type="submit" className="min-h-[38px] px-4 rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] text-xs font-medium">
              Add webhook
            </button>
          </div>
        </form>

        {webhooks.length > 0 && (
          <div className="space-y-2.5">
            {webhooks.map((w) => (
              <div key={w.id} className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-3.5 space-y-2 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-semibold">{w.name}</div>
                    <div className="font-mono text-[11px] text-[var(--muted)] truncate">{w.url}</div>
                    <div className="text-[11px] text-[var(--muted)] mt-0.5">
                      Events: <span className="font-mono">{w.events.join(", ")}</span>
                      {w.agent_id && <> · Seat: <span className="font-mono">{w.agent_id}</span></>}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button onClick={() => testWebhook(w.id)} className="px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--card)] hover:bg-[var(--secondary)]">
                      Test
                    </button>
                    <button onClick={() => toggleDeliveries(w.id)} className="px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--card)] hover:bg-[var(--secondary)]">
                      Logs
                    </button>
                    <button
                      onClick={async () => {
                        await api.deleteWebhook(w.id);
                        await loadAdmin();
                        onNotify("Webhook deleted");
                      }}
                      className="p-1.5 text-[var(--muted)] hover:text-[var(--error)]"
                    >
                      <TrashIcon />
                    </button>
                  </div>
                </div>
                {deliveries[w.id] && (
                  <div className="pt-2 border-t border-[var(--border-subtle)] space-y-1">
                    {deliveries[w.id].length === 0 ? (
                      <div className="text-[var(--muted)]">No deliveries yet.</div>
                    ) : (
                      deliveries[w.id].slice(0, 8).map((d) => (
                        <div key={d.id} className="flex items-center justify-between font-mono text-[11px]">
                          <span>
                            <span className={d.ok ? "text-[var(--success)]" : "text-[var(--error)]"}>
                              {d.ok ? "OK" : "ERR"}
                            </span>{" "}
                            {d.event_type} ({d.status_code ?? "net"} · {d.attempts}x)
                          </span>
                          {d.error && <span className="text-[var(--error)] truncate max-w-[240px]">{d.error}</span>}
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Connected Runtimes */}
      <section className="card-elevated rounded-2xl p-5 space-y-3">
        <h2 className="text-sm font-semibold">Connected Runtime Adapters</h2>
        {runtimes.length === 0 ? (
          <p className="text-xs text-[var(--muted)]">
            Running in pure MCP + Webhooks mode. Configure <span className="font-mono">REWORK_RUNTIMES</span> to enable optional live-chat adapters.
          </p>
        ) : (
          <div className="space-y-2 text-xs">
            {runtimes.map((r) => (
              <div key={r.kind} className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-3 flex items-center justify-between">
                <div>
                  <span className="font-mono uppercase font-semibold">{r.kind}</span>
                  <span className="text-[var(--muted)] ml-2">{r.discovered_bots.length} discovered bot(s)</span>
                </div>
                <span className="text-[var(--success)]">Active</span>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
