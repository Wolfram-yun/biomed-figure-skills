---
name: fig-design-workflow
description: >-
  Two-mode biomedical mechanism figure workflow for top-tier journals (e.g., Nature Immunology /
  Nat Rev Immunol) and Adobe Illustrator vectorisation. Mode A handles full-figure skeleton design,
  scientific fidelity audit against manuscript text, reference-figure benchmarking, and iterative
  text-free-to-labelled prompt drafting, and post-QA Google Flow prompt dispatch. Mode B extracts distinct biological elements from an
  approved base figure into a clean, flat-matte, Illustrator Image-Trace-ready component sprite
  sheet. In Antigravity, uses Swarm dual-worker relay (vision-a -> analyst-b) when inspecting/segmenting
  images, and skips vision-a for text-only prompt iterations.
  Triggers: "机制图骨架", "生图提示词", "画机制图", "改机制图", "审一下这张机制图",
  "提取细胞元件", "细胞元件集合图", "元件表", "适合AI矢量化", "图像临摹元件",
  "fig-design-workflow", "mechanism figure prompt", "illustrator sprite sheet".
  Not for statistical plots (use make-figures or nature-figure) or direct Illustrator COM drawing
  (use cell-lct or scientific-illustrator-agent).
---

# fig-design-workflow — 生物医学机制图与可矢量化元件表双模式工作流

> 本技能采用**「轻量总路由 + 两个按需子手册」**结构。触发后**先判断用户意图属于模式 A 还是模式 B，只读取对应的子手册**，不要同时加载两份手册浪费上下文（仅在用户明确要求端到端「先出整图再拆元件」时依次读取）。

---

## 一、 模式路由（看了需求，按需只读对应手册）

| 用户需求特征 | 路由模式 | 必读子手册（只读对应那份） |
| :--- | :--- | :--- |
| 设计整张机制图骨架、对照论文正文审图、参考顶刊图规划血管/组织切面、生成纯白底独立结构素材（血管/器官切面）以统一画风拼装、迭代无字底图/带字版提示词、挑刺局部生物逻辑 | **模式 A：整图骨架审计与提示词迭代** | [references/mode-a-layout.md](./references/mode-a-layout.md) |
| 从已满意的底图中分割细胞/组织元件、生成细胞元件集合图（Sprite Sheet）、迭代细胞膜形态与平涂画风以适配 Adobe Illustrator 图像临摹（Image Trace） | **模式 B：底图拆解与可矢量化元件表** | [references/mode-b-sprites.md](./references/mode-b-sprites.md) |
| 提示词通过自检与入库后，默认自动调用独立技能 `fig-gflow-prompt` 投喂 Google Flow 启动生图 | **收口投喂：默认调用 `fig-gflow-prompt`** | [fig-gflow-prompt/SKILL.md](../fig-gflow-prompt/SKILL.md) / [dispatch-sop.md](../fig-gflow-prompt/references/dispatch-sop.md) |

---

## 二、 跨模式共享红线（两种模式均强制执行）

1. **先 Grill，再动手**：需求有歧义或关键设计未拍板时，先给出诊断与带 `(Recommended)` 选项的追问，对齐后再落盘；事实性问题（读论文正文、查项目规则、看参考图）自己先查，不拿事实问题去问用户。
2. **科学忠实度铁律（零超额断言）**：
   - 画面不得超出论文正文证据；不编造未在正文中出现的百分比、剂量或标志物。
   - **线条样式严格映射证据强度**：实线 = 已证实机制；虚线 = 假说 / 相关性 / 未经直接验证的推论。
   - 若正文报告了双面效应（如促瘤与抗瘤并存），画面必须体现刹车/反向制衡力量。
3. **提示词「零数字 / 零色号」铁律**：
   - **主提示词与负向提示词正文中严禁出现任何阿拉伯数字（`0`–`9`）、符号（`#`、`%`、`°`）、比例小数或十六进制色号**——连 `3D`、`2.5D`、`90°`、`Image 1`、`Image 2` 都须改写为纯英文词（如 *two-dimensional*、*the first reference image*、*two or three*），否则生图模型极易将数字直接印在画面里。
   - 全部改用**定性相对大小**（如 *largest*, *roughly half as wide*, *slender elongated*）和**自然色彩词**（如 *muted sage green*, *soft dusty lavender*）。精确 Hex 色号、尺寸比例与中英文对照表只放在提示词文档末尾的**参考附录表**中。
   - 带字参考版若涉及含数字或上标术语（如 `M1-like`、`M2-like`、剂量范围），在提示词正文中改用**无数字概念占位词**（如 `Activated macrophage`、`Regulatory macrophage`），并在附录中给出 Illustrator 后期 1 对 1 替换清单；交付前务必核查主提示词与负向提示词代码块为 **0 阿拉伯数字、0 `#` 色号**。
