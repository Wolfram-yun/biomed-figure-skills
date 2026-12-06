# Swarm 三段式接力协议（`≥ 5` 张分桶 Hydrogen 质检 + 按需 Neon High 终审）

本手册用于 Antigravity 客户端 `≥ 5` 张批量矢量化时协调者（Coordinator）的标准调度流程（`≤ 4` 张仅 1 张拼图，直接走模式 A 单窗顺序直跑，无需开 Swarm）；通过「按批分桶 + 对比拼图」减少约 70%–80% `Hydrogen` 重复上下文开销。

---

## 阶段 0：确认可用模型、分桶与建立工作目录

1. 协调者（主窗口优先选用 Flash / Hydrogen 轻模型）调用 `swarm(action="models")`，核实当前可用的：
   - **轻量识图/质检模型**：优先 `gemini-4-hydrogen-high`（不可用时退回 `gemini-4-hydrogen` 或 Flash 系列）。
   - **旗舰推理/终审模型**：`gemini-4-neon-high`（仅异常排查/跨图冲突风险时按需启用）。
2. **按批分桶（4–6 张 / 工人）**：`<= 4` 张直接走模式 A 单窗直跑（不启 Swarm）；`>= 5` 张按每组 4–6 张切分为多个桶（例如 24 张 = 4 个工人 `vec-1 .. vec-4`，而非 24 个工人）。
3. 建立隔离输出目录 `<work_dir>`（例如 `<workspace>/review-project\output\vectorize_batch_<MMDD>\`），**不要修改原目录里的任何 PNG 或 `.ai`**。

---

## 阶段 1：分桶并行 `Hydrogen` 下线（洗图 + `--contact-sheet` 批量目检）

调用 `swarm(action="add", name="vec", model="<hydrogen模型名>", tasks=[...], brief="...")` 为**每个 4–6 张桶**派出 1 条独立 `Hydrogen` 工人（`vec-1 .. vec-K`，保持默认 `workspace="inherit"`）：

- **每条 `Hydrogen` 下线在自己的桶 `bucket_i`（4–6 张图）上只做三件事**：
  1. 用 1 条命令并行净化整桶并自动生成双列对照拼图 `qc_bucket_<i>.png`：
     ```powershell
     & 'python' '<skills_dir>\fig-bio-vectorize\scripts\purify_4x.py' `
       --inputs "<img_1>" "<img_2>" ... "<img_m>" `
       --out-dir "<work_dir>" `
       --contact-sheet "<work_dir>\inputs_4x\qc_bucket_<i>.png"
     ```
  2. 只调用 **1 次** `read_file` 读取 `<work_dir>\inputs_4x\qc_bucket_<i>.png` 拼图（内含每张图 `[Orig Pad | 4x Clean]`、状态与阈值），统一核查全桶 4–6 张：
     - 外膜/核膜黑框是否 **100% 连续无断口**；
     - 细尖（如周细胞尾端、FDC 树突分支）是否**未捏合或截断**；
     - 腔体数量与颜色种类是否与原图一致；
     - **仅对 `WARN` 或拼图中看不清的局部微粒**，才额外 `read_file` 放大单张 `*_4x_clean.png` 与 `*_meta.json`。
  3. 在看板上逐项简洁回报：`stem -> PASS / WARN (gradient_warning) / FAIL (原因)`。

- **遇到 `WARN` 或 `FAIL` 时（绝不硬转）**：
  - 协调者派出 `neon-lead`（`swarm(action="add", name="neon-lead", model="gemini-4-neon-high", brief="...")`）分析原因：
    - 若确认为强渐变/阴影图：决定该图改走纯离线原始 `vtracer` 通道（`run_vtracer_batch.py`）还是提示用户先重新生出平涂图；
    - 若仅为细枝阈值偏高导致局部断线：由 `neon-lead` 指定新参数（如 `--t-dark`、`--blur-cyto` 或 `--color-merge-dist`）重跑该图 `purify_4x.py`。

---

## 阶段 2：单点汇总过 Adobe Illustrator 2024（防并发卡死 + 默认纯 SVG 提速）

> **铁律**：整个电脑只有一个 Illustrator 实例，**绝不允许多个 `Hydrogen` 工人同时调用 Illustrator**。

