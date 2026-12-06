# Google Flow「收藏」精准补捞操作规程（Google Flow Favorites SOP）

> 目标：只提取用户在 Google Flow 里点过「收藏」的胜出成品图，通过页面内存储的英文提示词文本精准配对回本地 `prompt_registry.json` 与 Obsidian 卡片，**零废片污染仓库**。

---

## 一、 前置代理与安全红线

1. **代理、模型与省额通道**：本地台账扫描与 Obsidian 同步（模式 1/2）由当前窗口直接跑 0-Token `sync_prompt_obsidian.py --scan` 完成，不开 `swarm` 工人；涉及 Google Flow 网页收藏补捞（模式 3）时，因 Antigravity `swarm` 工人沙箱不开放 `call_mcp_tool`，优先由 `define_subagent(EnableMCPTools=True, Model="flash")` 或轻量执行通道直接调用 **`chrome-devtools-local`** MCP（`--autoConnect` 直连桌面已登录 Chrome，免重复登录；交互务必传 `includeSnapshot: false`，多用 `evaluate_script(sourcePath=...)` 返回紧凑 JSON，禁止逐张截图）；仅当桌面 Chrome 远程调试未接入时，才降级调用内置 `browser` 子代理（固定 `Model="flash"`）。
2. **复用同一个浏览器会话**：若使用 `chrome-devtools-local` 则直接复用桌面 Chrome 标签页；若降级使用内置 `browser` 子代理，则用 `send_message` 续接，不要重复新开或中途 kill 掉。
3. **只读操作**：在 Google Flow 页面中严禁点击删除、取消收藏、重命名项目或触发新建/生图。
4. **认证与风控红线**：
   - 若页面跳转至 `accounts.google.com`，立即停步并请用户在可见浏览器面板里**手动完成登录**，登录完再用 `send_message` 唤醒同一子代理继续。
   - 严禁尝试解决或绕过任何 `recaptcha` / 人机验证。

---

## 二、 4 步标准流水线

### 步骤 1：只筛「收藏」，杜绝废片
- 打开目标项目合集页（如 `https://flow.google.com/project/<pid>/collection/<cid>`）。
- 点右上角筛选按钮，启用 **`创建日期 → 收藏`**（或 Favorites）过滤条件，截一张总览图并统计收藏总数。
- **实测 DOM 排雷提示（2026-11-29）**：
  - 左侧栏「收藏」按钮对合集内图片可能显示空态（`开始创建或拖放媒体`），只读扫图时应直接进入各目标 `/collection/<cid>` 核查；
  - 合集网格采用虚拟滚动容器 `div.cdk-virtual-scrollable.page-container`（单屏仅渲染约 16 张），脚本需以约 `600 px` 步长滚遍全容器；
  - 星标状态以每个 `flow-grid-tile-container` 内 `button[aria-label*="收藏"]` 为 `aria-label="取消收藏"` 或 `<mat-icon>` 计算样式含 `"FILL" 1` 为准；
  - 网格卡片 `img[data-media-id]` 是内部资产 ID，不等于点击打开后的 `/edit/<workflow_uuid>`，对比本地已归档 ID 时切勿仅凭 `data-media-id` 误判为未归档新图。

### 步骤 2：只读提取「提示词指纹」并先报清单
- 逐张点开收藏项详情页（`/edit/<id>`），点击 **`显示资源信息` (`i`)**，从右侧信息栏读取：
  - 完整或前 ~260 字符的英文提示词原文（及特征标题行、结尾标签行）
  - 生成日期、模型名与 `/edit/<id>` 直达 URL
- 在本地用 Python 对照 `prompt_registry.json` 与工作区 `output/**/*.md` 匹配出每张图所属图版与精确版本，**先以表格向用户确认配对清单**，点头后再下载。

### 步骤 3：安全顺序下载（遇 2K 风控自动退回 1K）
- 逐张打开确认后的 `/edit/<id>`，点 **`更多选项` (`⋮`) → `下载媒体内容`**。
- 若存在画质子菜单：
  - 先尝试最高无水印分辨率（如 `2K 已高清重塑`）；
  - 一旦 `2K` 触发 `recaptcha/enterprise`（`PUBLIC_ERROR_UNUSUAL_ACTIVITY`），**立即改选无水印 `1K 原始尺寸`**，绝不强试或绕过验证。
- 严格串行等待每张下载落盘完成后再跳下一张，记录 `<index> | <edit_id> | <downloaded_path>` 一一映射。

### 步骤 4：脱离临时沙箱 & 无损同步入库
1. **永久化拷贝**：将 `browser_sandbox\downloads\` 下的全部新图拷贝至工作区永久目录（如 `<workspace>\output\google_flow_favorites\`），规范重命名。
2. **更新台账**：将每张图写入 `prompt_registry.json` 对应迭代版本的 `output_images`（说明文字内附上 `/edit/<id>` 直达链接），按需更新图版 `primary_image` 与 `google_flow_url`（项目页 URL）。
3. **触发同步与验证**：运行 `sync_prompt_obsidian.py --registry <path>`，并执行校验脚本确认 0 破图、`USER_NOTES` 0 覆盖。
