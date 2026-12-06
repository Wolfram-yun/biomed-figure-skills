# 管线原理与 7 个可复用脚本参考手册

所有脚本均使用 `python` 运行，无任何工作区路径硬编码。

---

## 一、核心技术路线（为什么 v3 能做到既顺滑又 100% 等宽）

1. **传统直出的两大坑**：
   - 低像素细胞裁切图（146–304 px）黑描边仅有 ~2 px 宽且半数为抗锯齿灰像素，直接临摹会被 Illustrator 当噪点抹除，直接 `vtracer` 会把一条黑线撕成 6–8 段杂色碎片。
   - 用黑剪影垫底 + 彩块覆盖的传统 4 路径画法，即使精度再高也会出现“外框偏细（1.45 pt）、核膜偏粗（1.91 pt）”和 4%–8% 的波动起伏。
2. **本技能的四步解法**：
   - **Step 1（`purify_4x.py`）**：4× Lanczos 平滑放大 → 自动搜寻最小不漏底亮度阈值 `T_dark` → C 级 `ImageDraw.floodfill` 自动剥离外背景并枚举 **1 腔 / 2 腔 / N 腔**闭合内部腔体 → 合并同色颗粒 → 温和光滑边缘并按画家顺序复合成严格平涂净化图（遇强渐变自动触发 `gradient_warning` 保护）。
   - **Step 2（`gen_illustrator_jsx.py` / `run_vtracer_batch.py`）**：在无杂色干扰的 4× 净化图上执行高保真描边（AI 2024 可出极简锚点，如圆细胞全细胞仅 29 锚点），自动缩回 1× 逻辑尺寸并对齐 16 pt 安全画板边距。
   - **Step 3（`to_uniform_stroke.py` + `audit_stroke_width.py`）**：自动配对每个暗色闭合剪影与内部彩块，改写成 **2 路径（或 N 路径）原生居中 `Stroke`**（默认 `1.65 pt`，圆角连接），无黑框小颗粒保留 `stroke="none"` 叠放其上；直接消除“外细核粗”与线宽抖动（`CV = 0.0%`）。
   - **Step 4（`build_compare_html.py`）**：产出离线交互看片台 `compare.html`，支持实时拖动 `0.8–3.0 pt` 线宽滑块与 `Ctrl+Y` 线框透视。

---

## 二、脚本 CLI 用法一览

### 1. `scripts/purify_4x.py` — 4× 平滑放大 + 泛化 N 腔纯色净化 + 渐变预警 + 质检拼图
```powershell
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\purify_4x.py' `
  --inputs img1.png img2.png `
  --out-dir D:\path\to\work_dir `
  --scale 4 --pad 16 --min-cavity-px 64 --color-merge-dist 18 `
  --contact-sheet D:\path\to\work_dir\inputs_4x\qc_bucket_1.png
```
- **原子级并行与分桶输出**：每张图独立写入 `<out-dir>/inputs_4x/<stem>_meta.json`（含真实缩放倍数 `scale` 与 `requested_scale`）、`<stem>_4x_clean.png` 与 `<out-dir>/inputs/<stem>_pad.png`；若同次传入多图（或带 `--merge-manifest`），同时汇总写出 `manifest_4x.json`；传入 `--contact-sheet <path>` 时自动拼出 2 列 `[Orig Pad | 4x Clean]` 对比质检图（标绿 `OK` / 标红 `WARN`），便于 `Hydrogen` 分桶工人单次 `read_file` 批量目检。
- **渐变自动预警**：统计腔体内像素亮度标准差与分位差（如 `cavity_lum_std > 18.0` 或 `p90_p10 > 45.0`），命中时设 `gradient_warning: true`，默认跳过生成平涂图并建议改走 `vtracer` 原图模式；确认强制压平时可加 `--force-flat`。

### 2. `scripts/gen_illustrator_jsx.py` — 汇总生成单份 Illustrator 2024 总控脚本
```powershell
# 生成极速 SVG-only 图像临摹脚本 trace_batch.jsx（默认跳过中间 .ai 和 300% PNG，提速约 25%–35%）
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\gen_illustrator_jsx.py' --work-dir D:\path\to\work_dir --mode trace

# 如排查阶段需要保留中间 *_ai_v2.ai 和 300% 预览图，可显式开启：
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\gen_illustrator_jsx.py' --work-dir D:\path\to\work_dir --mode trace --with-intermediate-exports

# 生成将 v3 原生描边 SVG 转存为 .ai 的脚本 save_v3_ai.jsx
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\gen_illustrator_jsx.py' --work-dir D:\path\to\work_dir --mode save_ai
```
- **Windows Illustrator 自动执行（首选免手动）**：生成 `.jsx` 后直接运行下文 **§二.7 `run_illustrator_jsx.py`**（默认 `--auto-quit if-launched`，实测冷启动 ~14 秒、热实例 ~3.5 秒、零画布 `app.quit()` ~0.6 秒安全退出，全程无需按键）；仅当桌面 Illustrator 挂有模态弹窗导致超时（退出码 `2`）时，才退回在 AI 窗口按 **`Ctrl + F12`** 选中脚本执行。

