# Google Flow 桌面 Chrome 全通用「1 + 2 + 3」投喂规程（`fig-gflow-prompt` SOP）

> 适用场景：支持**双输入模式**——① **台账项目模式**（读取工作区 `scripts/prompt_registry.json`，由 `fig-design-workflow` 在质检与入库后默认调用）；② **无台账直发模式**（任何项目/主题下直接给 `--url` + `--prompt-text` 或任意 `.md` / `.txt` 文件）。全程支持「修改版进 `/edit/<media_id>`，独立文生图进 `/collection/<cid>`」，零截图、零重试硬熔断或 0 Token 剪贴板兜底。

---

## 一、 触发前提与职责边界

1. **上游自检与台账门禁**：
   - 若上游来自 **`fig-design-workflow`**（科研机制图），须先完成零数字/拼写/科学忠实度自检并跑通 `fig-obsidian-sync`（更新 `prompt_registry.json` 与 `--scan`），随后再由本技能投喂 Google Flow；
   - 若用户直接单独调用本技能发送通用提示词（无 `prompt_registry.json`），可直接走**无台账直发模式**，跳过科研专属自检。
2. **读写严格分工**：
   - **`fig-gflow-prompt`（本技能）**：负责**上游投喂 Google Flow 启动生图、新建合集、反查图片 `/edit/<media_id>` 链接**；
   - **`fig-obsidian-sync`**（[google-flow-favorites.md](../../fig-obsidian-sync/references/google-flow-favorites.md)）：保持 **100% 只读补捞收藏成品与同步 Obsidian 看片台**，绝不在收藏补捞流程中触发生成或修改项目内容。

---

## 二、 两种输入模式与双路自动路由（严禁在通用技能内硬编码项目网址）

- **无台账直发模式（Direct Mode）**：无 `prompt_registry.json` 时，省略 `--figure`，直接传目标 `--url "https://flow.google.com/project/<pid>/collection/<cid>"`（或 `/edit/<media_id>`）+ `--prompt-text "<正文>"` / `--prompt-file "<任意.md或.txt>"`（支持纯文本或围栏代码块）。
- **台账项目模式（Registry Mode）**：先用 `--mode route` 从当前工作区 `scripts/prompt_registry.json` 与提示词 `.md` 动态解析目标地址，**修改版自动进图片编辑页，纯文生图版自动进指定子合集**：

| 提示词块类别（自动识别或 `--variant` 指定） | 自动路由决策顺序 | `route_kind` | 实际投喂行为 |
| :--- | :--- | :--- | :--- |
| **修改版 / 图生图定点修补**（标题含 `Image-to-Image`、`Surgical Patch`、`修补`、`修改版`、`附带原图`、`锚点`，或正文首段含 `the reference image`） | 1. 显式 `--url` / `--edit-id` / `--image` 指定图<br>2. 提示词 `.md` 头部点名的 `/edit/<media_id>` 或文件名（如已在 Google Flow 有记录则直达其 `/edit/<id>`；仅本地有图则需上传）<br>3. 该轮迭代 `input_images` 上的 `/edit/<id>`<br>4. 该图版 `primary_image` 或最近成品的 `/edit/<id>`<br>5. 最近本地 `input_images` 文件 | `edit_page` 或 `upload_in_collection` | **`edit_page`**：直接导航至 `https://flow.google.com/project/<pid>/edit/<media_id>`，底图已自动加载在画布中，向实测输入框 `div.ProseMirror[role='textbox'][aria-label='您想要更改什么？']` 填词并点 `button[type='submit'][aria-label='开始生成']`。<br>**`upload_in_collection`**：打开子合集 `/collection/<cid>`，通过 `upload_file` 上传 `local_base_image` 作为参考底图后再填词生成。 |
| **独立文生图版本**（标题含 `Standalone`、`Text-to-Image`、`独立文生图`、`全新带字重绘` 或无图生图特征） | `fig.google_flow_url`（`/collection/<cid>`） → `registry.default_google_flow_url` | `collection` | 导航至该图版 `/collection/<cid>` 子合集页面，关闭 `Flow 智能体`（`spark_off`），向 `div.ProseMirror[role='textbox'][aria-label*='创作']` 填词，再用真实 MCP `click(uid)` 点击 `开始生成`。 |

