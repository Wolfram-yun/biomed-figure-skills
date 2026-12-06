# Obsidian 配图提示词库与 HTML 看片台规范（Obsidian Hub Spec）

## 一、 仓库与目录结构

- **真实仓库根目录**（`.obsidian` 所在位置）：`<figures_obsidian_vault>`
  - 同步前必须校验 `<vault_root>\.obsidian` 存在，防止误写入外层父目录。
- **单项目目录布局**：
  ```text
  <vault_root>\
  ├── 00 仓库总索引.md
  └── <项目文件夹>\                  # 如：项目名称（例如 Review-Project）
      ├── 00 配图提示词总控台.md
      ├── 01_<图版名>.md ... NN_<图版名>.md
      └── _assets\
          ├── <规范重命名图片>
          └── inbox\
              ├── README_GoogleFlow入库说明.md
              ├── 01_Fig1_Overview\ ... NN_<id>\
              └── 99_Unsorted\
  ```

---

## 二、 `prompt_registry.json` 单一事实源 Schema

位于工作区 `scripts/prompt_registry.json`：

- 顶层字段：`schema_version`、`project`、`obsidian_vault_root`、`obsidian_project_folder`、`output_dir`（可选，缺省取 `html_gallery_path` 所在目录）、`html_gallery_path`、`default_google_flow_url`（项目主页兜底 URL）、`figures`。
- 每个 `figure` 对象包含：
  - `id`、`note_filename`、`title`、`figure_slot`、`manuscript_anchor`、`status`、`latest_version`、`google_flow_url`（优先填本图版对应的 `/collection/<cid>` 子合集直达链接，缺省回退 `default_google_flow_url`）
  - `source_conversations`、`prompt_dir`、`tags`、`primary_image`、`google_flow_inbox_images`
  - `iterations`（倒序，最新在前）：每轮含 `version`、`date`、`prompt_files`、`extra_docs`、`input_images`、`output_images`、`audit_summary`、`inline_prompts`。

---

## 三、 Obsidian 卡片标准解剖结构

每张图版卡片固定包含以下区块：

1. **YAML Frontmatter**：`figure_id`, `status`, `latest_version`, `target_journal`, `google_flow_url`, `source_conversations`, `prompt_dir`, `updated`, `tags`。
2. **顶部导航栏**：返回 `[[00 配图提示词总控台]]` ＋ `[🖼️ 在浏览器打开并排看片台](file:///...)` ＋ 源目录与 Google Flow 链接。
3. **防覆盖手写批注区**：
   ```markdown
   ## 📝 下次修改要求（手写区 · 同步脚本永不覆盖）
   <!-- USER_NOTES_START -->
   ...
   <!-- USER_NOTES_END -->
   ```
   - 同步脚本重生成卡片前，必须先从旧文件中提取 `USER_NOTES_START` 到 `USER_NOTES_END` 的全部内容、非空 `google_flow_url` 与用户修改过的 `status`，再写回新文件。
   - **URL 升级优先级**：若旧卡片里只填了项目根地址（等于 `default_google_flow_url`），而 `prompt_registry.json` 已升级为更精细的 `/collection/<cid>` 子合集链接，则自动升级为子合集链接；若用户在 Obsidian 卡片内手工填入了其他自定义链接，则继续完整保留。
4. **当前关键参考 / 实测图**：优先内嵌 `![[<primary_image>|750]]` 及 `_assets/inbox/` 新图。
5. **倒序迭代链**：每轮列出提示词文件、审计摘要、输入/出图 `![[...|650]]`，以及用 Obsidian 折叠块包裹的完整提示词。
   - **Callout 语法硬坑**：在 `> [!quote]- 展开提示词：...` 内包裹代码块时，**内部每一行（包括空行与结尾 `` ``` ``）都必须以 `> ` 或 `>` 开头**，否则空行会直接打断折叠块。

---

## 四、 `--scan` 增量发现与 `prompt_gallery.html` 规则

- **收件箱扫描**：扫描 `_assets\inbox\<fig_id>\` 中 `.png/.jpg/.jpeg/.webp` 文件，按 MD5 去重后以 `<fig_id>_gflow_<YYYYMMDD>_<md5前8位>.<ext>` 复制到 `_assets\` 并追加到 `google_flow_inbox_images`。
- **提示词文档扫描**：扫描工作区 `output_dir` 下新增的 `*prompt*.md` / `*提示词*.md`，**必须排除** `_tmp*` 文献报告、`structure_1101` 规则目录及 `*handoff*` 模型交接提示词，以免误污染版本链。
- **HTML 看片台路径**：`prompt_gallery.html` 中的图片路径通过 `os.path.relpath(asset_abs, html_dir)` 计算并经 `urllib.parse.quote(..., safe="/.:")` 对中文目录转义，保证本地 `file:///` 离线打开零破图，并支持左右并排对比、一键复制提示词，以及在每张图版顶部与每段提示词旁直接提供「打开 Google Flow」和「复制并去 Google Flow」按钮。