### 3. `scripts/to_uniform_stroke.py` — 转为原生等宽描边 SVG（`CV = 0.0%`）
```powershell
# 单图模式（Swarm 下线用）
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\to_uniform_stroke.py' `
  --input D:\path\to\work_dir\method1_illustrator\<stem>_ai_v2.svg `
  --output D:\path\to\work_dir\v3_uniform_stroke\<stem>_v3_stroke.svg `
  --stroke-pt 1.65

# 整目录批处理模式
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\to_uniform_stroke.py' `
  --work-dir D:\path\to\work_dir --stroke-pt 1.65
```
- 自动兼容 **1 腔 / 2 腔 / N 腔**及**无黑边胞内颗粒**（保留为 `stroke="none"` 置顶）。

### 4. `scripts/run_vtracer_batch.py` — 纯离线 `vtracer` 批处理（Mode C / 渐变备选）
```powershell
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\run_vtracer_batch.py' `
  --inputs D:\path\to\work_dir\inputs_4x\*_4x_clean.png `
  --out-dir D:\path\to\work_dir\method2_vtracer --scale-down 4
```
- 强制按顺序传入全部 13 个位置参数以兼容 Python 3.14 下的 `vtracer 0.6.15`，并自动清理 `#FFFFFF` 背景路径。

### 5. `scripts/audit_stroke_width.py` — 贝塞尔曲线线宽与均匀度质检
```powershell
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\audit_stroke_width.py' --svg <path_to_svg>
```
- 原生 Stroke 版直接核验属性一致并报告 `CV = 0.0%`；传统剪影叠层版沿弧长均匀采样 600 点测算中位线宽与 `CV%`。

### 6. `scripts/build_compare_html.py` — 生成离线可交互对比看片台
```powershell
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\build_compare_html.py' `
  --work-dir D:\path\to\work_dir --out-html D:\path\to\work_dir\compare.html --default-stroke 1.65
```

### 7. `scripts/run_illustrator_jsx.py` — 免手动 Illustrator 2024 自动运行器（带硬超时与安全关门）
```powershell
& 'python' '<skills_dir>\fig-bio-vectorize\scripts\run_illustrator_jsx.py' `
  --jsx D:\path\to\work_dir\trace_batch.jsx --timeout 120 --auto-quit if-launched
```
- **零路径硬编码**：自动从 Windows 注册表 `HKCR\Illustrator.Application\CLSID` 解析本机 `Illustrator.exe`（可用 `--ai-exe` 覆盖）。
- **已验证传输机制**：Windows Illustrator 2024 直接命令行传 `.jsx` 会静默等待（实测 40 秒未执行），而 COM `New-Object -ComObject Illustrator.Application` + `DoJavaScriptFile` 实测冷启动 ~13.9 秒、热实例 ~3.5 秒、零文档 `app.quit()` ~0.6 秒安全退出；默认 `--mode auto` 自动走该通道。
- **安全自动退出策略（`--auto-quit`）**：`if-launched`（默认，仅本次由脚本冷启动且结束时 `app.documents.length === 0` 才调用 `app.quit()`，避免破坏用户开着的画布）、`always-if-empty`（只要零画布即退出）、`never`（保持开启）；若桌面有弹窗卡住触发 `--timeout`，只终止外层 PowerShell 等待进程（绝不强杀用户 Illustrator），并返回退出码 `2` 提示 `Ctrl + F12` 兜底。

---

## 三、已验证算法与环境避坑备忘

1. **Pillow `floodfill` 大图防卡死**：Pillow 13.0 的 `ImageDraw.floodfill` 在底层为纯 Python 实现，直接对 `1024×1024` 以上带杂点/渐变图做多轮连通域扫描会卡死超过 30 秒。`purify_4x.py` 已内置 `<= 360 px` 缩略图早停预检（`max_comps=48`）及输出最长边 `1400 px` 封顶，重构脚本时严禁删掉这两道保护。
2. **SVG 贝塞尔曲线测厚采样密度**：切勿用位图导出 PNG 直接测亚像素描边粗细（抗锯齿灰边会误判）；用矢量曲线测厚时，对极简锚点曲线（如 17–29 锚点圆细胞）每段贝塞尔必须采样 `>= 60` 点并按弧长均匀重采样（`>= 600` 点），否则低采样密度会因跨段距离虚高极差与 CV%。
3. **`vtracer 0.6.15` + Python 3.14**：`convert_image_to_svg_py` 传入关键字参数必触发 `0xC0000005` 崩溃，须固定使用全部 13 个位置参数。