> **在集合页现场反查某张图的编辑页（`--mode find_image`）**：若待改图片已在 Google Flow 子合集里、但 `prompt_registry.json` 尚未记录其 `edit_url`，可在当前集合页执行 `build_gflow_js.py --mode find_image --query <关键词或8位ID前缀>`，从 `img[data-media-id]` 秒级提取 `edit_url` 后再直达 `/edit/<media_id>`。

---

## 三、 主路径：轻量通道 + 桌面 Chrome `chrome-devtools-local`（省 90%+ 额度固化协议）

### 1. 桌面 Chrome 一次性接入与 `/edit/<media_id>` 实测界面
- 用户在平时已登录 Google 账号的桌面 Chrome（`v144+`）地址栏打开 `chrome://inspect/#remote-debugging` 并开启远程调试。
- **`mcp_config.json` 稳定 `node.exe` 铁律**：`mcp_config.json` 中 `chrome-devtools-local` 的 `command` 必须固定指向永不随软件更新消失的 `<user_home>\.local\bin\node.exe`，严禁写死 `<agent_config>\binaries\node\versions\<ver>\` 路径（防止升级删旧目录导致 MCP 加载失败）。
- **严禁降级至内置 `browser` 子代理**：若 `chrome-devtools-local` 不可用、未重载或连接失败，**严禁改调内置 `browser` 子代理操作 Google Flow**（会弹出未登录页）；必须直接切换第四节 `open_google_flow.py` 唤起本地桌面 Chrome（`Profile 1`）+ 剪贴板 0 Token 兜底。
- **单图编辑页（`/edit/<media_id>`）实测已确认（2026-11-27）**：进入页面后原图即默认载入，底部唯一可见输入框即 `div.ProseMirror[role='textbox'][aria-label='您想要更改什么？']`，提交按钮与集合页共用 `button[type='submit'][aria-label='开始生成']`，添加参考素材按钮为 `button[type='button'][aria-label='在提示框中添加素材']`，无需任何额外点击切换。

### 2. 1 + 2 混合分级调度、四重绿灯熔断连发与 MCP 四步闭环（省 95%+ 额度）

- **1 + 2 混合模式三档强制分流**：
  - **`1–3` 发 / 探路 / 新建合集 / 上传本地底图 / 异常补救 → 方案 1（`chrome-devtools-local` MCP）**：`3` 发须派出空白上下文 **`define_subagent(EnableMCPTools=True, Model="flash")`** 执行；主窗口仅传 `.md` 路径与 URL 路由表（**严禁**在长历史主窗口逐发手抄万字正文）。
  - **`>= 4` 发纯路由批量生图/修图 → 方案 2（`gflow_batch_dispatch.py` 本地 CDP 自动连发，0 Token + 0 截屏）**：直接通过本机 `%LOCALAPPDATA%\Google\Chrome\User Data\DevToolsActivePort` 复用已登录桌面 Chrome（若 Chrome 144+ 首次弹出「允许远程调试」，用户仅需点一次「允许」）。内置 **0 次点击重试 + 四重绿灯硬熔断**（① 目标 URL 匹配、② 无登录墙/reCAPTCHA/错误 toast、③ 输入框已清空、④ `%` 生成进度出现或成品图数增加）与 **6–12 秒拟人停顿**（单批上限 `<= 20`–`30` 发），并自动落盘 `<manifest>.state.json` 断点状态。
    - **熔断自动接管分流（退出码 `2` 必触发）**：
      - `STOP_FOR_USER`（`auth_or_captcha` / `page_alert` / `connection_timeout`）→ **立即停手**，告知用户本人在桌面 Chrome 处理后，再加 `--resume` 续完剩余队列；
      - `FALLBACK_TO_SCHEME1_MCP`（`selector_miss` / `url_mismatch` / `generate_button_disabled` / `verify_timeout` / `needs_upload_fallback_to_mcp`）→ 派方案 1 轻量 `Flash` MCP 用文字清单诊断修通卡住的那 `1` 发，完成后跑 `--resume` 续完剩余队列（已完成条目绝不重发）。
  - **`>= 15` 发或追求 100% 纯手工点击 → 方案 3（0 Token 剪贴板）**：动手前主动询问用户是否改用第四节 **`open_google_flow.py` 剪贴板**直开方案。
- **单发提示词密度建议**：除复杂双面板精细修补外，正文字数建议控制在 **4,000–6,000 字符**高密度表达（降低生图尾部注意力衰减并大幅缩减重传体积）。

#### 方案 2 批量清单（`manifest.json`）与常用命令
```json
// 示例 A：台账项目模式（含 registry + figure）
{
  "registry": "<workspace>/review-project\\scripts\\prompt_registry.json",
  "delay_min": 6.0,
  "delay_max": 12.0,
  "max_shots": 20,
  "jobs": [
    { "id": "fig1_edit", "figure": "01_Fig1_Overview", "variant": "edit" },
    { "id": "fig1_tf", "figure": "01_Fig1_Overview", "prompt_file": "...", "block": 1, "variant": "standalone" }
  ]
}
```
```json
// 示例 B：无台账直发模式（无需 registry 与 figure，适合任何新项目或随手批跑）
{
  "delay_min": 6.0,
  "delay_max": 12.0,
  "jobs": [
    {
      "id": "direct_inline_1",
      "url": "https://flow.google.com/project/<pid>/collection/<cid>",
      "prompt_text": "Flat matte vector-style illustration on pure white background..."
    },
    {
      "id": "direct_file_2",
      "url": "https://flow.google.com/project/<pid>/edit/<media_id>",
      "prompt_file": "./my_edit_prompt.txt"
    }
  ]
}
```
```powershell
# 0. 只读握手与现役 Google Flow 状态探针（不点击、不填词）
python "<skill_dir>\scripts\gflow_batch_dispatch.py" --probe-only
# 1. 路由与字符数干跑校验（不触碰浏览器）
python "<skill_dir>\scripts\gflow_batch_dispatch.py" --manifest "<path>\manifest.json" --dry-run
# 2. 启动 0 Token 熔断连发（默认 6-12s 拟人间隔，异常退出码 2 后可 --resume 断点续传）
python "<skill_dir>\scripts\gflow_batch_dispatch.py" --manifest "<path>\manifest.json"
python "<skill_dir>\scripts\gflow_batch_dispatch.py" --manifest "<path>\manifest.json" --resume
```

#### 方案 1（`chrome-devtools-local` MCP）四步防假点击闭环

严格按以下四步顺序执行（非 MCP 的本地台账归档由当前窗口直接跑 0-Token `sync_prompt_obsidian.py --scan` 完成，无需开 Swarm 工人）：
1. **常规投喂零截图 + 交互关闭隐式快照**：正常填词与点击生图全过程**严禁调用 `take_screenshot`**；所有页面交互工具（如 `click`）务必传 **`includeSnapshot: false`**。
2. **空框先拍 1 次极简快照取 `uid`（严禁填词后再拍！）**：导航至目标 `/edit/<media_id>` 或 `/collection/<cid>` 且确认输入框为空时，**先调用 1 次 `take_snapshot(verbose=false)`** 提取 `button "开始生成"` 的 `uid`（同一集合内连续多发可复用该 `uid`；仅当 `uid` 因页面刷新失效时，也只在 `input_len === 0` 时补拍 1 次，绝不把上万字符的刚填提示词经由快照再吐回上下文）。
3. **默认关闭 `Flow 智能体`（`spark_off`）+ 原子 JS 填词（`--mode fill`）**：
   - 第 1 步（路由侦察）：
     ```powershell
     python "<skill_dir>\scripts\build_gflow_js.py" --registry "<workspace>\scripts\prompt_registry.json" --figure "<fig_id>" --variant auto --mode route
     ```
     （若要强制针对某张图修改，追加 `--variant edit --image <asset_or_8char_id>` 或 `--edit-id <uuid>`；若要指定纯文生图版，用 `--variant standalone`。）
   - 第 2 步（生成安全填词 JS — 自动关闭 `Flow 智能体`、等待最多 4 秒挂载、核验 `--expected-url` 防 SPA 意外跳页并校验按钮解禁）：
     ```powershell
     # 台账项目模式
     python "<skill_dir>\scripts\build_gflow_js.py" --registry "<workspace>\scripts\prompt_registry.json" --figure "<fig_id>" --variant auto --mode fill --expected-url "<cid_or_edit_id>" --out "<workspace>\output\_tmp_gflow_fill.js"
     # 无台账直发模式（省略 --figure，传 --prompt-text 或 --prompt-file）
     python "<skill_dir>\scripts\build_gflow_js.py" --mode fill --prompt-text "<正文>" --expected-url "<cid_or_edit_id>" --out "_tmp_gflow_fill.js"
     ```
     （仅当你明确需要开着 `Flow 智能体` 做中文探索式聊图时，追加 `--keep-agent`；`--mode submit` 现已默认等同安全填词，不执行不可靠的 JS `btnEl.click()`。）
   - 第 3 步：确认页面停留在预期 `target_url`（若 `route_kind == "upload_in_collection"` 先上传 `local_base_image`），调用 1 次 `evaluate_script` 执行填词脚本（优先 `sourcePath`，若 MCP 服务端报未配置工作区根目录 `Access denied` 则传入 `function` 内容），确认回执 `ok: true, action: "filled_ready_for_mcp_click", btn_disabled: false`（若返回 `reason: "url_mismatch"` 则立刻重新导航纠偏，严禁误发进错合集）。
4. **真实指针点击 + 画布实测验收（`--mode verify`）**：
   - **真实点击提交**：直接使用第 2 步空框状态取得的 `uid`，执行 **`click(pageId=..., uid=..., includeSnapshot=false)`**（**严禁仅靠 JS `btnEl.click()` 宣告提交成功**）。
   - **画布核验**：用 `build_gflow_js.py --mode verify` 生成只读验收脚本并执行 1 次 `evaluate_script`，确认 `input_len === 0`、空态提示消失且画布出现实时 `%` 生成进度或 `completed_image_count` 增加、无错误 toast 后，方才清理 `_tmp_gflow_*.js` 并宣告提交成功。
5. **选择器失效自愈与安全风控红线**：
   - 仅当返回 `reason: "selector_miss"` 或 `google_flow_selectors.json` 中 `"verified": false` 时，才跑一次 `--mode probe` 自愈更新 `google_flow_selectors.json`。
   - **零破坏操作**：严禁在 Google Flow 页面点击删除、重命名、移动或取消收藏任何既有图片与合集。
   - **遇登录墙或风控立即停手**：若返回 `reason: "auth_or_captcha"`（未登录或出现 `recaptcha`），**立即停止**，绝不尝试解题或绕过，通知用户在桌面 Chrome 手动处理并切换第四节 0 Token 兜底。

---

## 四、 0 Token 降级路径：桌面 Chrome Profile 直开 + 剪贴板（`scripts/open_google_flow.py`）

当 `chrome-devtools-local` 尚未重载、桌面 Chrome 未开启远程调试、遇风控暂停，或客户端无 MCP/浏览器工具（IDE Agent / Hermes）时，**严禁调用内置 `browser` 子代理**，立即运行零 Token 脚本（自动识别修改版去 `/edit/<id>`、文生图版去 `/collection/<cid>`，并自动读取 `chrome_profile` 如 `"Profile 1"`）：

```powershell
# 台账模式：自动识别首选块类型（修改版去图片，文生图去子合集）
python "<skill_dir>\scripts\open_google_flow.py" --registry "<workspace>\scripts\prompt_registry.json" --figure "<fig_id>"

