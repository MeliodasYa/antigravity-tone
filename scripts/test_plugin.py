"""End-to-end tests for agy-tone store, conversation scoping, PreInvocation hook, and MCP stdio server."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

from tone_store import ToneStore  # noqa: E402


def _write_transcript(brain_dir: Path, cid: str, user_text: str, mtime: float) -> None:
    log_dir = brain_dir / cid / ".system_generated" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    tf = log_dir / "transcript.jsonl"
    row = {
        "step_index": 0,
        "source": "USER_EXPLICIT",
        "type": "USER_INPUT",
        "content": f"<USER_REQUEST>\n{user_text}\n</USER_REQUEST>",
    }
    tf.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    os.utime(tf, (mtime, mtime))


def test_store_and_hook_logic(tmp_dir: Path) -> None:
    store = ToneStore(data_dir=tmp_dir / "data", brain_dir=tmp_dir / "brain")
    snap = store.get_snapshot(include_recent=False)
    assert snap["enabled"] is False
    assert snap["scope"] == "all"
    assert snap["setId"] == "default"
    assert snap["tone"] == 7
    assert snap["levelName"] == "自然"
    assert [s["id"] for s in snap["sets"]] == ["default", "duandaoqian", "yingdaoruan"]

    # Boundary check across all 3 sets
    for sid, checks in [
        ("default", [(0, "公事公办"), (3, "公事公办"), (4, "克制"), (6, "克制"), (7, "自然"), (8, "自然"), (9, "活泼"), (10, "活泼")]),
        ("duandaoqian", [(0, "御姐"), (2, "御姐"), (3, "邻家姐姐"), (5, "软萌萝莉"), (7, "狐娘"), (9, "雌小鬼")]),
        ("yingdaoruan", [(0, "清冷"), (3, "持重"), (6, "温和"), (7, "绵软"), (10, "娇糯")]),
    ]:
        for t, expected_name in checks:
            s = store.update_state(enabled=False, set_id=sid, tone=t)
            assert s["levelName"] == expected_name, f"{sid}@{t}: got {s['levelName']}, want {expected_name}"

    # Reset back to default off
    store.update_state(enabled=False, set_id="default", tone=7)

    # 1. Disabled by default -> {}
    r0 = store.build_pre_invocation_result({"conversationId": "c1", "invocationNum": 1})
    assert r0 == {}, f"Expected empty hook when disabled, got {r0}"

    # 2. Enable -> first call injects full message + writes last_applied
    store.update_state(enabled=True, set_id="default", tone=8)
    r1 = store.build_pre_invocation_result({"conversationId": "c1", "invocationNum": 2})
    msg1 = r1["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "【语气档位 8/10·自然】" in msg1
    la1 = store.get_snapshot(include_recent=False)["lastApplied"]
    assert la1["mode"] == "full" and la1["tone"] == 8

    # 3. Same tone within <4 invocations -> {} (no token bloat)
    r2 = store.build_pre_invocation_result({"conversationId": "c1", "invocationNum": 3})
    assert r2 == {}, f"Expected no-op on consecutive same tone, got {r2}"
    r3 = store.build_pre_invocation_result({"conversationId": "c1", "invocationNum": 4})
    assert r3 == {}

    # 4. Change tone -> injects full message with switch announcement ("换档说破") + restraint note for <=6
    store.update_state(enabled=True, set_id="yingdaoruan", tone=2)
    r4 = store.build_pre_invocation_result({"conversationId": "c1", "invocationNum": 5})
    msg4 = r4["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "【语气档位 2/10·清冷】" in msg4
    assert "上一轮还是 默认 8/10·自然" in msg4
    assert "克制表达" in msg4

    # 5. Same tone >=4 invocations later -> keepalive
    r5 = store.build_pre_invocation_result({"conversationId": "c1", "invocationNum": 9})
    msg5 = r5["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "【语气保持 2/10·清冷】" in msg5

    # 6. Disable -> first call injects reset line, second returns {}
    store.update_state(enabled=False)
    r6 = store.build_pre_invocation_result({"conversationId": "c1", "invocationNum": 10})
    assert "【语气档位已停用】" in r6["injectSteps"][0]["systemMessage"]["systemMessage"]
    r7 = store.build_pre_invocation_result({"conversationId": "c1", "invocationNum": 11})
    assert r7 == {}

    # 7. Import from DSH test
    fake_dsh = tmp_dir / "fake_dsh.json"
    fake_dsh.write_text(
        json.dumps({"setId": "duandaoqian", "tone": 9, "slots": [{"setId": "default", "tone": 2}, None]}, ensure_ascii=False),
        encoding="utf-8",
    )
    imported, notice = store.import_from_dsh(fake_dsh)
    assert imported["setId"] == "duandaoqian" and imported["tone"] == 9
    assert imported["slots"][0] == {"setId": "default", "tone": 2}
    assert "已从 DSH 导入" in notice


def test_conversation_scoping(tmp_dir: Path) -> None:
    saved_env = {k: os.environ.get(k) for k in ("ANTIGRAVITY_LS_ADDRESS", "ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_CONVERSATION_ID")}
    try:
        for k in saved_env:
            os.environ.pop(k, None)

        data_dir = tmp_dir / "data"
        brain_dir = tmp_dir / "brain"
        cid_a = "aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa"
        cid_b = "bbbbbbbb-bbbb-4bbb-bbbb-bbbbbbbbbbbb"
        cid_c = "cccccccc-cccc-4ccc-cccc-cccccccccccc"
        cid_old = "dddddddd-dddd-4ddd-dddd-dddddddddddd"
        cid_new = "eeeeeeee-eeee-4eee-eeee-eeeeeeeeeeee"

        _write_transcript(brain_dir, cid_a, "测试中文标题A\n第二行", 1700000100.0)
        _write_transcript(brain_dir, cid_b, "测试中文标题B", 1700000200.0)

        store = ToneStore(data_dir=data_dir, brain_dir=brain_dir)

        # Brain directory scan + order
        recent = store.list_recent_conversations()
        assert len(recent) >= 2
        assert recent[0]["id"] == cid_b and recent[0]["title"] == "测试中文标题B"
        assert recent[1]["id"] == cid_a and recent[1]["title"] == "测试中文标题A"

        # 1. Selected scope isolation: c_target active, c_other zero-injection
        store.update_state(enabled=True, scope="selected", set_id="default", tone=8)
        store.add_target_conversation(cid_a, override=False)
        res_other = store.build_pre_invocation_result({"conversationId": cid_c, "invocationNum": 1})
        assert res_other == {}, f"Expected zero injection for unselected conv, got {res_other}"

        res_a1 = store.build_pre_invocation_result({"conversationId": cid_a, "invocationNum": 1})
        assert "【语气档位 8/10·自然】" in res_a1["injectSteps"][0]["systemMessage"]["systemMessage"]
        res_a_keep = store.build_pre_invocation_result({"conversationId": cid_a, "invocationNum": 5})
        assert "【语气保持 8/10·自然】" in res_a_keep["injectSteps"][0]["systemMessage"]["systemMessage"]

        # 2. Removing target triggers one-time reset then {}
        store.remove_target_conversation(cid_a)
        res_a_reset = store.build_pre_invocation_result({"conversationId": cid_a, "invocationNum": 6})
        assert "【语气档位已停用】" in res_a_reset["injectSteps"][0]["systemMessage"]["systemMessage"]
        res_a_after = store.build_pre_invocation_result({"conversationId": cid_a, "invocationNum": 7})
        assert res_a_after == {}

        # Switching all -> selected also resets previously injected non-target conversation
        store.update_state(enabled=True, scope="all", set_id="yingdaoruan", tone=2)
        res_c1 = store.build_pre_invocation_result({"conversationId": cid_c, "invocationNum": 2})
        assert "【语气档位 2/10·清冷】" in res_c1["injectSteps"][0]["systemMessage"]["systemMessage"]
        store.update_state(scope="selected")
        res_c_reset = store.build_pre_invocation_result({"conversationId": cid_c, "invocationNum": 3})
        assert "【语气档位已停用】" in res_c_reset["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert store.build_pre_invocation_result({"conversationId": cid_c, "invocationNum": 4}) == {}

        # 3. Follow global vs locked override
        store.add_target_conversation(cid_a, override=False)
        store.add_target_conversation(cid_b, set_id="duandaoqian", tone=9, override=True)
        store.update_state(enabled=True, scope="selected", set_id="yingdaoruan", tone=2)

        out_a = store.build_pre_invocation_result({"conversationId": cid_a, "invocationNum": 8})
        assert "【语气档位 2/10·清冷】" in out_a["injectSteps"][0]["systemMessage"]["systemMessage"]
        out_b = store.build_pre_invocation_result({"conversationId": cid_b, "invocationNum": 1})
        assert "【语气档位 9/10·雌小鬼】" in out_b["injectSteps"][0]["systemMessage"]["systemMessage"]

        # Even in scope="all", cid_b keeps its locked override while cid_c uses global
        store.update_state(scope="all", set_id="default", tone=1)
        out_b2 = store.build_pre_invocation_result({"conversationId": cid_b, "invocationNum": 2})
        assert out_b2 == {}  # unchanged override signature within <4 invocations
        out_c2 = store.build_pre_invocation_result({"conversationId": cid_c, "invocationNum": 5})
        assert "【语气档位 1/10·公事公办】" in out_c2["injectSteps"][0]["systemMessage"]["systemMessage"]

        # 4. Pending next new conversation: does not bind old seen conv, binds unseen new conv at inv<=2
        store.update_state(enabled=True, scope="selected", set_id="yingdaoruan", tone=6)
        store.build_pre_invocation_result({"conversationId": cid_old, "invocationNum": 1, "lastUserInput": "旧对话"})
        store.set_pending_next_new(True, switch_to_selected=True, auto_enable=True)
        assert store.build_pre_invocation_result({"conversationId": cid_old, "invocationNum": 2}) == {}
        assert cid_old not in store.load_state()["targetConversations"]

        res_new = store.build_pre_invocation_result({"conversationId": cid_new, "invocationNum": 1, "lastUserInput": "全新对话首句"})
        assert "【语气档位 6/10·温和】" in res_new["injectSteps"][0]["systemMessage"]["systemMessage"]
        st_after = store.load_state()
        assert st_after["pendingNextNew"] is False
        assert cid_new in st_after["targetConversations"]
        assert st_after["targetConversations"][cid_new]["title"] == "全新对话首句"
    finally:
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_hook_subprocess(tmp_dir: Path) -> None:
    store = ToneStore(data_dir=tmp_dir, brain_dir=tmp_dir / "brain")
    store.update_state(enabled=True, set_id="default", tone=10)
    env = os.environ.copy()
    env["AGY_TONE_DATA_DIR"] = str(tmp_dir)
    env["AGY_BRAIN_DIR"] = str(tmp_dir / "brain")
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-u", str(SCRIPTS_DIR / "pre_invocation_hook.py")],
        input=json.dumps({"conversationId": "subproc-1", "invocationNum": 1}, ensure_ascii=False),
        text=True,
        encoding="utf-8",
        capture_output=True,
        env=env,
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip())
    assert "【语气档位 10/10·活泼】" in out["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_mcp_server_subprocess(tmp_dir: Path) -> None:
    data_dir = tmp_dir / "data"
    brain_dir = tmp_dir / "brain"
    cur_cid = "11111111-1111-4111-8111-111111111111"
    other_cid = "22222222-2222-4222-8222-222222222222"
    _write_transcript(brain_dir, cur_cid, "当前测试会话", 1700000300.0)
    _write_transcript(brain_dir, other_cid, "历史测试会话", 1700000200.0)

    env = os.environ.copy()
    env["AGY_TONE_DATA_DIR"] = str(data_dir)
    env["AGY_BRAIN_DIR"] = str(brain_dir)
    env["ANTIGRAVITY_CONVERSATION_ID"] = cur_cid
    env.pop("ANTIGRAVITY_LS_ADDRESS", None)
    env.pop("ANTIGRAVITY_CSRF_TOKEN", None)
    env["PYTHONIOENCODING"] = "utf-8"

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
        {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "ui://agy-tone/app.html"}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "tone_set", "arguments": {"enabled": True, "set_id": "yingdaoruan", "tone": 6}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "app_save_slot", "arguments": {"slot_index": 0}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "tone_set", "arguments": {"set_id": "default", "tone": 1}}},
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "app_apply_slot", "arguments": {"slot_index": 0}}},
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "tone_edit_level", "arguments": {"set_id": "yingdaoruan", "level_index": 2, "name": "温和自定义", "text": "自定义温和文案"}}},
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "tone_get", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "tone_bind_conversation", "arguments": {"action": "list_recent"}}},
        {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "tone_bind_conversation", "arguments": {"action": "add", "conversation_id": other_cid, "set_id": "duandaoqian", "tone": 9}}},
        {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "app_add_target", "arguments": {"conversation_id": cur_cid}}},
        {"jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": {"name": "app_update_target", "arguments": {"conversation_id": cur_cid, "override": True, "set_id": "default", "tone": 3}}},
        {"jsonrpc": "2.0", "id": 15, "method": "tools/call", "params": {"name": "tone_bind_conversation", "arguments": {"action": "remove", "conversation_id": other_cid}}},
        {"jsonrpc": "2.0", "id": 16, "method": "tools/call", "params": {"name": "app_set_pending_next", "arguments": {"enabled": True}}},
        {"jsonrpc": "2.0", "id": 17, "method": "tools/call", "params": {"name": "tone_set", "arguments": {"scope": "selected"}}},
    ]
    stdin_data = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"

    proc = subprocess.run(
        [sys.executable, "-u", str(SCRIPTS_DIR / "mcp_server.py"), "--data-dir", str(data_dir), "--brain-dir", str(brain_dir)],
        input=stdin_data,
        text=True,
        encoding="utf-8",
        capture_output=True,
        env=env,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    by_id = {m["id"]: m for m in lines if "id" in m}

    assert by_id[1]["result"]["serverInfo"]["name"] == "agy-tone"
    assert by_id[1]["result"]["serverInfo"]["version"] == "1.1.0"
    tools = {t["name"]: t for t in by_id[2]["result"]["tools"]}
    assert "tone_open_panel" in tools
    assert "tone_bind_conversation" in tools
    entrypoints = tools["tone_open_panel"]["_meta"]["com.google.antigravity/ui"]["entrypoints"]
    assert {e["type"] for e in entrypoints} == {"aux_pane", "global"}

    resources = by_id[3]["result"]["resources"]
    assert resources[0]["uri"] == "ui://agy-tone/app.html"
    assert resources[0]["mimeType"] == "text/html;profile=mcp-app"

    html_content = by_id[4]["result"]["contents"][0]["text"]
    assert "<!DOCTYPE html>" in html_content and "语气旋钮" in html_content
    assert "仅指定对话" in html_content and "绑定当前对话" in html_content

    assert by_id[8]["result"]["structuredContent"]["setId"] == "yingdaoruan"
    assert by_id[8]["result"]["structuredContent"]["tone"] == 6
    assert by_id[10]["result"]["structuredContent"]["levelName"] == "温和自定义"

    list_txt = by_id[11]["result"]["content"][0]["text"]
    assert "当前测试会话" in list_txt and "历史测试会话" in list_txt

    sc12 = by_id[12]["result"]["structuredContent"]
    assert sc12["scope"] == "selected"
    assert sc12["targetCount"] == 1
    assert sc12["targetConversations"][0]["override"] is True
    assert sc12["targetConversations"][0]["effectiveTone"] == 9

    sc14 = by_id[14]["result"]["structuredContent"]
    assert sc14["targetCount"] == 2
    cur_item = next(t for t in sc14["targetConversations"] if t["id"] == cur_cid)
    assert cur_item["override"] is True and cur_item["effectiveSetId"] == "default" and cur_item["effectiveTone"] == 3

    sc15 = by_id[15]["result"]["structuredContent"]
    assert sc15["targetCount"] == 1

    sc16 = by_id[16]["result"]["structuredContent"]
    assert sc16["pendingNextNew"] is True

    sc17 = by_id[17]["result"]["structuredContent"]
    assert sc17["scope"] == "selected"


def main() -> int:
    tmp_root = Path(tempfile.mkdtemp(prefix="agy_tone_test_"))
    try:
        test_store_and_hook_logic(tmp_root / "unit")
        print("[PASS] test_store_and_hook_logic")
        test_conversation_scoping(tmp_root / "scope")
        print("[PASS] test_conversation_scoping")
        test_hook_subprocess(tmp_root / "hook")
        print("[PASS] test_hook_subprocess")
        test_mcp_server_subprocess(tmp_root / "mcp")
        print("[PASS] test_mcp_server_subprocess")
        print("ALL TESTS PASSED!")
        return 0
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
