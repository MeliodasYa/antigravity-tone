"""Core storage, tone resolution, slot management, conversation scoping, and PreInvocation hook logic for agy-tone."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

TONE_MIN = 0
TONE_MAX = 10
TONE_DEFAULT = 7
SET_DEFAULT = "default"
SCOPE_ALL = "all"
SCOPE_SELECTED = "selected"
SLOT_COUNT = 5
MAX_SESSIONS = 60
MAX_TARGETS = 100
RECENT_CONV_LIMIT = 30
KEEPALIVE_INTERVAL = 4
RECENT_ACTIVE_WINDOW_MS = 600_000

UUID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
_TONE_CHIP_RE = re.compile(r"@\[([^\]]+)\]")
_TONE_AT_RE = re.compile(r"(?<![A-Za-z0-9._%+-])@([^\s@,，。！？!?;；:：()（）\[\]<>《》\"']+)")


def _load_tavern_moat_cids() -> tuple[set[str], set[str]]:
    """Return (active_bound_cids, quarantined_cids) from agy-tavern data dir."""
    env_dir = os.environ.get("AGY_TAVERN_DATA_DIR", "").strip()
    data_dir = (
        Path(env_dir).expanduser().resolve()
        if env_dir
        else (Path.home() / ".gemini" / "config" / "plugins" / "agy-tavern" / "data")
    )
    active_bound: set[str] = set()
    b_raw = _read_json(data_dir / "bindings.json", {})
    if isinstance(b_raw, dict):
        active_bound = {str(k).strip() for k in b_raw.keys() if str(k).strip()}

    quarantined = set(active_bound)
    r_raw = _read_json(data_dir / "moat_registry.json", {})
    if isinstance(r_raw, dict) and isinstance(r_raw.get("sessions"), dict):
        quarantined.update(str(k).strip() for k in r_raw["sessions"].keys() if str(k).strip())

    sessions_dir = data_dir / "sessions"
    if sessions_dir.is_dir():
        try:
            for child in sessions_dir.iterdir():
                if child.is_dir() and (child / "tracker.json").is_file():
                    quarantined.add(child.name)
        except OSError:
            pass
    return active_bound, quarantined


def _has_tone_at_mention(raw_input: Any) -> bool:
    text = str(raw_input or "").strip()
    if not text:
        return False
    m = USER_REQ_RE.search(text)
    body = m.group(1).strip() if m else text
    for chip in _TONE_CHIP_RE.findall(body):
        low = chip.lower()
        if "agy-tone" in low or "tone" in low or "语气" in chip:
            return True
    cleaned = _TONE_CHIP_RE.sub(" ", body)
    for tok in _TONE_AT_RE.findall(cleaned):
        low = tok.lower()
        if low in ("语气", "语气旋钮", "tone", "agy-tone", "agy_tone") or low.startswith(("语气", "tone", "agy-tone")):
            return True
    return False

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

FALLBACK_SETS: list[dict[str, Any]] = [
    {
        "id": "default",
        "name": "默认",
        "bounds": [3, 6, 8, 10],
        "levels": [
            {"name": "公事公办", "text": "公事公办（0-3 档）。只给结论，不解释、不展开、不带情绪。"},
            {"name": "克制", "text": "克制（4-6 档）。正常说话，比最低档多一句人味。"},
            {"name": "自然", "text": "自然（7-8 档，默认）。日常口语，可以有语气词和轻微情绪。"},
            {"name": "活泼", "text": "活泼（9-10 档）。情绪外放，允许加戏。"},
        ],
    }
]


def resolve_data_dir(explicit: str | Path | None = None) -> Path:
    """Resolve persistent data directory for agy-tone."""
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_dir = os.environ.get("AGY_TONE_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return PLUGIN_ROOT / "data"


def resolve_brain_dir(explicit: str | Path | None = None) -> Path:
    """Resolve Antigravity brain directory for local conversation discovery."""
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_dir = os.environ.get("AGY_BRAIN_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return Path.home() / ".gemini" / "antigravity" / "brain"


def _now_ms() -> int:
    return int(time.time() * 1000)


def _parse_rfc3339_ms(ts: Any) -> int:
    if not isinstance(ts, str) or not ts.strip():
        return 0
    try:
        raw = ts.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        return int(datetime.fromisoformat(raw).timestamp() * 1000)
    except Exception:
        return 0


def clamp_tone(val: Any, default: int = TONE_DEFAULT) -> int:
    """Clamp tone into [0, 10] integer."""
    try:
        n = int(round(float(val)))
    except (TypeError, ValueError):
        return default
    return max(TONE_MIN, min(TONE_MAX, n))


def level_index_of(tone: int, bounds: list[int]) -> int:
    """Locate discrete level index for a tone value."""
    for idx, bound in enumerate(bounds):
        if tone <= bound:
            return idx
    return max(0, len(bounds) - 1)


def _extract_title_from_text(raw: Any, max_len: int = 44) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    m = USER_REQ_RE.search(text)
    if m:
        text = m.group(1).strip()
    for line in text.splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned[:max_len]
    return ""


def _extract_title_from_transcript(transcript_path: Path) -> str:
    if not transcript_path.is_file():
        return ""
    try:
        with transcript_path.open("r", encoding="utf-8", errors="ignore") as f:
            for _ in range(15):
                line = f.readline(16384)
                if not line:
                    break
                if not line.endswith("\n"):
                    # Discard remainder of oversized line (e.g. inline base64 attachments)
                    f.readline()
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                if obj.get("type") == "USER_INPUT" or obj.get("source") == "USER_EXPLICIT":
                    title = _extract_title_from_text(obj.get("content"))
                    if title:
                        return title
    except Exception:
        return ""
    return ""


def _fetch_ls_conversations(limit: int = RECENT_CONV_LIMIT) -> list[dict[str, Any]]:
    """Query Antigravity Language Server ConversationService if env vars are available."""
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    token = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not addr or not token:
        return []
    url = f"http://{addr}/product.v1.ConversationService/ListConversations"
    body = json.dumps({"pageSize": int(limit), "includeArchived": False}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": token,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return []

    convs = data.get("conversations") if isinstance(data, dict) else None
    if not isinstance(convs, list):
        return []

    out: list[dict[str, Any]] = []
    for c in convs:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or "").strip()
        if not cid:
            continue
        ann = c.get("annotations") if isinstance(c.get("annotations"), dict) else {}
        st = c.get("state") if isinstance(c.get("state"), dict) else {}
        title = str(ann.get("title") or st.get("summary") or "").strip()[:60]
        updated_at = _parse_rfc3339_ms(st.get("updateTime"))
        out.append({"id": cid, "title": title, "updatedAt": updated_at})
    return out


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return copy.deepcopy(default)


class ToneStore:
    """File-backed state, presets, slots, conversation targets, and PreInvocation session tracker."""

    def __init__(self, data_dir: str | Path | None = None, brain_dir: str | Path | None = None) -> None:
        self.data_dir = resolve_data_dir(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.brain_dir = resolve_brain_dir(brain_dir)
        self.default_sets_file = self.data_dir / "sets.default.json"
        if not self.default_sets_file.is_file():
            bundled = PLUGIN_ROOT / "data" / "sets.default.json"
            if bundled.is_file() and bundled.resolve() != self.default_sets_file.resolve():
                self.default_sets_file.write_text(bundled.read_text(encoding="utf-8"), encoding="utf-8")
        self.state_file = self.data_dir / "state.json"
        self.sessions_file = self.data_dir / "sessions.json"
        self.activity_file = self.data_dir / "activity.json"
        self.last_applied_file = self.data_dir / "last_applied.json"

    def load_default_sets(self) -> list[dict[str, Any]]:
        """Load built-in sets.default.json with safe fallback."""
        raw = _read_json(self.default_sets_file, None)
        if not isinstance(raw, list) or not raw:
            return copy.deepcopy(FALLBACK_SETS)
        out: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id") or "").strip()
            bounds = [int(b) for b in (item.get("bounds") or []) if isinstance(b, (int, float))]
            levels = item.get("levels") or []
            if not sid or not bounds or len(levels) != len(bounds):
                continue
            out.append(
                {
                    "id": sid,
                    "name": (str(item.get("name") or "").strip() or sid)[:12],
                    "bounds": bounds,
                    "levels": [
                        {
                            "name": (str(lv.get("name") or "").strip() or f"第 {i + 1} 段")[:24],
                            "text": str(lv.get("text") or "").strip()[:600],
                        }
                        for i, lv in enumerate(levels)
                        if isinstance(lv, dict)
                    ],
                }
            )
        return out or copy.deepcopy(FALLBACK_SETS)

    def _default_state(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "scope": SCOPE_ALL,
            "setId": SET_DEFAULT,
            "tone": TONE_DEFAULT,
            "customSets": {},
            "slots": [None] * SLOT_COUNT,
            "targetConversations": {},
            "pendingNextNew": False,
            "pendingIgnoredConvId": "",
            "updatedAt": _now_ms(),
        }

    def _normalize_state(self, raw: Any, sets: list[dict[str, Any]]) -> dict[str, Any]:
        base = self._default_state()
        if not isinstance(raw, dict):
            return base
        set_map = {s["id"]: s for s in sets}
        sid = str(raw.get("setId") or SET_DEFAULT)
        if sid not in set_map:
            sid = sets[0]["id"]

        enabled = bool(raw.get("enabled", False))
        scope = SCOPE_SELECTED if raw.get("scope") == SCOPE_SELECTED else SCOPE_ALL
        tone = clamp_tone(raw.get("tone", TONE_DEFAULT))

        custom_sets: dict[str, list[dict[str, str]]] = {}
        raw_custom = raw.get("customSets")
        if isinstance(raw_custom, dict):
            for k, arr in raw_custom.items():
                if k in set_map and isinstance(arr, list) and len(arr) == len(set_map[k]["levels"]):
                    cleaned = []
                    for i, lv in enumerate(arr):
                        if isinstance(lv, dict):
                            cleaned.append(
                                {
                                    "name": (str(lv.get("name") or "").strip() or set_map[k]["levels"][i]["name"])[:24],
                                    "text": str(lv.get("text") or "").strip()[:600],
                                }
                            )
                        else:
                            cleaned.append(copy.deepcopy(set_map[k]["levels"][i]))
                    custom_sets[k] = cleaned

        slots: list[dict[str, Any] | None] = [None] * SLOT_COUNT
        raw_slots = raw.get("slots")
        if isinstance(raw_slots, list):
            for idx in range(min(SLOT_COUNT, len(raw_slots))):
                sl = raw_slots[idx]
                if isinstance(sl, dict):
                    sl_sid = str(sl.get("setId") or SET_DEFAULT)
                    if sl_sid not in set_map:
                        sl_sid = sets[0]["id"]
                    slots[idx] = {
                        "setId": sl_sid,
                        "tone": clamp_tone(sl.get("tone", TONE_DEFAULT)),
                    }

        targets: dict[str, dict[str, Any]] = {}
        raw_targets = raw.get("targetConversations")
        if isinstance(raw_targets, dict):
            for k, item in raw_targets.items():
                cid = str(k or "").strip()
                if not cid or not isinstance(item, dict):
                    continue
                t_sid = str(item.get("setId") or sid)
                if t_sid not in set_map:
                    t_sid = sid
                try:
                    added_at = int(item.get("addedAt") or 0)
                except (TypeError, ValueError):
                    added_at = 0
                targets[cid] = {
                    "id": cid,
                    "title": str(item.get("title") or "").strip()[:60],
                    "override": bool(item.get("override", False)),
                    "setId": t_sid,
                    "tone": clamp_tone(item.get("tone", tone)),
                    "addedAt": added_at,
                }
        if len(targets) > MAX_TARGETS:
            ordered = sorted(targets.items(), key=lambda kv: int(kv[1].get("addedAt", 0)), reverse=True)
            targets = dict(ordered[:MAX_TARGETS])

        return {
            "enabled": enabled,
            "scope": scope,
            "setId": sid,
            "tone": tone,
            "customSets": custom_sets,
            "slots": slots,
            "targetConversations": targets,
            "pendingNextNew": bool(raw.get("pendingNextNew", False)),
            "pendingIgnoredConvId": str(raw.get("pendingIgnoredConvId") or "").strip(),
            "updatedAt": int(raw.get("updatedAt") or _now_ms()),
        }

    def load_state(self) -> dict[str, Any]:
        sets = self.load_default_sets()
        raw = _read_json(self.state_file, None)
        return self._normalize_state(raw, sets)

    def save_state(self, state: dict[str, Any]) -> dict[str, Any]:
        sets = self.load_default_sets()
        norm = self._normalize_state(state, sets)
        norm["updatedAt"] = _now_ms()
        _atomic_write_json(self.state_file, norm)
        return norm

    def _load_activity(self) -> dict[str, Any]:
        raw = _read_json(self.activity_file, {})
        if not isinstance(raw, dict):
            return {"lastActiveConversationId": "", "seen": {}}
        seen_raw = raw.get("seen")
        seen: dict[str, dict[str, Any]] = {}
        if isinstance(seen_raw, dict):
            for k, v in seen_raw.items():
                cid = str(k or "").strip()
                if cid and isinstance(v, dict):
                    seen[cid] = {
                        "title": str(v.get("title") or "").strip()[:60],
                        "lastSeenAt": int(v.get("lastSeenAt") or 0),
                    }
        return {
            "lastActiveConversationId": str(raw.get("lastActiveConversationId") or "").strip(),
            "seen": seen,
        }

    def _save_activity(self, activity: dict[str, Any]) -> None:
        seen = activity.get("seen")
        if isinstance(seen, dict) and len(seen) > MAX_SESSIONS:
            ordered = sorted(seen.items(), key=lambda kv: int(kv[1].get("lastSeenAt", 0)), reverse=True)
            activity = {
                "lastActiveConversationId": str(activity.get("lastActiveConversationId") or "").strip(),
                "seen": dict(ordered[:MAX_SESSIONS]),
            }
        _atomic_write_json(self.activity_file, activity)

    def _collect_recent_entries(self, limit: int = RECENT_CONV_LIMIT, state: dict[str, Any] | None = None, activity: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        st = state if state is not None else self.load_state()
        act = activity if activity is not None else self._load_activity()
        _, quarantined = _load_tavern_moat_cids()
        merged: dict[str, dict[str, Any]] = {}

        def _upsert(cid: str, title: str, updated_at: int, priority_title: bool = False) -> None:
            if not cid or cid == "default" or cid in quarantined:
                return
            cur = merged.get(cid)
            if cur is None:
                merged[cid] = {"id": cid, "title": title, "updatedAt": updated_at}
                return
            if updated_at > cur["updatedAt"]:
                cur["updatedAt"] = updated_at
            if title and (priority_title or not cur["title"]):
                cur["title"] = title

        # 3. Existing activity & targetConversations
        for cid, info in (act.get("seen") or {}).items():
            _upsert(cid, str(info.get("title") or "").strip(), int(info.get("lastSeenAt") or 0))
        for cid, info in (st.get("targetConversations") or {}).items():
            _upsert(cid, str(info.get("title") or "").strip(), int(info.get("addedAt") or 0))

        # 2. Local brain directory scan
        if self.brain_dir.is_dir():
            candidates: list[tuple[float, Path]] = []
            try:
                for d in self.brain_dir.iterdir():
                    if not d.is_dir() or not UUID_RE.fullmatch(d.name):
                        continue
                    tf = d / ".system_generated" / "logs" / "transcript.jsonl"
                    try:
                        mtime = tf.stat().st_mtime if tf.is_file() else d.stat().st_mtime
                    except OSError:
                        continue
                    candidates.append((mtime, d))
            except OSError:
                candidates = []
            candidates.sort(key=lambda pair: pair[0], reverse=True)
            for mtime, d in candidates[:limit]:
                tf = d / ".system_generated" / "logs" / "transcript.jsonl"
                title = _extract_title_from_transcript(tf)
                _upsert(d.name, title, int(mtime * 1000), priority_title=bool(title))

        # 1. Antigravity Language Server ConversationService (highest title priority)
        for item in _fetch_ls_conversations(limit=limit):
            _upsert(item["id"], item["title"], int(item.get("updatedAt") or 0), priority_title=True)

        ordered = sorted(merged.values(), key=lambda x: int(x.get("updatedAt") or 0), reverse=True)
        return ordered[:limit]

    def resolve_current_conversation_id(self, recent: list[dict[str, Any]] | None = None) -> str:
        _, quarantined = _load_tavern_moat_cids()
        env_cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
        if env_cid and env_cid not in quarantined:
            return env_cid
        act = self._load_activity()
        last_cid = str(act.get("lastActiveConversationId") or "").strip()
        if last_cid and last_cid not in quarantined:
            return last_cid
        items = recent if recent is not None else self._collect_recent_entries(limit=10, activity=act)
        if items:
            newest_ms = int(items[0].get("updatedAt") or 0)
            if newest_ms and (_now_ms() - newest_ms) <= RECENT_ACTIVE_WINDOW_MS:
                return str(items[0]["id"])
        return ""

    def list_recent_conversations(self, limit: int = RECENT_CONV_LIMIT) -> list[dict[str, Any]]:
        state = self.load_state()
        act = self._load_activity()
        targets = state.get("targetConversations") or {}
        entries = self._collect_recent_entries(limit=limit, state=state, activity=act)
        cur_cid = self.resolve_current_conversation_id(recent=entries)
        out: list[dict[str, Any]] = []
        for item in entries:
            cid = item["id"]
            title = item["title"] or f"对话 {cid[:8]}"
            out.append(
                {
                    "id": cid,
                    "title": title,
                    "updatedAt": int(item.get("updatedAt") or 0),
                    "isTarget": cid in targets,
                    "isCurrent": bool(cur_cid and cid == cur_cid),
                }
            )
        return out

    def resolve_effective_sets(self, state: dict[str, Any]) -> list[dict[str, Any]]:
        """Merge default sets with per-set custom level overrides."""
        defaults = self.load_default_sets()
        custom_sets = state.get("customSets") or {}
        merged: list[dict[str, Any]] = []
        for s in defaults:
            sid = s["id"]
            is_custom = sid in custom_sets and len(custom_sets[sid]) == len(s["levels"])
            levels = copy.deepcopy(custom_sets[sid]) if is_custom else copy.deepcopy(s["levels"])
            merged.append(
                {
                    "id": sid,
                    "name": s["name"],
                    "bounds": list(s["bounds"]),
                    "levels": levels,
                    "isCustom": is_custom,
                }
            )
        return merged

    def resolve_tone_info(
        self,
        state: dict[str, Any],
        set_id: str,
        tone: int,
    ) -> tuple[dict[str, Any], int, dict[str, str]]:
        sets = self.resolve_effective_sets(state)
        set_map = {s["id"]: s for s in sets}
        active_set = set_map.get(set_id, sets[0])
        clamped = clamp_tone(tone)
        idx = level_index_of(clamped, active_set["bounds"])
        level = active_set["levels"][idx]
        return active_set, idx, level

    def resolve_active_info(self, state: dict[str, Any]) -> tuple[dict[str, Any], int, dict[str, str]]:
        return self.resolve_tone_info(state, state["setId"], state["tone"])

    def get_snapshot(self, include_recent: bool = True) -> dict[str, Any]:
        """Return full view payload for UI & MCP tools."""
        state = self.load_state()
        sets = self.resolve_effective_sets(state)
        active_set, level_idx, level = self.resolve_active_info(state)
        act = self._load_activity()

        if include_recent:
            recent = self.list_recent_conversations(limit=RECENT_CONV_LIMIT)
            cur_cid = self.resolve_current_conversation_id(recent=recent)
        else:
            recent = []
            cur_cid = self.resolve_current_conversation_id(recent=[])

        title_map: dict[str, str] = {}
        for cid, info in (act.get("seen") or {}).items():
            if info.get("title"):
                title_map[cid] = str(info["title"])
        for item in recent:
            if item.get("title"):
                title_map[item["id"]] = str(item["title"])

        targets_list: list[dict[str, Any]] = []
        raw_targets = state.get("targetConversations") or {}
        for cid, t in sorted(raw_targets.items(), key=lambda kv: int(kv[1].get("addedAt", 0)), reverse=True):
            is_override = bool(t.get("override", False))
            eff_sid = t["setId"] if is_override else state["setId"]
            eff_tone = clamp_tone(t["tone"]) if is_override else state["tone"]
            eff_set, _, eff_level = self.resolve_tone_info(state, eff_sid, eff_tone)
            display_title = str(t.get("title") or "").strip() or title_map.get(cid, "") or f"对话 {cid[:8]}"
            targets_list.append(
                {
                    "id": cid,
                    "title": display_title,
                    "override": is_override,
                    "setId": t["setId"],
                    "tone": clamp_tone(t["tone"]),
                    "addedAt": int(t.get("addedAt") or 0),
                    "effectiveSetId": eff_set["id"],
                    "effectiveSetName": eff_set["name"],
                    "effectiveTone": eff_tone,
                    "effectiveLevelName": eff_level["name"],
                    "isCurrent": bool(cur_cid and cid == cur_cid),
                }
            )

        last_applied = _read_json(
            self.last_applied_file,
            {
                "enabled": False,
                "conversationId": "",
                "conversationTitle": "",
                "scope": state["scope"],
                "setId": "",
                "setName": "",
                "tone": None,
                "levelName": "",
                "chars": 0,
                "mode": "none",
                "at": 0,
                "preview": "",
            },
        )
        return {
            "enabled": state["enabled"],
            "scope": state["scope"],
            "pendingNextNew": state["pendingNextNew"],
            "currentConversationId": cur_cid,
            "currentConversationTitle": title_map.get(cur_cid, "") if cur_cid else "",
            "targetConversations": targets_list,
            "targetCount": len(targets_list),
            "recentConversations": recent,
            "setId": active_set["id"],
            "setName": active_set["name"],
            "tone": state["tone"],
            "levelIndex": level_idx,
            "levelName": level["name"],
            "levelText": level["text"],
            "slots": state["slots"],
            "sets": sets,
            "lastApplied": last_applied,
            "updatedAt": state["updatedAt"],
        }

    def update_state(
        self,
        enabled: bool | None = None,
        set_id: str | None = None,
        tone: int | None = None,
        slot_index: int | None = None,
        scope: str | None = None,
    ) -> dict[str, Any]:
        state = self.load_state()
        sets = self.load_default_sets()
        valid_ids = {s["id"] for s in sets}

        if scope is not None:
            sc = str(scope).strip()
            if sc not in (SCOPE_ALL, SCOPE_SELECTED):
                raise ValueError(f"scope 必须是 {SCOPE_ALL} 或 {SCOPE_SELECTED}")
            state["scope"] = sc

        if slot_index is not None:
            if not (0 <= slot_index < SLOT_COUNT):
                raise ValueError(f"slot_index 必须在 0 到 {SLOT_COUNT - 1} 之间")
            slot = state["slots"][slot_index]
            if not slot:
                raise ValueError(f"收藏位 {slot_index + 1} 为空")
            state["setId"] = slot["setId"]
            state["tone"] = clamp_tone(slot["tone"])
            if enabled is not None:
                state["enabled"] = bool(enabled)
            else:
                state["enabled"] = True
        else:
            if enabled is not None:
                state["enabled"] = bool(enabled)
            if set_id is not None:
                sid = str(set_id).strip()
                if sid not in valid_ids:
                    raise ValueError(f"未知口吻套 ID: {sid}，可选: {sorted(valid_ids)}")
                state["setId"] = sid
            if tone is not None:
                state["tone"] = clamp_tone(tone)

        self.save_state(state)
        return self.get_snapshot()

    def add_target_conversation(
        self,
        conversation_id: str | None = None,
        title: str | None = None,
        override: bool | None = None,
        set_id: str | None = None,
        tone: int | None = None,
        switch_to_selected: bool = True,
        auto_enable: bool = False,
    ) -> tuple[dict[str, Any], str]:
        state = self.load_state()
        sets = self.load_default_sets()
        valid_ids = {s["id"] for s in sets}
        recent = self.list_recent_conversations(limit=RECENT_CONV_LIMIT)

        raw_cid = str(conversation_id or "").strip()
        if not raw_cid or raw_cid == "current":
            cid = self.resolve_current_conversation_id(recent=recent)
            if not cid:
                raise ValueError("尚未检测到活跃对话 ID，请先从列表选择或手动输入对话 ID，或使用「预约下一新对话」。")
        else:
            cid = raw_cid

        existing = state["targetConversations"].get(cid)
        resolved_title = str(title or "").strip()[:60]
        if not resolved_title and existing:
            resolved_title = str(existing.get("title") or "").strip()
        if not resolved_title:
            for item in recent:
                if item["id"] == cid and item.get("title"):
                    resolved_title = str(item["title"])[:60]
                    break
        if not resolved_title:
            act = self._load_activity()
            seen_item = (act.get("seen") or {}).get(cid)
            if seen_item and seen_item.get("title"):
                resolved_title = str(seen_item["title"])[:60]

        if set_id is not None:
            eff_sid = str(set_id).strip()
            if eff_sid not in valid_ids:
                raise ValueError(f"未知口吻套 ID: {eff_sid}，可选: {sorted(valid_ids)}")
        else:
            eff_sid = existing["setId"] if existing else state["setId"]

        eff_tone = clamp_tone(tone) if tone is not None else (existing["tone"] if existing else state["tone"])

        if override is not None:
            eff_override = bool(override)
        elif set_id is not None or tone is not None:
            eff_override = True
        elif existing is not None:
            eff_override = bool(existing.get("override", False))
        else:
            eff_override = False

        state["targetConversations"][cid] = {
            "id": cid,
            "title": resolved_title,
            "override": eff_override,
            "setId": eff_sid,
            "tone": eff_tone,
            "addedAt": _now_ms(),
        }

        if switch_to_selected:
            state["scope"] = SCOPE_SELECTED
        if auto_enable:
            state["enabled"] = True

        self.save_state(state)
        snap = self.get_snapshot()
        label = resolved_title or f"对话 {cid[:8]}"
        if eff_override:
            eff_set, _, eff_lv = self.resolve_tone_info(state, eff_sid, eff_tone)
            notice = f"已指定对话「{label}」并锁定专属档位：{eff_set['name']} {eff_tone}/10·{eff_lv['name']}。"
        else:
            notice = f"已指定对话「{label}」（跟随旋钮）。"
        return snap, notice

    def update_target_conversation(
        self,
        conversation_id: str,
        override: bool | None = None,
        set_id: str | None = None,
        tone: int | None = None,
        title: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        state = self.load_state()
        sets = self.load_default_sets()
        valid_ids = {s["id"] for s in sets}

        raw_cid = str(conversation_id or "").strip()
        cid = self.resolve_current_conversation_id() if raw_cid == "current" else raw_cid
        if not cid or cid not in state["targetConversations"]:
            raise ValueError(f"目标对话未在指定列表中：{cid or '(空)'}")

        entry = dict(state["targetConversations"][cid])
        if title is not None:
            entry["title"] = str(title).strip()[:60]
        if set_id is not None:
            sid = str(set_id).strip()
            if sid not in valid_ids:
                raise ValueError(f"未知口吻套 ID: {sid}，可选: {sorted(valid_ids)}")
            entry["setId"] = sid
        if tone is not None:
            entry["tone"] = clamp_tone(tone)
        if override is not None:
            entry["override"] = bool(override)
        elif set_id is not None or tone is not None:
            entry["override"] = True

        state["targetConversations"][cid] = entry
        self.save_state(state)
        snap = self.get_snapshot()
        label = entry.get("title") or f"对话 {cid[:8]}"
        if entry["override"]:
            eff_set, _, eff_lv = self.resolve_tone_info(state, entry["setId"], entry["tone"])
            notice = f"已将「{label}」锁定为专属档位：{eff_set['name']} {entry['tone']}/10·{eff_lv['name']}。"
        else:
            notice = f"已将「{label}」切换为跟随旋钮。"
        return snap, notice

    def remove_target_conversation(self, conversation_id: str | None = None) -> tuple[dict[str, Any], str]:
        state = self.load_state()
        raw_cid = str(conversation_id or "").strip()
        cid = self.resolve_current_conversation_id() if (not raw_cid or raw_cid == "current") else raw_cid
        if not cid:
            return self.get_snapshot(), "当前未检测到活跃对话 ID。"
        removed = state["targetConversations"].pop(cid, None)
        if removed:
            self.save_state(state)
            label = removed.get("title") or f"对话 {cid[:8]}"
            return self.get_snapshot(), f"已移出指定对话「{label}」。"
        return self.get_snapshot(), f"对话 {cid[:8]} 不在指定列表中。"

    def clear_target_conversations(self) -> tuple[dict[str, Any], str]:
        state = self.load_state()
        count = len(state["targetConversations"])
        state["targetConversations"] = {}
        state["pendingNextNew"] = False
        state["pendingIgnoredConvId"] = ""
        self.save_state(state)
        return self.get_snapshot(), f"已清空全部 {count} 个指定对话。" if count else "指定对话列表本就为空。"

    def set_pending_next_new(
        self,
        enabled: bool,
        switch_to_selected: bool = True,
        auto_enable: bool = False,
    ) -> tuple[dict[str, Any], str]:
        state = self.load_state()
        if enabled:
            state["pendingNextNew"] = True
            state["pendingIgnoredConvId"] = self.resolve_current_conversation_id()
            if switch_to_selected:
                state["scope"] = SCOPE_SELECTED
            if auto_enable:
                state["enabled"] = True
            self.save_state(state)
            return self.get_snapshot(), "已预约：下一个新建对话首轮将自动加入指定列表并生效。"
        state["pendingNextNew"] = False
        state["pendingIgnoredConvId"] = ""
        self.save_state(state)
        return self.get_snapshot(), "已取消预约下一新对话。"

    def save_slot(self, slot_index: int) -> dict[str, Any]:
        if not (0 <= slot_index < SLOT_COUNT):
            raise ValueError(f"slot_index 必须在 0 到 {SLOT_COUNT - 1} 之间")
        state = self.load_state()
        state["slots"][slot_index] = {"setId": state["setId"], "tone": state["tone"]}
        self.save_state(state)
        return self.get_snapshot()

    def clear_slot(self, slot_index: int) -> dict[str, Any]:
        if not (0 <= slot_index < SLOT_COUNT):
            raise ValueError(f"slot_index 必须在 0 到 {SLOT_COUNT - 1} 之间")
        state = self.load_state()
        state["slots"][slot_index] = None
        self.save_state(state)
        return self.get_snapshot()

    def save_levels(self, set_id: str, levels: list[dict[str, str]]) -> dict[str, Any]:
        defaults = {s["id"]: s for s in self.load_default_sets()}
        if set_id not in defaults:
            raise ValueError(f"未知口吻套 ID: {set_id}")
        expected_len = len(defaults[set_id]["levels"])
        if not isinstance(levels, list) or len(levels) != expected_len:
            raise ValueError(f"{set_id} 需要 {expected_len} 个档位，实际收到 {len(levels) if isinstance(levels, list) else 0}")

        state = self.load_state()
        cleaned: list[dict[str, str]] = []
        for i, lv in enumerate(levels):
            if not isinstance(lv, dict):
                raise ValueError(f"第 {i + 1} 档格式无效")
            name = str(lv.get("name") or "").strip()[:24] or defaults[set_id]["levels"][i]["name"]
            text = str(lv.get("text") or "").strip()[:600]
            cleaned.append({"name": name, "text": text})
        state["customSets"][set_id] = cleaned
        self.save_state(state)
        return self.get_snapshot()

    def edit_single_level(
        self,
        set_id: str,
        level_index: int | None = None,
        name: str | None = None,
        text: str | None = None,
        reset: bool = False,
    ) -> dict[str, Any]:
        if reset:
            return self.reset_levels(set_id)
        defaults = {s["id"]: s for s in self.load_default_sets()}
        if set_id not in defaults:
            raise ValueError(f"未知口吻套 ID: {set_id}")
        state = self.load_state()
        current_sets = {s["id"]: s for s in self.resolve_effective_sets(state)}
        levels = copy.deepcopy(current_sets[set_id]["levels"])
        idx = level_index if level_index is not None else level_index_of(state["tone"], defaults[set_id]["bounds"])
        if not (0 <= idx < len(levels)):
            raise ValueError(f"level_index 超出范围 (0..{len(levels) - 1})")
        if name is not None:
            levels[idx]["name"] = str(name).strip()[:24] or levels[idx]["name"]
        if text is not None:
            levels[idx]["text"] = str(text).strip()[:600]
        state["customSets"][set_id] = levels
        self.save_state(state)
        return self.get_snapshot()

    def reset_levels(self, set_id: str) -> dict[str, Any]:
        defaults = {s["id"]: s for s in self.load_default_sets()}
        if set_id not in defaults:
            raise ValueError(f"未知口吻套 ID: {set_id}")
        state = self.load_state()
        state["customSets"].pop(set_id, None)
        self.save_state(state)
        return self.get_snapshot()

    def import_from_dsh(self, dsh_state_path: str | Path | None = None) -> tuple[dict[str, Any], str]:
        """Import tone/setId/slots/custom levels from DSH dsh-tone.json if present."""
        if dsh_state_path:
            src = Path(dsh_state_path).expanduser()
        else:
            env_src = os.environ.get("DSH_TONE_STATE_FILE", "").strip()
            src = Path(env_src).expanduser() if env_src else Path.home() / ".dsh" / "dsh-tone.json"

        if not src.is_file():
            return self.get_snapshot(), f"未找到 DSH 状态文件：{src}"

        raw = _read_json(src, None)
        if not isinstance(raw, dict):
            return self.get_snapshot(), f"DSH 状态文件格式无法解析：{src}"

        state = self.load_state()
        defaults = {s["id"]: s for s in self.load_default_sets()}
        sid = str(raw.get("setId") or SET_DEFAULT)
        if sid not in defaults:
            sid = SET_DEFAULT
        state["setId"] = sid
        state["tone"] = clamp_tone(raw.get("tone", TONE_DEFAULT))

        if isinstance(raw.get("slots"), list):
            new_slots: list[dict[str, Any] | None] = [None] * SLOT_COUNT
            for i in range(min(SLOT_COUNT, len(raw["slots"]))):
                sl = raw["slots"][i]
                if isinstance(sl, dict):
                    sl_sid = str(sl.get("setId") or sid)
                    if sl_sid not in defaults:
                        sl_sid = sid
                    new_slots[i] = {"setId": sl_sid, "tone": clamp_tone(sl.get("tone", state["tone"]))}
            state["slots"] = new_slots

        if raw.get("levelsCustom") is True and isinstance(raw.get("levels"), list):
            if len(raw["levels"]) == len(defaults[sid]["levels"]):
                state["customSets"][sid] = [
                    {
                        "name": (str(lv.get("name") or "").strip() or defaults[sid]["levels"][i]["name"])[:24],
                        "text": str(lv.get("text") or "").strip()[:600],
                    }
                    for i, lv in enumerate(raw["levels"])
                    if isinstance(lv, dict)
                ]

        self.save_state(state)
        snap = self.get_snapshot()
        return snap, f"已从 DSH 导入：{snap['setName']} · {snap['tone']}/10（{snap['levelName']}）及收藏位。"

    def _load_sessions(self) -> dict[str, dict[str, Any]]:
        raw = _read_json(self.sessions_file, {})
        return raw if isinstance(raw, dict) else {}

    def _save_sessions(self, sessions: dict[str, dict[str, Any]]) -> None:
        if len(sessions) > MAX_SESSIONS:
            ordered = sorted(sessions.items(), key=lambda kv: int(kv[1].get("at", 0)), reverse=True)
            sessions = dict(ordered[:MAX_SESSIONS])
        _atomic_write_json(self.sessions_file, sessions)

    def _save_last_applied(self, info: dict[str, Any]) -> None:
        _atomic_write_json(self.last_applied_file, info)

    def build_pre_invocation_result(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Compute PreInvocation Hook JSON response for Antigravity (no HTTP calls here)."""
        state = self.load_state()
        raw_cid = str(payload.get("conversationId") or "").strip()
        conv_id = raw_cid or "default"
        active_bound, quarantined = _load_tavern_moat_cids()
        if raw_cid and raw_cid in active_bound and not _has_tone_at_mention(payload.get("lastUserInput")):
            return {}
        try:
            inv_num = int(payload.get("invocationNum") or 0)
        except (TypeError, ValueError):
            inv_num = 0

        sessions = self._load_sessions()
        prev = sessions.get(conv_id)
        now = _now_ms()

        activity = self._load_activity()
        seen = activity.get("seen") or {}
        was_seen_before = (conv_id in seen) or (conv_id in sessions)

        conv_title = ""
        if raw_cid and raw_cid != "default" and raw_cid not in quarantined:
            prev_seen = seen.get(conv_id) or {}
            conv_title = str(prev_seen.get("title") or "").strip()
            if not conv_title:
                conv_title = _extract_title_from_text(payload.get("lastUserInput"))
            if not conv_title:
                tp = str(payload.get("transcriptPath") or "").strip()
                if tp:
                    conv_title = _extract_title_from_transcript(Path(tp))
            activity["lastActiveConversationId"] = conv_id
            seen[conv_id] = {"title": conv_title, "lastSeenAt": now}
            activity["seen"] = seen
            self._save_activity(activity)

        # Auto-bind next newly created conversation if pendingNextNew is armed
        if (
            state["enabled"] is True
            and state["scope"] == SCOPE_SELECTED
            and state.get("pendingNextNew") is True
            and raw_cid
            and raw_cid != "default"
            and conv_id not in state["targetConversations"]
            and not was_seen_before
            and conv_id != state.get("pendingIgnoredConvId", "")
            and inv_num <= 2
        ):
            state["targetConversations"][conv_id] = {
                "id": conv_id,
                "title": conv_title,
                "override": False,
                "setId": state["setId"],
                "tone": state["tone"],
                "addedAt": now,
            }
            state["pendingNextNew"] = False
            state["pendingIgnoredConvId"] = ""
            state = self.save_state(state)

        target_entry = state["targetConversations"].get(conv_id)
        if not state["enabled"]:
            is_active = False
            eff_set_id = state["setId"]
            eff_tone = state["tone"]
        elif state["scope"] == SCOPE_ALL:
            is_active = True
            if target_entry and target_entry.get("override") is True:
                eff_set_id = target_entry["setId"]
                eff_tone = clamp_tone(target_entry["tone"])
            else:
                eff_set_id = state["setId"]
                eff_tone = state["tone"]
        else:
            if target_entry is None:
                is_active = False
                eff_set_id = state["setId"]
                eff_tone = state["tone"]
            else:
                is_active = True
                if target_entry.get("override") is True:
                    eff_set_id = target_entry["setId"]
                    eff_tone = clamp_tone(target_entry["tone"])
                else:
                    eff_set_id = state["setId"]
                    eff_tone = state["tone"]

        resolved_title = (
            (target_entry.get("title") if target_entry else "")
            or conv_title
            or (f"对话 {conv_id[:8]}" if conv_id != "default" else "默认会话")
        )

        if not is_active:
            if prev and prev.get("enabled") is True:
                msg = "【语气档位已停用】从本句起恢复 Antigravity 默认正常沟通风格，不再延续前面几轮的特殊口吻。"
                sessions[conv_id] = {
                    "enabled": False,
                    "setId": eff_set_id,
                    "setName": "",
                    "tone": None,
                    "levelName": "",
                    "sig": "disabled",
                    "lastInvocationNum": inv_num,
                    "at": now,
                }
                self._save_sessions(sessions)
                self._save_last_applied(
                    {
                        "enabled": False,
                        "conversationId": conv_id,
                        "conversationTitle": resolved_title,
                        "scope": state["scope"],
                        "setId": "",
                        "setName": "",
                        "tone": None,
                        "levelName": "已停用（归零）",
                        "chars": len(msg),
                        "mode": "disabled",
                        "at": now,
                        "preview": msg,
                    }
                )
                return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
            return {}

        active_set, _, level = self.resolve_tone_info(state, eff_set_id, eff_tone)
        set_id = active_set["id"]
        set_name = active_set["name"]
        tone = eff_tone
        level_name = level["name"]
        level_text = level["text"]
        text_hash = hashlib.sha256(level_text.encode("utf-8")).hexdigest()[:12]
        sig = f"{set_id}:{tone}:{level_name}:{text_hash}"

        need_full = prev is None or prev.get("enabled") is not True or prev.get("sig") != sig
        if need_full:
            switch_note = ""
            if prev and prev.get("enabled") is True and (prev.get("tone") != tone or prev.get("setId") != set_id):
                prev_set_name = prev.get("setName") or prev.get("setId") or ""
                prev_tone = prev.get("tone")
                prev_level_name = prev.get("levelName") or ""
                switch_note = (
                    f"\n（上一轮还是 {prev_set_name} {prev_tone}/{TONE_MAX}·{prev_level_name}，"
                    f"这一轮换成了 {set_name} {tone}/{TONE_MAX}·{level_name}；"
                    "前面几轮的口气不要跟着学，从这一句起重新开始。）"
                )
            restraint_note = "\n本档克制表达，不使用多余表情符号。" if tone <= 6 else ""
            full_text = f"【语气档位 {tone}/{TONE_MAX}·{level_name}】{level_text}{switch_note}{restraint_note}"

            sessions[conv_id] = {
                "enabled": True,
                "setId": set_id,
                "setName": set_name,
                "tone": tone,
                "levelName": level_name,
                "sig": sig,
                "lastInvocationNum": inv_num,
                "at": now,
            }
            self._save_sessions(sessions)
            self._save_last_applied(
                {
                    "enabled": True,
                    "conversationId": conv_id,
                    "conversationTitle": resolved_title,
                    "scope": state["scope"],
                    "setId": set_id,
                    "setName": set_name,
                    "tone": tone,
                    "levelName": level_name,
                    "chars": len(full_text),
                    "mode": "full",
                    "at": now,
                    "preview": full_text[:180],
                }
            )
            return {"injectSteps": [{"systemMessage": {"systemMessage": full_text}}]}

        prev_inv = int(prev.get("lastInvocationNum") or 0)
        if inv_num - prev_inv >= KEEPALIVE_INTERVAL:
            keepalive = f"【语气保持 {tone}/{TONE_MAX}·{level_name}】继续严格保持上述口吻与风格约束，不要滑回默认腔调。"
            prev["lastInvocationNum"] = inv_num
            prev["at"] = now
            sessions[conv_id] = prev
            self._save_sessions(sessions)
            self._save_last_applied(
                {
                    "enabled": True,
                    "conversationId": conv_id,
                    "conversationTitle": resolved_title,
                    "scope": state["scope"],
                    "setId": set_id,
                    "setName": set_name,
                    "tone": tone,
                    "levelName": level_name,
                    "chars": len(keepalive),
                    "mode": "keepalive",
                    "at": now,
                    "preview": keepalive,
                }
            )
            return {"injectSteps": [{"systemMessage": {"systemMessage": keepalive}}]}

        return {}