4. **AI 栅格图定位**：AI 生成的栅格图仅作为**构图草稿**或**待临摹的元件素材**，投稿前必须在 Adobe Illustrator 或 BioRender 中矢量化重绘与排版。
5. **工作区规则自动发现**：开工前轻量化检查当前工作区是否存在 `FIG_RULES.md`、`CELL_STYLEBOOK.md`（或 `output/*/FIG_RULES.md`、`output/*/CELL_STYLEBOOK.md`）及目标期刊要求；若存在则优先遵循其拼写（如 *Nature Immunology* 英式英文：`tumour`, `polarisation`, `signalling`, `antitumour`）、细胞母版、配色与版式红线，且严格保护只读原稿。
6. **强制仓库记录门禁（每次生图或产出新提示词必执行）**：
   - 凡本轮**产生了新/迭代提示词 `.md`**，或**收到/生成了新一轮图片**（含对话上传图、Google Flow 导出图），**在向用户交付前必须完成两步**（详见 `fig-obsidian-sync` 技能规范）：
     1. 更新工作区 `scripts/prompt_registry.json`（补入本轮版本号、提示词路径、新增图片及视觉审计摘要，保证图↔词一一绑定）；
     2. 执行 `python scripts/sync_prompt_obsidian.py --scan`，把记录同步写入独立配图仓库 `<figures_obsidian_vault>` 并刷新 `output/prompt_gallery.html`（严禁写入个人档案库 `<personal_obsidian_vault>`，严禁覆盖卡片顶部 `USER_NOTES` 手写区）。
   - 未完成仓库记录更新，不得宣告本轮生图/改词任务完成。
7. **Google Flow 投喂收口（默认调用独立技能 `fig-gflow-prompt`）**：
   - 仅在 `analyst-b` 提示词通过零数字/零符号/拼写自检且完成 `fig-obsidian-sync` 台账同步后触发；除非用户明确说「只写词不发图」或「不用 Google Flow」，本技能**默认按 [fig-gflow-prompt](../fig-gflow-prompt/SKILL.md)（[dispatch-sop.md](../fig-gflow-prompt/references/dispatch-sop.md)）台账项目模式执行投喂**，严格执行「`1–3` 发 MCP / `>= 4` 发 `gflow_batch_dispatch.py` 0 Token 熔断连发 / `>= 15` 发可选剪贴板」与「修改版去 `/edit/<media_id>`、文生图去 `/collection/<cid>`」。
   - **读写隔离**：本技能与 `fig-gflow-prompt` 仅负责上游出词与投喂生图；下游收藏成品回流仍严格由 `fig-obsidian-sync` 以只读方式执行。
8. **跨 Figure 细胞样式统一与「前松后紧」双段制**：
   - 同一篇论文中，**同一类细胞共用一套标准样式**；亚型间遵循**三阶分化规范**：① **Tier 1（锁形换色/加标）**：同源谱系、T/B 亚群或转录组集群 100% 锁定同一几何轮廓与核型，只换色或挂标签；② **Tier 2（同母版微调/挂件 + 换色）**：明确功能极化态保留家族基础母版（同核型与平滑描边画风）前提下允许温和调整或加装小挂件；③ **Tier 3（专属状态变体轮廓）**：单核穿壁、肿瘤死亡四型、胞葬或浆细胞/HEV 等剧烈形变启用专属状态变体轮廓。
   - **前松（AI 效果图阶段）**：模式 A 整图提示词以宏观构图、因果流畅度与配色和谐为先，每个细胞大类只用 **3–6 个英文词的轻锚定短语**（色系 + 细胞大类），**严禁塞入核型偏移、波瓣数目、描边磅数等微观解剖约束**，防止模型顾此失彼导致主体结构幻觉变形。
   - **后紧（Illustrator 矢量重建阶段）**：把通过验收的 AI 效果图当作构图底模，进 Adobe Illustrator 后统一从项目唯一矢量母版库（经模式 B + `fig-bio-vectorize` 生成的等宽同色描边元件）复制并按三阶规范换色替换，实现 100% 跨 Figure 统一。

---

## 三、 执行架构：按「有无新图」决定 Swarm 双工接力（Antigravity 省额门禁）

