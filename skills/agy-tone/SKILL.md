---
name: agy-tone
description: >-
  在 Antigravity 中打开语气旋钮交互面板、开启或停用动态语气注入、指定单个或多个对话生效（或预约下一新对话）、切换三套口吻（默认 / 由端到欠 / 由硬到软）、调整 0–10 语气档位或修改各档位自定义文案。当用户说“打开语气旋钮 / 语气调到 X 档 / 只在这个对话开语气 / 给某个对话调语气 / 换个口吻 / 停用语气插件”时使用。
---

# 语气旋钮（agy-tone）

## 工具清单

- `tone_open_panel`：打开「语气旋钮」侧边栏或全屏交互面板（支持 `aux_pane` 与 `global` 入口）。
- `tone_get`：查看当前启用状态、生效范围（全部对话 / 仅指定对话）、指定对话列表、口吻套（`default` / `duandaoqian` / `yingdaoruan`）、档位（0–10）、5 个收藏位与最近一次 Hook 注入状态。
- `tone_set`：修改 `enabled`、`scope`（`all` / `selected`）、`set_id`、`tone`（0–10）或直接应用收藏位 `slot_index`（0–4）。
- `tone_bind_conversation`：管理指定对话作用域。支持 `action`：
  - `bind_current` / `add`：指定当前或某对话生效（`conversation_id` 可传 `"current"` 或具体 ID；传入 `set_id` / `tone` 或 `override=true` 时可为该对话锁定专属口吻档位，否则跟随主旋钮）。
  - `remove` / `clear`：移出单个指定对话或清空全部指定对话。
  - `bind_next_new` / `cancel_next_new`：预约或取消下一个新建对话在首轮自动加入指定列表并生效。
  - `list_recent`：列出最近对话的标题、ID 与绑定状态，方便按标题查找目标对话。
- `tone_edit_level`：编辑指定口吻套某一段的 `name` 和 `text`，或传 `reset: true` 恢复默认文案。

## 使用说明

- 插件默认处于停用状态（`enabled: false`），避免干扰日常代码/工程工作。
- 将 `scope` 设为 `selected`（仅指定对话）后，仅在指定列表中的对话会注入语气指令；其余对话完全零注入，且刚移出的对话会在下一轮收到一次自动归零提醒。
- 开启后，通过 `PreInvocation` Hook 在下一轮模型调用前自动注入对应档位的 `systemMessage`。
- 在面板中还支持「从 DSH 导入」把 `~/.dsh/dsh-tone.json` 的档位与收藏位导入到 AGY。