# 台账模式：指定对某张图修改（如 a1b2c3d4），或指定纯文生图版去子合集
python "<skill_dir>\scripts\open_google_flow.py" --registry "<workspace>\scripts\prompt_registry.json" --figure "<fig_id>" --variant edit --image a1b2c3d4
python "<skill_dir>\scripts\open_google_flow.py" --registry "<workspace>\scripts\prompt_registry.json" --figure "<fig_id>" --variant standalone

# 无台账直发模式：任意网址 + 一段话或任意文件
python "<skill_dir>\scripts\open_google_flow.py" --url "https://flow.google.com/project/<pid>/collection/<cid>" --prompt-text "<正文>" --chrome-profile "Profile 1"
python "<skill_dir>\scripts\open_google_flow.py" --url "https://flow.google.com/project/<pid>/edit/<media_id>" --prompt-file "<任意.md或.txt>" --chrome-profile "Profile 1"
```

脚本会在 **1 秒内**把对应版本提示词写入系统剪贴板（UTF-8），并直接唤起你已登录的桌面 Chrome 对应 Profile 打开该图编辑页或子合集（`Ctrl+V` 回车即可生图，消耗 **0 Token**）。

---

## 五、 提示词 `.md` 头部入口与对话交付规范

1. **提示词文档顶部挂载链接**：
   - 产出新版提示词 `.md` 时，在文档顶部元信息引用区（**严格位于所有英文提示词代码块外部**，确保不触发零数字自检）加入：
     ```markdown
     > Google Flow 生图入口：[前往本图版合集](<resolved_url>)
     ```
2. **对话交付收口播报**：
   - 向用户交付结果时，明确列出：① 目标 Google Flow 子合集/编辑页可点击链接；② 本轮已通过 `chrome-devtools-local`（或已复制进剪贴板并直开 Chrome）投喂的具体提示词版本与块名；③ 提示用户在 Google Flow 挑出满意成品点「收藏（★/♥）」，后续只需说「同步 Google Flow 收藏」即可通过 `fig-obsidian-sync` 只读拉回入库。

---

## 六、 Google Flow 集合层级创建防套娃铁律（实测踩坑固化）

1. **当前选中集合决定父级归属**：在 Google Flow 中点击左侧「创建集合（`+`）」时，新集合会默认作为**当前正在查看的集合的子集合**。
2. **建顶层合集前必须退回项目根**：创建任何顶层集合前，务必先导航回项目根（`/project/<pid>`）并点击 `所有媒体`，确保不在任何 `/collection/<cid>` 内。
3. **内联重命名一键建集（`--mode create_collection`）**：点击 `button[aria-label='创建集合']` 后页面会直接聚焦内联输入框 `input[aria-label='重命名列表项']`（非弹窗）；可直接使用 `build_gflow_js.py --mode create_collection --name "<新集合名>"` 自动完成「点 `所有媒体` → 点 `创建集合` → 填名回车确认 → 校验 `sidebar_x` → 进入新集合并返回 `/collection/<cid>` URL」。
4. **同一父集合下连建多个同级子合集时，每次必须点回父集合**：刚建完第 1 个子合集后页面上下文会切换到它上面；若不重新点回父集合直接再点 `+`，第 2 个子合集就会被嵌套进第 1 个里（形成多级套娃）。
5. **建完立即校验左侧栏 `x` 坐标缩进**：在 `evaluate_script` 中检查所有集合按钮的 `getBoundingClientRect().x`（顶层固定 `x = 16`，一层子合集固定 `x = 28`；若出现 `x > 28` 说明发生意外嵌套，直接用 `drag` 拖回目标父节点或 `库` 根列表）。
6. **归集已有图片用外层卡片 `group` 节点拖拽**：图片卡片内部 `<img>` 为 `draggable="false"` 且被透明遮罩覆盖；归集时必须从 `take_snapshot(verbose=true)` 获取外层 `flow-grid-tile-container`（`group "<提示词>"`）的 `uid`，直接 `drag` 到目标集合按钮 `uid`（严禁点击 `移至回收站`）。
