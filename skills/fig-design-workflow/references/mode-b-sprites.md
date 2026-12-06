# 模式 B：满意底图 → Illustrator 可矢量化元件集合表（Mode B）

> 适用场景：用户已经有一张满意的机制图底图（或某个 Panel），希望把里面的各种细胞/组织元素拆出来，生成一张干净、统一画风、带英文名称、可直接丢进 **Adobe Illustrator 图像临摹（Image Trace）** 转成干净矢量路径的「元件集合图（Component Sprite Sheet）」。

---

## 一、 核心设计哲学：为 Adobe Illustrator 图像临摹而生

普通 AI 生成的「好看插图」进了 Illustrator 往往是灾难——喷枪渐变会碎成几十层同心色环，锯齿状伪足会爆出几百个杂乱锚点。同时，本模式也是构建与更新论文**「跨 Figure 唯一矢量细胞母版库」**的标准入口（供模式 A 所有整图效果图在 Illustrator 中作为底模进行 100% 一致性重建）：建立母版时遵循**三阶亚型分化原则**（每大类仅画标准母版；Tier 1 同源/转录组亚群在 Illustrator 内直接换色加标，不重复造细胞；仅 Tier 2 温和极化态与 Tier 3 显著状态变体需单独绘制变体元件）。所有提示词与质检标准，全部围绕**「一步临摹出干净贝塞尔矢量路径」**设计：

1. **细胞膜形态黄金甜点——「规则又自然」**：
   - **严禁僵硬齿轮状**（如 10 根等距放射状指突，像病毒或齿轮）。
   - **严禁高频生菜叶锯齿**（如 10–12 个细碎波浪褶皱，临摹时锚点爆炸）。
   - **目标形态（以巨噬细胞等不规则免疫细胞为例）**：**6–8 个宽大、圆润、低频平滑的贝塞尔波瓣（broad, rounded, low-frequency smooth lobes）**，波瓣之间是宽而浅的平滑凹湾，带轻微自然不对称感，轮廓线一气呵成。
   - **其他细胞保持高辨识度简洁几何轮廓**：如肿瘤细胞用略圆润的规则多边形（不画波浪边）、淋巴细胞用正圆大核、内皮/周细胞/成纤维细胞用平滑流线梭形、树突状细胞用清晰少分支的平滑星形突触。
2. **100% 平涂哑光色块（Flat Solid Matte Fills）**：
   - **绝对禁止**喷枪柔和阴影（airbrush shading）、径向渐变（radial gradients）、枕头式立体高光（pillow bevel/gloss）。
   - 细胞质、细胞核、核仁/内阴影（如有）均使用**边界清晰的单一平涂纯色块**，确保 Illustrator 图像临摹时每个色域就是 1 条干净闭合路径。
3. **统一细描边 + 充足白底留白**：
   - 若项目已锁定**同色系柔和描边**（如 `ColorBrewer Pastel2 + Set2` 方案，后期经 `fig-bio-vectorize` 转为 `1.65 pt` 等宽原生描边），则所有元件采用比自身填充深一档的同色系柔和闭合外框线；若无专项色卡要求，则统一使用细深板岩灰（dark slate）闭合外框线，避免纯黑死硬线条与半透明羽化边缘。
   - 纯白背景（pure solid white），元件之间及元件与下方文字之间保留宽裕空白，方便在 Illustrator 中一键魔棒删白底并按框选拆分单个矢量编组。
4. **标签与零数字铁律**：
   - 默认在每个元件正下方打印干净、无衬线（Arial/Helvetica 风格）的英文名称（按期刊口径，默认英式英文如 `Tumour cell`）。
   - **提示词正文中绝对禁止出现任何阿拉伯数字、相对比例数值或十六进制色号**（防止生图模型把 `1.0`、`0.42` 等数字误印在细胞下方）。

---

## 二、 Swarm 双工接力流水线（Antigravity 默认自动执行）

### 阶段 1：`vision-a`（强视觉模型，如 `gemini-4-hydrogen-high`）—— 拆图建档 / 质检找茬

- **首轮（输入为满意底图）**：
  1. 盘点底图中所有独立细胞/组织元件种类，给出一份清晰的元件清单（序号、中文名、英文标准名、形态特征、在底图中的相对大小分级、自然色彩描述及实测主色 Hex）。
  2. 直接复用内置抠图工具模块 [scripts/element_cutout_utils.py](../scripts/element_cutout_utils.py)（提供 `load_rgb`、`flood_bg_mask`、`polygon_mask`、`save_cutout`、`build_overview_grid`）编写精简裁剪脚本（输出至 `output/<project>_elements/`），切出每个元件的独立 PNG（`01_*.png` … `NN_*.png`）、一张带编号的网格总览图 `overview.png` 以及 `_metadata.json`。
  3. 视觉复核 `overview.png`，确认无切边残缺、无错漏元件后，在公告板向 `analyst-b` 交付精炼清单与路径。