1. 协调者调用脚本汇总所有 `PASS` 样本生成 **1 份**极速临摹 ExtendScript（默认只导出 `*_ai_v2.svg`，跳过冗余中间 `.ai` 和 300% PNG 以提速约 25%–35%；仅需单图排查时加 `--with-intermediate-exports`）：
   ```powershell
   & 'python' '<skills_dir>\fig-bio-vectorize\scripts\gen_illustrator_jsx.py' --work-dir "<work_dir>" --mode trace
   ```
   产物为 `<work_dir>\trace_batch.jsx`。
2. 自动执行 `trace_batch.jsx`（默认免手动）：
   ```powershell
   & 'python' '<skills_dir>\fig-bio-vectorize\scripts\run_illustrator_jsx.py' --jsx "<work_dir>\trace_batch.jsx" --timeout 180 --auto-quit if-launched
   ```
   - 若脚本执行前 Illustrator 未运行，会在跑完且零打开文档后自动调用 `app.quit()` 安全关门，避免下一轮撞车；若桌面已无弹窗开启 Illustrator，也会自动走 COM 热投递并保持用户窗口开启。
   - **唯一退回条件**：仅当 `run_illustrator_jsx.py` 返回退出码 `2`（说明用户桌面 Illustrator 存在未保存提示或模态弹窗阻塞）时，才停止并请用户在 AI 窗口按 **`Ctrl + F12`** 手动选中 `<work_dir>\trace_batch.jsx` 执行。
3. 核验 `<work_dir>\method1_illustrator\illustrator_report.tsv` 中每张图均为 `OK`。

---

## 阶段 3：0 Token 整目录转 v3 原生等宽描边 + 线条均匀度核查

- 对于常规洁净批次，协调者直接运行单条批处理命令（`< 5` 秒完成，**0 模型 Token 消耗**）：
  1. 整目录转 2/N 路径原生等宽描边（默认 `1.65 pt`）：
     ```powershell
     & 'python' '<skills_dir>\fig-bio-vectorize\scripts\to_uniform_stroke.py' --work-dir "<work_dir>" --stroke-pt 1.65
     ```
  2. 批量核验所有 `v3_uniform_stroke\*_v3_stroke.svg` 的 `CV = 0.0%`、路径数与颜色表；仅当出现个别需按桶拆分排障或人工特判的复杂细胞时，才按 **4–6 张/桶**唤醒对应的 `vec-1 .. vec-K`（`Hydrogen`）处理。

---

## 阶段 4：看片台交付 + 按需 `Neon High` 终审 + 清理工人

1. 协调者运行 `build_compare_html.py` 生成 `<work_dir>\compare.html`（含透明底切换、`Ctrl+Y` 线框透视、`0.8–3.0 pt` 实时线宽滑块与悬浮路径探针），并按需用无头 Edge 截一张总览拼图。
2. **洁净批次免开 `neon-lead`**：若阶段 1 全部样本为 `PASS` 且阶段 3 `audit_stroke_width.py` 全员 `CV = 0.0%`、无断线或风格冲突风险，协调者直接向用户交付 `compare.html` 并 `kill` 工人；**仅当本批出现 `WARN`/`FAIL`、参数重调或跨图风格冲突风险时**，才由 `neon-lead`（`gemini-4-neon-high`）做跨图终审：核查所有细胞色板是否和谐、线宽比例是否跨图统一、是否满足目标期刊与工作区 `FIG_RULES.md` 规范。
3. 若需将最终定稿线宽的 v3 SVG 另存为原生 `.ai`，运行 `gen_illustrator_jsx.py --mode save_ai` 生成 `save_v3_ai.jsx`，再调用 `run_illustrator_jsx.py --jsx "<work_dir>\save_v3_ai.jsx" --timeout 180 --auto-quit if-launched` 全自动跑完即可。
4. 终审通过后，协调者调用 `swarm(action="kill", ...)` 释放全部工人，并向用户交付 `compare.html` 与成品路径。

---

## 无 Swarm 环境兼容

若在 IDE Agent / Hermes 等无 `swarm` 工具的客户端中运行，或用户明确指示「不用 swarm」，则由单窗主代理依次顺序执行：
`purify_4x.py`（一次传多图 `--inputs img1 img2 ...`）→ `gen_illustrator_jsx.py` → Illustrator 执行 → `to_uniform_stroke.py --work-dir` → `audit_stroke_width.py` → `build_compare_html.py`。