在具备 `swarm` 工具的客户端（如 Antigravity）中，**按本轮是否需要看图**决定是否启动 Swarm 双工接力（若用户明确说「不用 swarm」则一律单窗直跑）：

- **触发 Swarm 双工接力的条件（有图要看）**：首版拆解参考图/草图、生图返修视觉挑刺、或模式 B 底图拆元件与元件表质检——启用 `vision-a`（Hydrogen）→ `analyst-b`（Neon High），且**协调者主窗口优先选用 Flash / Hydrogen 轻模型**，避免主力模型在调度回合充当传话筒。
- **跳过 `vision-a` / 单窗直跑的条件（纯文字改词）**：本轮无新图输入、仅做纯文字提示词微调、分区增量补丁（`prompt_patch_assembler.py`）或拼写/零数字门禁修复时，**不开 `vision-a`**；若当前主窗已是目标推理模型且上下文干净，直接单窗完成，不再额外起 `analyst-b` 工人。

1. **协调者（主对话窗口）**：
   - 先调用 `swarm(action="models")` 确认当前可用的强视觉模型与强写作模型确切名称。
   - 负责与用户 Grill 对齐需求、派发清晰的任务简报（Brief）、验收两阶段产物并向用户交付最终结果。
2. **工人 A — 识图质检员（`vision-a`，默认强视觉模型，如 `gemini-4-hydrogen-high`）**：
   - **模式 A**：精读用户上传的草图/顶刊参考图，拆解空间构图、视觉层次与具体缺陷（定位到局部区域），输出结构化视觉诊断报告。
   - **模式 B**：编写/运行 Python 脚本从满意底图精准裁剪独立元件 PNG + 总览拼图 `overview.png`，并在每轮迭代后对生成图执行「Illustrator 临摹友好度」5 项质检找茬。
3. **工人 B — 分析写作员（`analyst-b`，默认强推理写作模型 `gemini-4-neon-high`，备选 `claude-opus-5-5-high`）**：
   - 接收 `vision-a` 的诊断报告、历史约束与工作区规则/论文证据。
   - 撰写或迭代结构化生图提示词文档（含主提示词、负向提示词、变体、后处理/临摹参数及附录对照表），落盘至当前工作区 `output/` 对应目录；`v2+` 迭代优先配合 `<skills_dir>\fig-design-workflow\scripts\prompt_patch_assembler.py`（`--mode inspect / assemble / check`）输出轻量 `patch.json` 保真拼接并完成 0 Token 零数字/零符号/3D 黑名单与目标期刊拼写硬门禁后再回报协调者。
4. **收尾与降级**：
   - 同一任务多轮迭代时复用已有的 `vision-a` 与 `analyst-b`，不必重复销毁重建；整轮任务彻底结束后按规范结束工人。
   - **无 Swarm 环境兼容（IDE Agent / Hermes 等）或用户指定「不用 swarm」**：自动降级为单窗两阶段顺序执行（先输出视觉诊断报告，再基于诊断撰写提示词），严禁在长对话中途原地切换模型导致缓存失效。
5. **Claude 推理工人防误拦截与分块写盘规范（肿瘤/放疗等生物医学场景）**：
   - **简报与摘要去风险化**：派发给 `analyst-b`（尤其是 Claude Opus 系列）的简报与素材摘要须采用平和的学术协作口吻，避免角色覆盖/对抗式指令词（如「请扮演」「严禁」「违反即不合格」）、破坏性隐喻（如 `kill`、`attacking`、`战场/作战室`）、个人本地用户名路径及当前图用不到的病原体/极端词；尽量只传提炼后的安全证据摘要，不必把整篇未筛选原稿直接喂给写手。
   - **长文档分块写盘**：输出包含多套英文提示词与附录表的长文档时，要求工人用 `write_file`（§1–2）+ 多次 `write_file(Append=true)`（逐节追加）分 3–4 块落盘，避免单次超长输出被流式过滤器截断。
6. **提示词与图片归档同步（交付硬门禁）**：
   - 每次产出新版本提示词 `.md` 或收到新一轮生成图（含对话上传图与 Google Flow 导出图）后，**必须**按 `fig-obsidian-sync` 规范同步更新 `scripts/prompt_registry.json` 并执行 `python scripts/sync_prompt_obsidian.py --scan`，将新版提示词、实测图片与视觉审计强制归档至独立配图仓库 `<figures_obsidian_vault>`（严禁写入个人档案库 `<personal_obsidian_vault>`），同时刷新浏览器并排对照页（`output/prompt_gallery.html`），确保**原图片与卡片顶部手写修改区零覆盖**。
