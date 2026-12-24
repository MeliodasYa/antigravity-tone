# Tone Knob · 语气旋钮 (`agy-tone`)

<p align="center">
  <a href="https://github.com/MeliodasYa/antigravity-tone/releases/latest">
    <img src="https://img.shields.io/github/v/release/MeliodasYa/antigravity-tone?label=Release&color=0071e3" alt="Latest Release" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/github/license/MeliodasYa/antigravity-tone?label=License" alt="License" />
  </a>
  <img src="https://img.shields.io/badge/Design-Apple%20HIG-1d1d1f" alt="Apple HIG" />
  <img src="https://img.shields.io/badge/MCP%20App-0%E2%80%9310%20Dial-34c759" alt="MCP App" />
</p>

专为 Google Antigravity 打造的实时语气档位旋钮插件（插件栏显示名：**Tone Knob**）。通过 Apple HIG 风格的 MCP App 侧边栏/全屏交互面板与 `PreInvocation` Hook，在 `0–10` 档位与三套预设口吻间实时切换，支持全部对话或仅指定单个/多个对话生效，默认处于停用状态以保持日常工程对话零打扰。

## 核心功能

1. **0–10 实时滑块与三套内置口吻**
   - **`default`（默认）**：公事公办 (`0–3`) / 克制 (`4–6`) / 自然 (`7–8`) / 活泼 (`9–10`)
   - **`duandaoqian`（由端到欠）**：御姐 (`0–2`) / 邻家姐姐 (`3–4`) / 软萌萝莉 (`5–6`) / 狐娘 (`7–8`) / 雌小鬼 (`9–10`)
   - **`yingdaoruan`（由硬到软）**：清冷 (`0–2`) / 持重 (`3–4`) / 温和 (`5–6`) / 绵软 (`7–8`) / 娇糯 (`9–10`)
2. **全部对话 / 仅指定对话作用域隔离**
   - 支持 **全部对话 (`all`)** 与 **仅指定对话 (`selected`)** 两种模式。
   - 在 `selected` 模式下，仅指定列表中的对话会注入语气指令，其余对话保持零注入；单对话支持 **锁定专属口吻与档位 (`override`)** 或跟随主旋钮联动。
   - 支持 **预约下一新对话**：下一个新建对话在首轮自动加入指定列表并生效。
3. **5 个收藏位与自定义档位文案**
   - 支持保存、一键应用与清空 5 个常用「口吻套 + 档位」组合。
   - 支持在面板或工具中直接编辑任意段位的名称与注入文案，并可随时一键恢复默认。
4. **从 DSH 一键导入**
   - 支持直接从 `~/.dsh/dsh-tone.json` 导入已有口吻档位、收藏位与自定义文案。
5. **低开销智能注入与停用归零**
   - 同档位连续对话不重复注入完整提示词；换档自动注入过渡说明；每隔 4 轮触发一次轻量保活提醒；0–6 档自动附带克制表达约束。
   - 停用或移出指定列表后，下一轮自动注入一次归零提醒，恢复 Antigravity 默认沟通风格。

## 目录结构

```text
agy-tone/
├── assets/                   # 插件图标 (logo.svg)
├── data/
│   └── sets.default.json     # 三套内置口吻与分段硬指标预设
├── rules/
│   └── AGENTS.md             # 全局插件使用规范
├── scripts/
│   ├── mcp_server.py         # 纯 Python stdio MCP Server & MCP App 宿主
│   ├── pre_invocation_hook.py# PreInvocation Hook 入口
│   ├── tone_store.py         # 状态存储、作用域解析、收藏位与 Hook 核心逻辑
│   └── test_plugin.py        # 端到端单元测试
├── skills/
│   └── agy-tone/SKILL.md     # 插件使用技能说明
├── ui/                       # MCP App 前端源码 (TypeScript + CSS) 与构建产物 (dist/app.html)
├── hooks.json                # PreInvocation Hook 配置
├── mcp_config.json           # MCP Server 启动配置
├── install.ps1               # Windows 自动适配安装脚本
├── 一键安装.bat              # Windows 双击一键安装入口
├── install.sh                # macOS / Linux 自动适配安装脚本
├── plugin.json               # Antigravity 插件清单
└── LICENSE                   # MIT License
```

## 安装与快速上手

### 方式一：下载 Release 一键安装（推荐，自动适配本机路径）

1. 前往 [**Releases 页面**](https://github.com/MeliodasYa/antigravity-tone/releases/latest) 下载 `antigravity-tone-v*.zip` 并解压到任意临时文件夹。
2. **Windows**：双击运行 **`一键安装.bat`**（或在 PowerShell 执行 `./install.ps1`）。
   - 安装脚本会自动将插件安装到当前用户的 `~/.gemini/config/plugins/agy-tone`（升级时保留已有 `data/` 状态与自定义文案），自动探测本机 Python 3 可执行路径，并动态写入适配本机路径的 `mcp_config.json` 与 `hooks.json`。
3. **macOS / Linux**：在解压目录执行 `bash install.sh`。
4. 压缩包已内置预构建好的 `ui/dist/app.html`，无需安装 Node.js 即可直接使用。

### 方式二：通过源码克隆安装

1. 将本仓库克隆到 Antigravity 全局插件目录：
   - Windows (PowerShell)：`git clone https://github.com/MeliodasYa/antigravity-tone.git "$env:USERPROFILE\.gemini\config\plugins\agy-tone"`
   - macOS / Linux：`git clone https://github.com/MeliodasYa/antigravity-tone.git ~/.gemini/config/plugins/agy-tone`
2. 进入插件目录运行一次安装脚本（Windows 执行 `.\install.ps1`，macOS/Linux 执行 `bash install.sh`），自动生成适配你本机 Python 路径的配置；若确认 `python` 已在系统 `PATH` 且支持 `${PLUGIN_ROOT}`，也可直接使用仓库默认配置。
3. 若需自行修改前端样式或脚本并重新构建单文件 MCP App：
   ```bash
   cd ui
   npm install
   npm run build
   ```

## MCP 工具清单与常用指令

| 工具 | 说明 |
| :--- | :--- |
| `tone_open_panel` | 打开「语气旋钮」侧边辅助面板或全屏视图 |
| `tone_get` | 查询当前开关状态、生效范围、指定对话列表、口吻套、档位与最近注入记录 |
| `tone_set` | 切换 `enabled`、`scope`（`all` / `selected`）、`set_id`、`tone`（0–10）或应用收藏位 `slot_index` |
| `tone_bind_conversation` | 绑定/移出/清空指定对话（支持锁定专属口吻档位）、预约下一新对话或列出最近对话 |
| `tone_edit_level` | 修改指定口吻套某一段位的名称与注入文案，或传 `reset=true` 恢复默认 |

常用自然语言指令示例：
- “打开语气旋钮面板”
- “只在当前对话开启由硬到软第 6 档语气”
- “预约下一个新对话自动开启语气旋钮”
- “停用语气旋钮，恢复默认风格”

## 测试

```bash
python scripts/test_plugin.py
```
