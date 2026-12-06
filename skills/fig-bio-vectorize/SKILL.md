---
name: fig-bio-vectorize
description: >-
  General-purpose biomedical flat-illustration bitmap-to-vector workflow: 4x smooth upscale and
  N-cavity topological color purification -> single-batch Adobe Illustrator 2024 Image Trace (or
  offline vtracer fallback) -> 2-or-N-path native uniform-stroke SVG/AI (CV=0.0%, default 1.65 pt)
  with a live stroke-width HTML comparison viewer. In Antigravity, runs single-window directly
  for <= 4 images (1 contact sheet) and triggers batched Hydrogen Swarm (4-6 images/worker) for
  >= 5 images, with single batched Illustrator .jsx via run_illustrator_jsx.py and on-demand
  Neon High only for gradient/broken-line/cross-cell anomalies.
  Triggers: "位图转矢量", "细胞矢量化", "批量转SVG", "批量转AI", "图像临摹精修",
  "原生等宽描边", "fig-bio-vectorize", "bitmap to vector", "uniform stroke vectorize".
  Not for from-scratch programmatic diagrams (use scientific-illustrator-agent) or statistical
  plots (use make-figures or nature-figure).
---

# fig-bio-vectorize — 生物平涂位图转原生等宽矢量工作流

> 本技能采用**「轻量总路由 `SKILL.md` + 两个按需子手册 + 7 个无硬编码 CLI 脚本」**结构。先判断执行模式并只读对应子手册。

---

## 一、模式路由（按需只读对应手册）

| 任务场景 | 执行模式 | 必读子手册 |
|---|---|---|
| `≥ 5` 张细胞/元件批量转矢量（Antigravity 按批分桶启用 Swarm，**每条 `Hydrogen` 负责 4–6 张**） | **模式 B：Swarm 分层接力（≥ 5 张默认）** | [references/swarm-protocol.md](./references/swarm-protocol.md) + [references/pipeline-and-scripts.md](./references/pipeline-and-scripts.md) |
| `≤ 4` 张图（含单张精修，仅 1 张对比拼图）/ 无 Swarm 客户端（IDE Agent / Hermes）或用户要求「不用 swarm」 | **模式 A：单窗顺序高精管线（AI 2024 优先）** | [references/pipeline-and-scripts.md](./references/pipeline-and-scripts.md) |
| 不开 Illustrator、离线极速批量转 SVG 或含渐变阴影素材 | **模式 C：纯离线 `vtracer` 通道** | [references/pipeline-and-scripts.md](./references/pipeline-and-scripts.md) |

---

## 二、数量门槛、Swarm 分层模型与单实例防冲突规则（Antigravity 省额门禁）

1. **数量门槛与按需分层派发规则**：
   - **`≤ 4` 张图（含单张精修）单窗直跑**：`purify_4x.py --contact-sheet` 仅生成 1 张对比拼图，默认走**模式 A 单窗顺序直跑**，严禁为此开 Swarm（避免多余 ~3 万 token 工人冷启动底噪）。
   - **`≥ 5` 张图按批分桶（4–6 张/工人）**：主窗口协调者优先选用 Flash / Hydrogen 轻模型，统一通过 `swarm(action="add", name="vec", model="<Hydrogen模型>", tasks=[...])` 按 **4–6 张/桶**派发 `Hydrogen` 轻量级下线（如 24 张派 4 条而非 24 条；先调 `swarm(action="models")` 确认，优先 `gemini-4-hydrogen-high`，配额受限时降级 Flash）。每条下线用 `purify_4x.py --contact-sheet` 一次处理整桶并只读 1 张对比拼图完成目检（降低约 70%–80% `Hydrogen` 额度消耗）。
   - **`Neon High` 仅按需排查终审（洁净批次免开）**：经协调者 0-Token 跑完 `to_uniform_stroke.py --work-dir` 与 `audit_stroke_width.py`（全员 `CV = 0.0%`、无 `gradient_warning`、无断线异常）的洁净批次，直接生成 `compare.html` 验收交付，**不再额外开 `neon-lead` 工人走过场**；**仅当触发 `gradient_warning`、断线调参或跨图风格冲突风险时**，才按需派 `Neon High`（`gemini-4-neon-high`）排查终审。
