from __future__ import annotations

import time
import uuid
from typing import Any

import httpx

from rework.runtime.base import AvatarBlob, RuntimeAlert, RuntimeBot
from rework.schemas import RuntimeCapabilitiesOut, ThreadMessageOut


def _model_label(model_selection: dict[str, Any] | None, label_map: dict[str, str]) -> str:
    if not isinstance(model_selection, dict):
        return "default"
    inst = str(model_selection.get("instanceId") or "").strip()
    model = str(model_selection.get("model") or "").strip()
    for needle, label in label_map.items():
        if needle in inst.lower() or needle in model.lower():
            return label
    if model and model != "agent-default":
        return model
    if inst:
        return inst
    return "default"


class OMBAdapter:
    """Async RuntimeAdapter for OpenMausBot hubs."""

    kind = "omb"
    capabilities = RuntimeCapabilitiesOut(
        live_chat=True,
        stop_run=True,
        alerts=True,
        routines=True,
        skills=True,
        avatars=True,
    )

    def __init__(
        self,
        hub_url: str,
        excluded_names: set[str] | None = None,
        model_labels: dict[str, str] | None = None,
        client: httpx.AsyncClient | None = None,
        bot_cache_ttl: float = 2.0,
    ) -> None:
        self.hub_url = hub_url.rstrip("/")
        self.excluded_names = {n.lower() for n in (excluded_names or set())}
        self.model_labels = {k.lower(): v for k, v in (model_labels or {}).items()}
        self._bot_cache_ttl = bot_cache_ttl
        self._bots_cache: tuple[float, list[dict[str, Any]]] | None = None
        self._skills_cache: dict[str, tuple[float, list[str]]] = {}
        self._avatar_path_cache: dict[str, str] = {}
        self._owns_client = client is None
        self._http = client or httpx.AsyncClient(
            base_url=self.hub_url,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=30.0),
        )

    async def close(self) -> None:
        if self._owns_client and not self._http.is_closed:
            await self._http.aclose()

    async def _raw_bots(self, *, force: bool = False) -> list[dict[str, Any]]:
        now = time.monotonic()
        if not force and self._bots_cache is not None and (now - self._bots_cache[0]) < self._bot_cache_ttl:
            return self._bots_cache[1]
        try:
            resp = await self._http.get("/api/bots", timeout=5.0)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            return self._bots_cache[1] if self._bots_cache else []
        bots = data.get("bots", data) if isinstance(data, dict) else data
        if not isinstance(bots, list):
            return []
        filtered = [
            b
            for b in bots
            if not b.get("archived")
            and not b.get("hidden")
            and str(b.get("name") or "").lower() not in self.excluded_names
        ]
        self._bots_cache = (now, filtered)
        return filtered

    async def _routines_by_bot(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        try:
            resp = await self._http.get("/api/routines", timeout=5.0)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            return out
        items = data.get("routines", data) if isinstance(data, dict) else data
        if not isinstance(items, list):
            return out
        for r in items:
            if not r.get("enabled"):
                continue
            bid = r.get("botId")
            name = (r.get("name") or "").strip()
            if bid and name:
                out.setdefault(str(bid), []).append(name)
        return out

    async def _skills_for_bot(self, bot_id: str) -> list[str]:
        now = time.monotonic()
        cached = self._skills_cache.get(bot_id)
        if cached and now - cached[0] < 60.0:
            return cached[1]
        skills: list[str] = []
        try:
            resp = await self._http.get(f"/api/bots/{bot_id}/skills", timeout=4.0)
            if resp.status_code == 200:
                data = resp.json()
                for s in data.get("skills", []):
                    if s.get("enabled", True) and s.get("name"):
                        skills.append(str(s["name"]))
        except Exception:
            pass
        self._skills_cache[bot_id] = (now, skills)
        return skills

    async def list_bots(self) -> list[RuntimeBot]:
        raw_bots = await self._raw_bots()
        routines_map = await self._routines_by_bot()
        result: list[RuntimeBot] = []

        for b in raw_bots:
            bid = str(b["id"])
            name = str(b.get("name") or bid)
            avatar_path = b.get("avatarUrl")
            has_img = isinstance(avatar_path, str) and avatar_path.startswith("/")
            if has_img:
                self._avatar_path_cache[bid] = avatar_path

            tasks = b.get("tasks") or []
            any_busy = bool(b.get("busy")) or any(bool(t.get("busy")) for t in tasks)
            result.append(
                RuntimeBot(
                    external_id=bid,
                    name=name,
                    role=str(b.get("title") or name),
                    description=str(b.get("description") or ""),
                    runtime=self.kind,
                    model=_model_label(b.get("modelSelection"), self.model_labels),
                    state="working" if any_busy else "idle",
                    is_chief=bool(b.get("chiefOfStaff")),
                    color=b.get("color"),
                    main_thread_id=b.get("mainThreadId") or b.get("threadId"),
                    avatar_has_image=has_img,
                    avatar_zoom=b.get("avatarZoom"),
                    avatar_focus_x=b.get("avatarFocusX"),
                    avatar_focus_y=b.get("avatarFocusY"),
                    routines=routines_map.get(bid, []),
                    skills=await self._skills_for_bot(bid),
                )
            )
        return result

    async def get_avatar(self, external_agent_id: str) -> AvatarBlob | None:
        path = self._avatar_path_cache.get(external_agent_id)
        if not path:
            for b in await self._raw_bots():
                if str(b.get("id")) == external_agent_id and isinstance(b.get("avatarUrl"), str):
                    path = b["avatarUrl"]
                    self._avatar_path_cache[external_agent_id] = path
                    break
        if not path or not path.startswith("/"):
            return None
        try:
            resp = await self._http.get(path, timeout=10.0)
            if resp.status_code != 200:
                return None
            return AvatarBlob(
                content=resp.content,
                content_type=resp.headers.get("content-type", "image/png"),
            )
        except Exception:
            return None

    async def _find_bot(self, external_agent_id: str) -> dict[str, Any] | None:
        for b in await self._raw_bots():
            if str(b.get("id")) == external_agent_id:
                return b
        return None

    async def get_thread(
        self, external_agent_id: str, thread_id: str | None
    ) -> tuple[str | None, bool, list[ThreadMessageOut], str | None]:
        bot = await self._find_bot(external_agent_id)
        resolved_tid = thread_id or (bot.get("mainThreadId") or bot.get("threadId") if bot else None)
        if not resolved_tid:
            return None, False, [], self.hub_url

        busy = False
        if bot:
            for t in bot.get("tasks") or []:
                if t.get("threadId") == resolved_tid:
                    busy = bool(t.get("busy") or t.get("waitingForTeammates"))
                    break

        messages: list[ThreadMessageOut] = []
        try:
            resp = await self._http.get(f"/api/threads/{resolved_tid}/messages", params={"limit": 100}, timeout=8.0)
            if resp.status_code == 200:
                data = resp.json()
                for m in data.get("messages", []):
                    kind = str(m.get("kind") or "text")
                    text = str(m.get("text") or "").strip()
                    meta: dict[str, Any] | None = None
                    if kind == "options":
                        card = m.get("card") or {}
                        if not text:
                            text = str(card.get("question") or card.get("title") or "Waiting for response")
                        meta = {"options": card.get("options") or []}
                    elif kind not in ("text", "digest"):
                        label = str(m.get("title") or m.get("tool") or m.get("error") or kind)
                        if not text:
                            text = label
                        meta = {"raw_kind": kind}
                    if not text:
                        continue
                    role = "user" if m.get("role") == "user" else ("system" if kind not in ("text", "options", "digest") else "bot")
                    messages.append(
                        ThreadMessageOut(
                            id=str(m.get("id") or uuid.uuid4()),
                            role=role,
                            text=text,
                            at=m.get("at"),
                            kind=kind,
                            meta=meta,
                        )
                    )
        except Exception:
            pass

        return resolved_tid, busy, messages, self.hub_url

    async def create_thread(self, external_agent_id: str, title: str) -> str:
        resp = await self._http.post(
            f"/api/bots/{external_agent_id}/tasks",
            json={"title": title[:80], "select": False},
            timeout=10.0,
        )
        resp.raise_for_status()
        data = resp.json()
        tid = (data.get("task") or {}).get("threadId")
        if not tid:
            raise RuntimeError("OMB did not return task.threadId")
        return str(tid)

    async def send_message(
        self, external_agent_id: str, thread_id: str, text: str, send_id: str | None = None
    ) -> dict[str, Any]:
        bot = await self._find_bot(external_agent_id)
        if not bot:
            raise RuntimeError(f"OMB bot {external_agent_id} not found")
        approval_mode = str(bot.get("approvalMode") or "ask")
        sid = send_id or f"rw_{uuid.uuid4().hex}"

        leaf_resp = await self._http.get(f"/api/threads/{thread_id}/messages", params={"limit": 5}, timeout=15.0)
        active_leaf = leaf_resp.json().get("activeLeafId") if leaf_resp.status_code == 200 else None
        payload = {
            "threadId": thread_id,
            "sendId": sid,
            "text": text,
            "expectedActiveLeafId": active_leaf,
            "expectedApprovalMode": approval_mode,
        }
        resp = await self._http.post(f"/api/bots/{external_agent_id}/messages/guarded", json=payload, timeout=15.0)
        if resp.status_code == 409:
            body = resp.json() if resp.content else {}
            if body.get("code") == "guarded_branch":
                leaf_resp = await self._http.get(f"/api/threads/{thread_id}/messages", params={"limit": 5}, timeout=15.0)
                payload["expectedActiveLeafId"] = leaf_resp.json().get("activeLeafId") if leaf_resp.status_code == 200 else None
                resp = await self._http.post(f"/api/bots/{external_agent_id}/messages/guarded", json=payload, timeout=15.0)
        resp.raise_for_status()
        return resp.json()

    async def stop_run(self, external_agent_id: str, thread_id: str) -> bool:
        try:
            resp = await self._http.post(
                f"/api/bots/{external_agent_id}/interrupt",
                json={"threadId": thread_id},
                timeout=10.0,
            )
            return resp.status_code == 200
        except Exception:
            return False

    async def list_alerts(self, window_hours: int = 24) -> list[RuntimeAlert]:
        allowed_ids = {str(b["id"]): str(b.get("name") or b["id"]) for b in await self._raw_bots()}
        since_ms = int((time.time() - window_hours * 3600) * 1000)
        try:
            resp = await self._http.get("/api/today", params={"since": since_ms}, timeout=6.0)
            if resp.status_code != 200:
                return []
            report = resp.json()
        except Exception:
            return []

        alerts: list[RuntimeAlert] = []
        for item in report.get("needsYou") or []:
            kind = str(item.get("kind") or "alert")
            bot_id = item.get("botId")
            if not bot_id and isinstance(item.get("botIds"), list) and item["botIds"]:
                bot_id = item["botIds"][0]
            if bot_id and str(bot_id) not in allowed_ids:
                continue
            item_id = str(item.get("id") or f"{kind}-{item.get('at')}")
            text = str(item.get("text") or "").strip()
            label_map = {
                "question": "Question",
                "signed-out": "Signed out",
                "usage-limit": "Usage limit",
                "out-of-credit": "Out of credit",
                "connection": "Connection fault",
                "message": "Bot message",
            }
            kind_label = label_map.get(kind, kind)
            bot_name = allowed_ids.get(str(bot_id), "Runtime") if bot_id else "Runtime"
            alerts.append(
                RuntimeAlert(
                    runtime_kind=self.kind,
                    key=f"omb:needs:{item_id}",
                    kind=kind_label,
                    external_agent_id=str(bot_id) if bot_id else None,
                    thread_id=item.get("threadId"),
                    title=f"{bot_name}: {kind_label}",
                    body=text or f"{bot_name} needs attention.",
                    at_ms=item.get("at"),
                )
            )

        for line in report.get("lines") or []:
            if line.get("ok", True):
                continue
            bot_id = str(line.get("botId") or "")
            if bot_id and bot_id not in allowed_ids:
                continue
            line_id = str(line.get("id") or line.get("at"))
            title = str(line.get("title") or "Routine run failed")
            err = str(line.get("error") or "Run finished with an error.")
            alerts.append(
                RuntimeAlert(
                    runtime_kind=self.kind,
                    key=f"omb:failed:{line_id}",
                    kind="Routine failed",
                    external_agent_id=bot_id or None,
                    thread_id=line.get("threadId"),
                    title=title,
                    body=err,
                    at_ms=line.get("at"),
                )
            )

        return alerts
