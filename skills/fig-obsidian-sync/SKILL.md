---
name: fig-obsidian-sync
description: >-
  Archive, link, and incrementally synchronize biomedical mechanism figure prompts with their
  reference/generated images into the dedicated Obsidian Figures-Manuscript vault and an offline
  side-by-side HTML viewer, including read-only Google Flow Favorites harvesting via prompt-fingerprint
  matching. Modes 1/2 run the 0-token local Python script directly in the current window without spawning a swarm worker; Mode 3 (Google Flow Favorites web harvesting) uses a lightweight Flash MCP/browser subagent. Triggers: "同步配图库", "同步 Google Flow 收藏", "整理生图提示词和图片",
  "建立提示词看片台", "同步 inbox", "fig-obsidian-sync", "sync figure prompt hub".
---

# fig-obsidian-sync — 科研配图「提示词 ↔ 图片」归档与 Google Flow 收藏同步

> 采用**「轻量路由 `SKILL.md` + 两个按需子手册 + 零依赖标准库脚本」**结构。先判断任务属于哪种模式，按需读取对应子手册。

---

## 一、 模式路由

| 用户需求场景 | 执行模式 | 必读参考 / 脚本 |
|---|---|---|
| 新项目冷启动：扫描历史对话、工作区 `output/` 提示词文档，初始化图版映射台账、Obsidian 卡片与看片台 | **模式 1：初始化 / 重建配图库** | [references/obsidian-hub-spec.md](./references/obsidian-hub-spec.md) + [scripts/sync_prompt_obsidian.py](./scripts/sync_prompt_obsidian.py) |
| 日常增量同步：每次 `fig-design-workflow` 出新词 / 收到新图，或用户往 `_assets/inbox/` 丢了新图 | **模式 2：零覆盖增量同步（`--scan`）** | [references/obsidian-hub-spec.md](./references/obsidian-hub-spec.md) + `python scripts/sync_prompt_obsidian.py --registry <path> --scan` |
| 从 Google Flow 网页把用户点过「收藏」的胜出成品图按提示词指纹精准拉回本地并入库 | **模式 3：Google Flow 收藏精准补捞** | [references/google-flow-favorites.md](./references/google-flow-favorites.md) |

---

## 二、 默认执行架构与省额规则（0-Token 本地脚本直跑 + 网页补捞轻量 MCP 子代理）

1. **模式 1 / 模式 2（纯本地台账与 `--scan` 同步）—— 禁止为跑 1 条脚本开 Swarm**：
   - 更新 `scripts/prompt_registry.json` 与运行 `python scripts/sync_prompt_obsidian.py --scan` 属于 0-Token 确定性本地脚本操作，**由当前对话窗口直接执行 1 条命令完成**，严禁为此派出 `swarm` 工人（避免 ~3 万 token 工人冷启动底噪 + 主窗多轮调度往返）。
2. **模式 3（Google Flow 网页收藏补捞）—— 用轻量 MCP 子代理替代 Swarm**：
   - 因 Antigravity `swarm` 工人沙箱不开放 `call_mcp_tool`，模式 3 **不走 `swarm`**，改为派出空白上下文 **`define_subagent(EnableMCPTools=True, Model="flash")`**，优先通过已连接的 **`chrome-devtools-local`** MCP（`--autoConnect` 接管已登录桌面 Chrome，配合 `includeSnapshot: false` 与精简 `evaluate_script` 省额提取）执行只读采集；仅当 `chrome-devtools-local` 不可用时再降级为内置 `browser` 子代理（固定 `Model="flash"`）。
3. **无子代理客户端兼容**：
   - 在 IDE Agent / Hermes 等客户端中，模式 1/2 同样直接跑本地脚本，模式 3 按客户端可用浏览器通道顺序执行。

---

## 三、 跨模式共享红线

1. **Obsidian 双仓严格隔离**：
   - 配图提示词卡片、`_assets` 图片与稿件工作台**只允许写入**独立配图仓库 `<figures_obsidian_vault>`（注意其真实 `.obsidian` 根目录为双层嵌套目录）。
   - **严禁写入**个人档案库 `<personal_obsidian_vault>`。
2. **源资产只读，图片统一安全拷贝**：
   - 原提示词 `.md`、Antigravity `.user_uploaded/` 缓存、桌面原稿一律只读不动；图片以 MD5 去重拷贝至 `<项目>\_assets\`。
3. **手写修改区防覆盖幂等**：
   - 任何同步刷新必须完整保留卡片顶部的 `<!-- USER_NOTES_START -->...<!-- USER_NOTES_END -->` 人工修改意见、非空 `google_flow_url` 与人工调整后的 `status`。
4. **Google Flow 防污染与安全边界**：
   - **只采收藏**：只筛选 `收藏`（Favorites），严禁把重复废片全部灌入仓库。
   - **严格只读操作**：在 Google Flow 网页中禁止点删除、取消收藏、重命名或触发生成。
   - **不绕过登录与验证码**：遇 `accounts.google.com` 暂停由用户在可见浏览器窗口手动登录；若 `2K 已高清重塑` 触发 `recaptcha/enterprise` 风控，立即退回无水印 `1K 原始尺寸` 下载。
   - **脱离临时沙箱**：下载后的图片必须立刻拷贝进工作区永久目录（如 `output/google_flow_favorites/`），再写入 `prompt_registry.json`，禁止让正式台账长期依赖临时 `browser_sandbox\downloads\`。

---

## 四、 交付验收清单

1. **零破图**：目标 Obsidian 项目下总控台与全部图版卡片内嵌 `![[...]]` 100% 指向 `_assets\` 内非空文件；
2. **提示词零截断**：卡片折叠块内英文提示词与源 `.md` 逐字一致；
3. **看片台可用**：`prompt_gallery.html` 内所有相对 URL 均正确编码且可解析；
4. **防覆盖幂等**：二次运行 `--scan` 后，`USER_NOTES` 与 `google_flow_url` 100% 原样保留。