2. **本机单实例 Illustrator 2024 三段式接力（严禁多工人并发抢 AI）**：
   - **阶段 1（单窗或分桶并行）**：`≤ 4` 张由主窗直接跑完 4× 洗色与拼图目检；`≥ 5` 张时每桶 1 条 `Hydrogen` 下线并行跑完 4× 洗色、生成 `--contact-sheet` 拼图与各图 `*_meta.json` 落盘，单次看图质检后回报看板。
   - **阶段 2（单点串行极速临摹）**：协调者调用 `gen_illustrator_jsx.py --mode trace` 把所有过审图片汇总为 **1 份 `trace_batch.jsx`**（默认仅输出 `.svg`，跳过冗余中间 `.ai` 与 300% 大预览图以提速约 25%–35%；仅排查需求时加 `--with-intermediate-exports`），随后默认直接调用 `run_illustrator_jsx.py --jsx "<work_dir>\trace_batch.jsx"` 全自动执行并在零打开文档时安全退出 Illustrator（冷启动与无弹窗热实例均免按键）；仅当用户屏幕上的 Illustrator 存在未保存弹窗阻塞自动化并超时返回退出码 `2` 时，才退回提示用户按 `Ctrl+F12` 手动选中该脚本。
   - **阶段 3（0 Token 批转 + 按需终审）**：洁净批次由协调者直接运行单条 `to_uniform_stroke.py --work-dir` 与 `audit_stroke_width.py`（5 秒内完成、0 模型额度；若有疑难再交 `Hydrogen` 分桶复检），无异常直接交付 `compare.html`；仅存在预警或跨图风格风险时由 `Neon High` 终审并 `kill` 全部工人。

---

## 三、跨模式共享硬红线

1. **源素材严格只读 + 隔离输出**：严禁覆盖原位图或已有的 `.ai` 文件；批处理一律落盘至独立工作目录（如 `output/vectorize_<tag>/`），确认验收后再按需拷入正式素材库。
2. **先 4× 洗色再临摹（严禁直接拿低像素原图喂描边）**：低像素裁切图外框仅 1–2 px，直出会被 AI 当噪点吃掉或被 `vtracer` 切碎；必须先过 `purify_4x.py` 4 倍平滑放大 + N 腔拓扑纯色净化。
3. **强渐变/阴影自动预警**：`purify_4x.py` 检测到腔内亮度离散过大（`gradient_warning=true`）时**自动报警并停止强行平涂**，交由 `Neon High` 决定改走原始 `vtracer` 或提示用户改用无渐变纯平涂版本。
4. **原生等宽描边默认 `1.65 pt`（`CV = 0.0%`）**：通过 `to_uniform_stroke.py` 去掉双层黑剪影，将胞质、细胞核及全部闭合腔体转为原生居中 `Stroke`（支持 1 腔红细胞、2 腔常规细胞、N 腔多叶/多颗粒细胞），彻底消除“外细核粗”与粗细起伏；每次交付默认附带含 **0.8–3.0 pt 实时线宽滑块** 与 **`Ctrl+Y` 线框透视** 的离线 `compare.html`。
5. **`vtracer` Python 3.14 传参铁律**：在 `<python_venv>`（Python 3.14）调用 `vtracer.convert_image_to_svg_py` 时，**必须按顺序传入全部 13 个位置参数**，禁止传关键字参数（否则触发 `0xC0000005` 崩溃）。
6. **通用路径规范**：所有脚本统一使用 `python` 与命令行传参，脚本内严禁写死具体项目路径或客户端私有目录。
