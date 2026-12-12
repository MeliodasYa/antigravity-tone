"""Pure-Python stdio MCP Server & MCP App host for agy-tone."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from tone_store import SCOPE_SELECTED, ToneStore  # noqa: E402

SERVER_INFO = {"name": "agy-tone", "version": "1.1.0"}
SUPPORTED_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]
APP_URI = "ui://agy-tone/app.html"


def _resolve_ui_html_path() -> Path:
    override = os.environ.get("AGY_TONE_APP_HTML", "").strip()
    if override:
        return Path(override)
    return PLUGIN_ROOT / "ui" / "dist" / "app.html"


APP_RESOURCE = {
    "uri": APP_URI,
    "name": "Tone Knob",
    "description": "Apple HIG 风格的 Antigravity 动态语气档位控制面板。",
    "mimeType": "text/html;profile=mcp-app",
    "_meta": {"ui": {"prefersBorder": False}},
}

APP_ONLY_META = {"ui": {"visibility": ["app"]}}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "tone_open_panel",
        "title": "Tone Knob",
        "description": (
            "打开「语气旋钮」交互面板（支持侧边辅助面板与全屏视图），"
            "可切换全部/指定对话生效范围、绑定或管理目标对话，并在 0–10 档位与三套口吻之间实时切换。"
        ),
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "Tone Knob"},
                    {"type": "global", "title": "Tone Knob"},
                ]
            },
        },
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "tone_get",
        "description": "查询当前语气旋钮的启用状态、生效范围（全部/仅指定对话）、指定对话列表、口吻套、档位、收藏位与最近一次 PreInvocation 注入状态。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "tone_set",
        "description": "设置语气旋钮状态：可开关 enabled、切换生效范围 scope、切换口吻套 set_id、调整档位 tone (0–10)，或应用收藏位 slot_index (0–4)。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "enabled": {"type": "boolean", "description": "是否启用动态语气注入"},
                "scope": {
                    "type": "string",
                    "enum": ["all", "selected"],
                    "description": "生效范围：all（全部对话）/ selected（仅指定对话）",
                },
                "set_id": {
                    "type": "string",
                    "enum": ["default", "duandaoqian", "yingdaoruan"],
                    "description": "口吻套 ID：default（默认）/ duandaoqian（由端到欠）/ yingdaoruan（由硬到软）",
                },
                "tone": {"type": "integer", "minimum": 0, "maximum": 10, "description": "语气档位 0–10"},
                "slot_index": {"type": "integer", "minimum": 0, "maximum": 4, "description": "应用收藏位索引 0–4"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "tone_bind_conversation",
        "description": (
            "管理语气旋钮的指定对话作用域：绑定当前对话或指定对话（支持跟随全局旋钮或锁定该对话专属口吻档位）、"
            "移出/清空指定对话、预约下一个新建对话自动绑定，或列出最近对话标题与 ID。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "remove", "clear", "bind_current", "bind_next_new", "cancel_next_new", "list_recent"],
                    "description": (
                        "add=添加指定对话（可附带专属口吻/档位）；bind_current=绑定当前对话；"
                        "remove=移出指定对话；clear=清空全部指定对话；bind_next_new=预约下一新对话；"
                        "cancel_next_new=取消预约；list_recent=列出最近对话"
                    ),
                },
                "conversation_id": {
                    "type": "string",
                    "description": "目标对话 ID；传 'current' 或留空（在 bind_current/add/remove 时）表示当前活跃对话",
                },
                "title": {"type": "string", "description": "可选自定义显示标题"},
                "override": {
                    "type": "boolean",
                    "description": "false=跟随主旋钮变动，true=锁定该对话专属口吻与档位",
                },
                "set_id": {
                    "type": "string",
                    "enum": ["default", "duandaoqian", "yingdaoruan"],
                    "description": "该对话专属口吻套 ID（指定时默认自动开启 override=true）",
                },
                "tone": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 10,
                    "description": "该对话专属档位 0–10（指定时默认自动开启 override=true）",
                },
                "auto_enable": {
                    "type": "boolean",
                    "description": "绑定时是否顺手打开总开关并切到仅指定对话模式（默认 true）",
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "tone_edit_level",
        "description": "修改指定口吻套某一段的名称与注入文案，或传入 reset=true 恢复该套默认文案。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "set_id": {
                    "type": "string",
                    "enum": ["default", "duandaoqian", "yingdaoruan"],
                    "description": "目标口吻套 ID",
                },
                "level_index": {"type": "integer", "minimum": 0, "maximum": 4, "description": "要修改的段位索引（0 开始）；不填则改当前档位所在段"},
                "name": {"type": "string", "description": "新的段位名称（最多 24 字）"},
                "text": {"type": "string", "description": "新的注入文案（最多 600 字）"},
                "reset": {"type": "boolean", "description": "为 true 时恢复该口吻套的默认文案"},
            },
            "required": ["set_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_get_state",
        "description": "App 内部获取当前完整语气状态。",
        "_meta": APP_ONLY_META,
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "app_update_state",
        "description": "App 内部更新 enabled / scope / set_id / tone。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "enabled": {"type": "boolean"},
                "scope": {"type": "string", "enum": ["all", "selected"]},
                "set_id": {"type": "string"},
                "tone": {"type": "integer", "minimum": 0, "maximum": 10},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "app_add_target",
        "description": "App 内部添加指定对话。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string"},
                "title": {"type": "string"},
                "override": {"type": "boolean"},
                "set_id": {"type": "string"},
                "tone": {"type": "integer", "minimum": 0, "maximum": 10},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "app_update_target",
        "description": "App 内部更新指定对话的专属档位或跟随模式。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_id": {"type": "string"},
                "override": {"type": "boolean"},
                "set_id": {"type": "string"},
                "tone": {"type": "integer", "minimum": 0, "maximum": 10},
                "title": {"type": "string"},
            },
            "required": ["conversation_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_remove_target",
        "description": "App 内部移除指定对话。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {"conversation_id": {"type": "string"}},
            "required": ["conversation_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_clear_targets",
        "description": "App 内部清空全部指定对话。",
        "_meta": APP_ONLY_META,
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "app_set_pending_next",
        "description": "App 内部设置或取消预约下一新对话。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_refresh_conversations",
        "description": "App 内部刷新最近对话列表与状态。",
        "_meta": APP_ONLY_META,
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "app_save_slot",
        "description": "App 内部保存当前口吻套与档位到指定收藏位。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {"slot_index": {"type": "integer", "minimum": 0, "maximum": 4}},
            "required": ["slot_index"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_apply_slot",
        "description": "App 内部应用指定收藏位。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {"slot_index": {"type": "integer", "minimum": 0, "maximum": 4}},
            "required": ["slot_index"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_clear_slot",
        "description": "App 内部清空指定收藏位。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {"slot_index": {"type": "integer", "minimum": 0, "maximum": 4}},
            "required": ["slot_index"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_save_levels",
        "description": "App 内部保存整套自定义档位文案。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {
                "set_id": {"type": "string"},
                "levels": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "text": {"type": "string"},
                        },
                    },
                },
            },
            "required": ["set_id", "levels"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_reset_levels",
        "description": "App 内部恢复指定口吻套的默认文案。",
        "_meta": APP_ONLY_META,
        "inputSchema": {
            "type": "object",
            "properties": {"set_id": {"type": "string"}},
            "required": ["set_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "app_import_from_dsh",
        "description": "App 内部从 ~/.dsh/dsh-tone.json 导入档位与收藏位。",
        "_meta": APP_ONLY_META,
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _tool_result(text: str, structured: dict[str, Any] | None = None, is_error: bool = False) -> dict[str, Any]:
    res: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if structured is not None:
        res["structuredContent"] = structured
    if is_error:
        res["isError"] = True
    return res


def _format_summary(snap: dict[str, Any]) -> str:
    status = "已启用" if snap["enabled"] else "已停用"
    scope_label = f"仅指定对话（{snap.get('targetCount', 0)} 个）" if snap.get("scope") == SCOPE_SELECTED else "全部对话"
    if snap.get("pendingNextNew"):
        scope_label += " · 已预约下一新对话"

    targets = snap.get("targetConversations") or []
    if targets:
        target_parts = []
        for t in targets[:5]:
            mode_tag = (
                f"专属 {t['effectiveSetName']} {t['effectiveTone']}/10"
                if t.get("override")
                else "跟随旋钮"
            )
            cur_tag = "[当前]" if t.get("isCurrent") else ""
            target_parts.append(f"{cur_tag}{t['title']}({t['id'][:8]}:{mode_tag})")
        if len(targets) > 5:
            target_parts.append(f"…等共 {len(targets)} 个")
        target_line = "指定对话：" + "、".join(target_parts)
    else:
        target_line = "指定对话：暂无"

    la = snap.get("lastApplied") or {}
    if la.get("at"):
        conv_tag = la.get("conversationTitle") or (la.get("conversationId") or "")[:8] or "-"
        la_txt = (
            f"最近注入[{conv_tag}]：{la.get('setName') or '-'} {la.get('tone')}/10"
            f"（{la.get('levelName') or '-'}，{la.get('chars', 0)} 字，{la.get('mode')}）"
        )
    else:
        la_txt = "最近注入：暂无记录"

    return (
        f"语气旋钮状态：{status} | 生效范围：{scope_label} | 口吻套：{snap['setName']} ({snap['setId']}) | "
        f"当前档位：{snap['tone']}/10 · {snap['levelName']}\n{target_line}\n{la_txt}"
    )


def _reply_error(msg_id: Any, code: int, message: str) -> None:
    resp = {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}
    sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
    sys.stdout.flush()


class ToneMcpServer:
    """JSON-RPC 2.0 MCP server handling tools and MCP App UI resource."""

    def __init__(self, data_dir: str | Path | None = None, brain_dir: str | Path | None = None) -> None:
        self.store = ToneStore(data_dir=data_dir, brain_dir=brain_dir)

    def handle_tool_call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "tone_open_panel":
            snap = self.store.get_snapshot()
            return _tool_result("已打开「语气旋钮」交互面板。\n" + _format_summary(snap), structured=snap)

        if name == "tone_get":
            snap = self.store.get_snapshot()
            return _tool_result(_format_summary(snap), structured=snap)

        if name == "tone_set":
            snap = self.store.update_state(
                enabled=args.get("enabled"),
                set_id=args.get("set_id"),
                tone=args.get("tone"),
                slot_index=args.get("slot_index"),
                scope=args.get("scope"),
            )
            return _tool_result("已更新语气旋钮配置（下一轮调用生效）。\n" + _format_summary(snap), structured=snap)

        if name == "tone_bind_conversation":
            action = str(args.get("action") or "").strip()
            auto_enable = bool(args["auto_enable"]) if "auto_enable" in args and args["auto_enable"] is not None else True

            if action == "list_recent":
                snap = self.store.get_snapshot()
                recent = snap.get("recentConversations") or []
                lines = []
                for idx, r in enumerate(recent[:15], 1):
                    flags = []
                    if r.get("isCurrent"):
                        flags.append("当前")
                    if r.get("isTarget"):
                        flags.append("已指定")
                    flag_txt = f" [{'·'.join(flags)}]" if flags else ""
                    lines.append(f"{idx}. {r['title']}{flag_txt} | id={r['id']}")
                body = "\n".join(lines) if lines else "暂无可用最近对话记录。"
                return _tool_result("最近对话列表：\n" + body + "\n\n" + _format_summary(snap), structured=snap)

            if action in ("add", "bind_current"):
                cid = "current" if action == "bind_current" and not args.get("conversation_id") else args.get("conversation_id")
                snap, msg = self.store.add_target_conversation(
                    conversation_id=cid,
                    title=args.get("title"),
                    override=args.get("override"),
                    set_id=args.get("set_id"),
                    tone=args.get("tone"),
                    switch_to_selected=True,
                    auto_enable=auto_enable,
                )
                snap["notice"] = msg
                return _tool_result(msg + "\n" + _format_summary(snap), structured=snap)

            if action == "remove":
                snap, msg = self.store.remove_target_conversation(args.get("conversation_id"))
                snap["notice"] = msg
                return _tool_result(msg + "\n" + _format_summary(snap), structured=snap)

            if action == "clear":
                snap, msg = self.store.clear_target_conversations()
                snap["notice"] = msg
                return _tool_result(msg + "\n" + _format_summary(snap), structured=snap)

            if action == "bind_next_new":
                snap, msg = self.store.set_pending_next_new(True, switch_to_selected=True, auto_enable=auto_enable)
                snap["notice"] = msg
                return _tool_result(msg + "\n" + _format_summary(snap), structured=snap)

            if action == "cancel_next_new":
                snap, msg = self.store.set_pending_next_new(False)
                snap["notice"] = msg
                return _tool_result(msg + "\n" + _format_summary(snap), structured=snap)

            raise ValueError(f"未知操作 action: {action}")

        if name == "tone_edit_level":
            snap = self.store.edit_single_level(
                set_id=str(args["set_id"]),
                level_index=args.get("level_index"),
                name=args.get("name"),
                text=args.get("text"),
                reset=bool(args.get("reset", False)),
            )
            return _tool_result("已更新档位文案。\n" + _format_summary(snap), structured=snap)

        if name == "app_get_state":
            snap = self.store.get_snapshot()
            return _tool_result(_format_summary(snap), structured=snap)

        if name == "app_update_state":
            snap = self.store.update_state(
                enabled=args.get("enabled"),
                set_id=args.get("set_id"),
                tone=args.get("tone"),
                scope=args.get("scope"),
            )
            return _tool_result(_format_summary(snap), structured=snap)

        if name == "app_add_target":
            snap, msg = self.store.add_target_conversation(
                conversation_id=args.get("conversation_id"),
                title=args.get("title"),
                override=args.get("override"),
                set_id=args.get("set_id"),
                tone=args.get("tone"),
                switch_to_selected=True,
                auto_enable=False,
            )
            snap["notice"] = msg
            return _tool_result(msg, structured=snap)

        if name == "app_update_target":
            snap, msg = self.store.update_target_conversation(
                conversation_id=str(args["conversation_id"]),
                override=args.get("override"),
                set_id=args.get("set_id"),
                tone=args.get("tone"),
                title=args.get("title"),
            )
            snap["notice"] = msg
            return _tool_result(msg, structured=snap)

        if name == "app_remove_target":
            snap, msg = self.store.remove_target_conversation(str(args["conversation_id"]))
            snap["notice"] = msg
            return _tool_result(msg, structured=snap)

        if name == "app_clear_targets":
            snap, msg = self.store.clear_target_conversations()
            snap["notice"] = msg
            return _tool_result(msg, structured=snap)

        if name == "app_set_pending_next":
            snap, msg = self.store.set_pending_next_new(
                enabled=bool(args["enabled"]),
                switch_to_selected=True,
                auto_enable=False,
            )
            snap["notice"] = msg
            return _tool_result(msg, structured=snap)

        if name == "app_refresh_conversations":
            snap = self.store.get_snapshot()
            snap["notice"] = f"已刷新最近对话（{len(snap.get('recentConversations') or [])} 条）"
            return _tool_result("已刷新最近对话。", structured=snap)

        if name == "app_save_slot":
            snap = self.store.save_slot(int(args["slot_index"]))
            return _tool_result("已保存收藏位。", structured=snap)

        if name == "app_apply_slot":
            snap = self.store.update_state(slot_index=int(args["slot_index"]))
            return _tool_result(_format_summary(snap), structured=snap)

        if name == "app_clear_slot":
            snap = self.store.clear_slot(int(args["slot_index"]))
            return _tool_result("已清空收藏位。", structured=snap)

        if name == "app_save_levels":
            snap = self.store.save_levels(str(args["set_id"]), list(args["levels"]))
            return _tool_result("已保存自定义档位文案。", structured=snap)

        if name == "app_reset_levels":
            snap = self.store.reset_levels(str(args["set_id"]))
            return _tool_result("已恢复默认文案。", structured=snap)

        if name == "app_import_from_dsh":
            snap, msg = self.store.import_from_dsh()
            snap["notice"] = msg
            return _tool_result(msg, structured=snap)

        raise ValueError(f"Unknown tool: {name}")

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        msg_id = msg.get("id")
        is_notification = msg_id is None
        params = msg.get("params") or {}

        if method == "initialize":
            req_ver = params.get("protocolVersion")
            proto = req_ver if req_ver in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": SERVER_INFO,
                    "instructions": (
                        "agy-tone 为 Antigravity 提供侧边栏语气旋钮面板与动态语气注入控制。"
                        "调用 tone_open_panel 打开界面，用 tone_set 切换开关/作用域/口吻/0-10档位，"
                        "或用 tone_bind_conversation 指定特定对话或预约下一新对话生效。"
                    ),
                },
            }

        if method in ("notifications/initialized", "notifications/cancelled"):
            return None

        if method == "ping":
            return None if is_notification else {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"resources": [APP_RESOURCE]}}

        if method == "resources/read":
            uri = str(params.get("uri") or "")
            if uri != APP_URI:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": f"Unknown resource URI: {uri}"},
                }
            ui_path = _resolve_ui_html_path()
            if not ui_path.exists():
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32603, "message": f"UI bundle missing: {ui_path}"},
                }
            html = ui_path.read_text(encoding="utf-8")
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "contents": [
                        {
                            "uri": APP_URI,
                            "mimeType": "text/html;profile=mcp-app",
                            "text": html,
                        }
                    ]
                },
            }

        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"prompts": []}}

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") or {}
            try:
                res = self.handle_tool_call(tool_name, tool_args)
                return {"jsonrpc": "2.0", "id": msg_id, "result": res}
            except Exception as exc:
                state = None
                if tool_name.startswith("app_"):
                    try:
                        state = self.store.get_snapshot()
                    except Exception:
                        state = None
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": _tool_result(f"执行失败: {exc}", structured=state, is_error=True),
                }

        if not is_notification:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="agy-tone MCP Server")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--brain-dir", default=None)
    args, _ = parser.parse_known_args()

    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.flush()
        sys.stdout.reconfigure(encoding="utf-8")

    server = ToneMcpServer(data_dir=args.data_dir, brain_dir=args.brain_dir)

    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"[agy-tone] invalid JSON: {exc}", file=sys.stderr)
            _reply_error(None, -32700, "Parse error")
            continue
        try:
            resp = server.handle_message(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            print(f"[agy-tone] unhandled error: {exc}", file=sys.stderr)
            if msg.get("id") is not None:
                _reply_error(msg.get("id"), -32603, str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
