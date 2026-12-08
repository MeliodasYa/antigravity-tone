# 语气旋钮（agy-tone）插件规则

1. **优先使用 `agy-tone` MCP 工具管理语气与打开面板**：当用户要求打开语气旋钮面板、开启或停用语气控制、调整语气档位（0–10）、切换口吻套（`default` / `duandaoqian` / `yingdaoruan`）、切换生效范围或恢复默认文案时，优先调用 `tone_open_panel`、`tone_get`、`tone_set`、`tone_bind_conversation` 或 `tone_edit_level` 工具。
2. **按对话指定语气**：当用户说“只在这个对话开语气 / 给某个对话调语气 / 取消某个对话的语气 / 预约下个新对话”时，优先调用 `tone_bind_conversation`（需要按标题定位历史对话时可先传 `action="list_recent"` 查询对话 ID）。
3. **默认不干预**：语气档位由 `PreInvocation` Hook 在每轮自动注入。未启用或不在指定作用域内的对话保持 Antigravity 正常默认沟通风格；启用后请严格遵循注入的档位与硬指标要求，但不得编造事实或跳过必要的安全与核验步骤。
4. **简洁反馈**：修改档位、切换口吻、调整指定对话或停用后，用简短中文反馈当前开关状态、生效范围、口吻套与档位名称即可。