- **迭代轮（输入为用户上传的新一轮 Sprite Sheet 生成图）**：
  - 针对以下 **5 项 Illustrator 临摹硬指标** 逐一找茬，点名具体到哪个细胞：
    1. **细胞膜轮廓**：是否出现僵硬齿轮刺，或过多高频锯齿波浪？
    2. **填色纯净度**：是否混入了喷枪渐变/枕头高光/半透明阴影？
    3. **描边一致性**：外框粗细是否统一、有无断线或毛边？
    4. **文字与数字污染**：有无漏印/错拼标签？有无泄露比例数字或乱码？
    5. **留白与网格间距**：元件之间、元件与文字之间是否贴得太近导致难切分？

### 阶段 2：`analyst-b`（强推理写作模型，默认 `gemini-4-neon-high`，备选 `claude-opus-5-5-high`）—— 编写结构化提示词文档

接收 `vision-a` 的清单/质检报告与用户的最新反馈，将版本化文档落盘至 `output/<project>_elements/cell_elements_sheet_prompt_vN.md`，必须包含以下固定结构：

1. **本轮修订要点**（简明对照上一轮问题，说明改了什么）。
2. **主提示词（Main Prompt，可直接复制生图）**：
   - 全局画风锚定（flat 2D editorial scientific vector illustration, 100% flat solid matte fills, zero gradients, uniform crisp thin dark-slate outline, pure white background, generous padding）。
   - 明确网格排布（如 `three rows of five evenly spaced isolated cells`），按行按列依次描述每个元件的**轮廓形态 + 细胞核形态 + 自然色彩 + 相对大小 + 正下方印刷的准确英文名称**。
   - **通篇零数字、零比例小数、零 Hex 色号**（连网格行列数也优先用英文词如 *three rows*, *five columns*, *six to eight broad smooth rounded lobes*）。
3. **负向提示词（Negative Prompt）**：
   - 集中封杀：`gradients, airbrush shading, soft shadows, 3D rendering, glossy highlights, specular reflections, scale numbers, floating digits, ruler bars, stiff radial spokes, gear-like pseudopods, choppy ruffled lettuce-like margins, overlapping cells, background texture, connecting arrows`。
4. **实用变体（Variants）**：
   - 提供「无字纯元件版」的最小替换指令，方便用户按需一键切换。
5. **Adobe Illustrator 图像临摹（Image Trace）推荐参数**：
   - 给出可直接照抄的参数建议（预设：16 色或低保真平涂；Paths 路径拟合、Corners 拐角平滑、Noise 噪点阈值、勾选 Ignore White 忽略白色、Expand 扩展 + Ungroup 解组清理步骤）。
6. **参考附录表（不复制进生图框）**：
   - 表格列出：槽位编号 | 英文标签 | 中文名称 | 建议 Hex 色号（胞质 / 胞核 / 描边）| 形态备注，供用户在 Illustrator 中精确校色。

---

## 三、 验收与收尾

- 协调者检查 `analyst-b` 落盘的提示词文档：逐行确认**主提示词中无残留数字/色号**、**所有元件无遗漏**、**标签拼写符合期刊要求**，再将可直接复制的提示词与核心改动呈现给用户。
- 若用户继续上传新一轮出图，直接在当前 Swarm 复用 `vision-a` → `analyst-b` 推进 `vN+1`；待用户确认元件表定稿后，向公告板发送 `[done]` 收尾并清理工人。
- **强制仓库记录收口**：每次产出元件集合表新版本或收到新一轮生成图后，必须同步更新 `scripts/prompt_registry.json` 并运行 `python scripts/sync_prompt_obsidian.py --scan` 更新 `Figures-Manuscript` 仓库与 `output/prompt_gallery.html`。
- **Google Flow 生图自动投喂收口**：通过零数字、扁平化、期刊拼写自检并完成入库后，默认调用 **`fig-gflow-prompt`**（[dispatch-sop.md](../../fig-gflow-prompt/references/dispatch-sop.md)）将本版元件表主提示词自动投喂至该元件图对应的 Google Flow 子合集启动生图（或由其 `scripts/open_google_flow.py` 复制并唤起桌面 Chrome）。
