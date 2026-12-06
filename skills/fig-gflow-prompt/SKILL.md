---
name: fig-gflow-prompt
description: >-
  Universal desktop-Chrome Google Flow prompt dispatcher supporting both registry-backed
  projects (prompt_registry.json dual-route edit/collection) and registry-free direct mode
  (inline prompt text or any .md/.txt file + Google Flow URL), using the 1 + 2 + 3 tiered
  architecture (zero-screenshot Flash MCP, 0-Token CDP batch with 0-retry 4-green-light
  circuit breaker and --resume, and 0-Token clipboard fallback). Also handles collection
  creation and in-collection image edit-URL lookup. Default downstream dispatcher called by
  fig-design-workflow after QA and vault sync. Triggers: "发到 Google Flow", "投喂 Google Flow",
  "Google Flow 生图", "Google Flow 改图", "Google Flow 批量生成", "Google Flow 新建合集",
  "fig-gflow-prompt", "dispatch to google flow", "gflow batch".
  Not for read-only Favorites harvesting or Obsidian vault sync (use fig-obsidian-sync).
---

# fig-gflow-prompt — Google Flow 桌面 Chrome 全通用「1 + 2 + 3」投喂技能

> **全通用双输入支持**：既服务带 `scripts/prompt_registry.json` 的科研配图项目（并被 `fig-design-workflow` 在出词自检与入库后默认调用），也支持**无台账随手直发**（任意项目、任意主题，只需贴一段文字或指定 `.md` / `.txt` + 目标 Google Flow 链接）。详细操作命令见 [references/dispatch-sop.md](./references/dispatch-sop.md)。

---

## 一、 两种输入模式

| 模式 | 适用场景 | 路由方式 | 核心命令标识 |
| :--- | :--- | :--- | :--- |
| **1. 台账自动路由模式（Registry Mode）** | 当前工作区有 `scripts/prompt_registry.json`（如科研机制图项目、`fig-design-workflow` 收口） | 自动按图版号与提示词块特征分流：**修改版 / 图生图**直达 `/edit/<media_id>`，**独立文生图**直达 `/collection/<cid>` | `--registry ... --figure <id>`（或清单 `jobs[].figure`） |
| **2. 无台账随手直发模式（Direct Mode）** | 没有 `prompt_registry.json` 的新项目、临时贴一段英文提示词、或任意 `.md`/`.txt` 发图 | 直接指定目标 Google Flow 网址（`/collection/<cid>` 或 `/edit/<media_id>`），支持传一段话或任意文件路径 | `--url "https://flow.google.com/..."` + `--prompt-text` / `--prompt-file` |

---

## 二、 「1 + 2 + 3」分级投喂规则（严禁降级内置浏览器，全程零截图）

操控已登录桌面 Chrome 时按当轮发数自动分流；**若 `chrome-devtools-local` 未重载、调试端口不可用或遇风控暂停，严禁降级调用内置 `browser` 子代理操作 Google Flow**，一律直接切方案 3 剪贴板兜底：

1. **方案 1（`1–3` 发 / 探路 / 新建合集 / 上传本地底图 / 异常补救）：`chrome-devtools-local` MCP**
   - `3` 发强制派出空白上下文 `define_subagent(EnableMCPTools=True, Model="flash")` 执行，主窗口只交付文件路径/正文指针与网址路由，绝不在长对话里反复抄写万字长词。
   - **四步防假点击省额闭环**：**① 导航空框先 `take_snapshot(verbose=false)` 取 `开始生成` `uid`**（同集合复用，严禁填词后再拍快照）→ **② `scripts/build_gflow_js.py --mode fill --expected-url`**（默认关 `Flow 智能体` `spark_off`、防跳页并等输入框挂载）→ **③ 真实 MCP `click(uid, includeSnapshot=false)`**（严禁凭 JS `btnEl.click()` 宣告提交）→ **④ `--mode verify` 核验输入框清空与 `%` 进度/出图**。
2. **方案 2（`>= 4` 发纯路由批量生图/修图）：纯本地 Python 直连 CDP（0 Token + 0 截屏）**
   - 调用 `scripts/gflow_batch_dispatch.py --manifest <manifest.json>`（先跑 `--dry-run` 核验路由与字数，首次新会话可先跑 `--probe-only` 验通「允许远程调试」一次）。
   - 直接读取 `%LOCALAPPDATA%\Google\Chrome\User Data\DevToolsActivePort` 复用你日常登录的桌面 Chrome，内置 **6–12 秒拟人停顿**、**0 次点击重试 + 四重绿灯硬熔断**（目标网址匹配、无登录墙/reCAPTCHA/提示条、输入框清空、出现 `%` 进度或新图）及 `<manifest>.state.json` 断点续传：
     - 返回 `STOP_FOR_USER`（登录墙 / 验证码 / 页面警告 / 握手超时）→ **立即停手**，请用户在桌面 Chrome 处理后再加 `--resume`；
     - 返回 `FALLBACK_TO_SCHEME1_MCP`（按钮失配 / 跳错页 / 按钮禁用 / 需传本地底图 / 超时）→ 派方案 1 `Flash` MCP 用文字清单修通卡住的那 `1` 发，完成后跑 `--resume` 续完剩余队列（已完成条目绝不重发）。
3. **方案 3（`>= 15` 发或追求 100% 纯手工操作兜底）：0 Token 剪贴板接力**
   - `>= 15` 发前主动询问用户是否切方案 3：运行 `scripts/open_google_flow.py`，1 秒把正文写入系统 UTF-8 剪贴板并唤起桌面 Chrome 目标页，用户手动 `Ctrl+V` 回车。

---

## 三、 读写隔离与防套娃红线

- **读写严格分离**：本技能专管**投喂生图、建集合、查图片 `/edit/<media_id>` 链接**；从 Google Flow 只读拉回收藏成品与同步 Obsidian 看片台一律留在 **`fig-obsidian-sync`**，绝不在收藏拉取流程里触发生成，也绝不在页面上点击删除、重命名或取消收藏。
- **新建顶层合集防套娃**：新建顶层合集前，务必先退回 `/project/<pid>` 并点击 `所有媒体`，再执行 `--mode create_collection`。
- **与 `fig-design-workflow` 衔接**：当上游由 `fig-design-workflow` 触发时，须确认提示词已通过零数字/拼写自检与 `fig-obsidian-sync` 台账同步后才开始投喂；用户单独调用本技能发通用提示词时，可直接跳过科研专属自检。
