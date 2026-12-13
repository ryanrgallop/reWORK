import { useEffect, useRef, useState } from "react";

const EVENT_TYPES = [
  "board.sync",
  "workspace.changed",
  "goal.changed",
  "epic.changed",
  "issue.changed",
  "comment.created",
  "gate.changed",
  "agent.changed",
  "inbox.changed",
  "thread.updated",
];

export function useEventStream(
  enabled: boolean,
  onEvent: (eventType: string, payload: Record<string, unknown>) => void
): boolean {
  const [connected, setConnected] = useState(false);
  const handlerRef = useRef(onEvent);
  handlerRef.current = onEvent;

  useEffect(() => {
    if (!enabled) {
      setConnected(false);
      return;
    }

    let es: EventSource | null = null;
    let reconnectTimer: number | null = null;
    let closed = false;
    let attempt = 0;

    function connect() {
      if (closed) return;
      es = new EventSource("/api/events/stream");

      es.addEventListener("connected", () => {
        attempt = 0;
        setConnected(true);
      });

      for (const evType of EVENT_TYPES) {
        es.addEventListener(evType, (ev) => {
          let parsed: Record<string, unknown> = {};
          try {
            parsed = JSON.parse((ev as MessageEvent).data || "{}");
          } catch {
            // ignore malformed event data
          }
          handlerRef.current(evType, parsed);
        });
      }

      es.onerror = () => {
        setConnected(false);
        es?.close();
        es = null;
        if (closed) return;
        const delay = Math.min(1000 * Math.pow(2, attempt), 15000);
        attempt += 1;
        reconnectTimer = window.setTimeout(connect, delay);
      };
    }

    connect();

    return () => {
      closed = true;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      es?.close();
    };
  }, [enabled]);

  return connected;
}
