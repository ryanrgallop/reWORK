import { useState } from "react";
import type { Agent } from "../types";

const PALETTE = ["#3b82f6", "#8b5cf6", "#10b981", "#f59e0b", "#06b6d4", "#ec4899"];

function colorFor(name: string, explicit?: string | null): string {
  if (explicit && explicit.startsWith("#")) return explicit;
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) | 0;
  return PALETTE[Math.abs(hash) % PALETTE.length];
}

function initialsFor(name: string): string {
  const parts = name.trim().split(/[\s-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase() || "?";
}

export function AgentAvatar({ agent, size = "md" }: { agent?: Agent | null; size?: "sm" | "md" | "lg" }) {
  const [imgFailed, setImgFailed] = useState(false);
  const dim = size === "sm" ? "w-6 h-6 text-[10px]" : size === "lg" ? "w-10 h-10 text-sm" : "w-8 h-8 text-xs";
  const dot = size === "sm" ? "w-2 h-2" : "w-2.5 h-2.5";

  if (!agent) {
    return (
      <div className={`inline-flex items-center justify-center ${dim} rounded-full border border-[var(--border)] bg-[var(--secondary)] text-[var(--muted)] font-semibold shrink-0`}>
        ?
      </div>
    );
  }

  const accent = colorFor(agent.name, agent.color);
  const showImage = agent.avatar.has_image && agent.avatar.url && !imgFailed;
  const fx = Math.round((agent.avatar.focus_x ?? 0.5) * 100);
  const fy = Math.round((agent.avatar.focus_y ?? 0.5) * 100);
  const zoom = agent.avatar.zoom && agent.avatar.zoom > 1 ? agent.avatar.zoom : 1;

  return (
    <div className={`relative inline-flex ${dim} shrink-0`} title={agent.name}>
      <div
        className="w-full h-full rounded-full overflow-hidden border border-[var(--border)] flex items-center justify-center font-semibold"
        style={showImage ? undefined : { background: `${accent}26`, color: accent }}
      >
        {showImage ? (
          <img
            src={agent.avatar.url!}
            alt={agent.name}
            onError={() => setImgFailed(true)}
            className="w-full h-full object-cover"
            style={{
              objectPosition: `${fx}% ${fy}%`,
              transform: zoom > 1 ? `scale(${zoom})` : undefined,
              transformOrigin: `${fx}% ${fy}%`,
            }}
          />
        ) : (
          initialsFor(agent.name)
        )}
      </div>
      {agent.state === "working" && (
        <span className={`pulse-dot absolute -bottom-0.5 -right-0.5 ${dot} rounded-full bg-[var(--success)] ring-2 ring-[var(--card)]`} />
      )}
      {agent.state === "error" && (
        <span className={`absolute -bottom-0.5 -right-0.5 ${dot} rounded-full bg-[var(--error)] ring-2 ring-[var(--card)]`} />
      )}
      {agent.paused && (
        <span className={`absolute -bottom-0.5 -right-0.5 ${dot} rounded-full bg-[var(--warning)] ring-2 ring-[var(--card)]`} />
      )}
    </div>
  );
}
