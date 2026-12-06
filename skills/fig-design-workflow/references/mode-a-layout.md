# 模式 A：机制图整图骨架审计与提示词迭代（Mode A）

> 适用场景：从零构思生物医学机制图、把论文段落转化为构图方案、对照顶刊参考图优化组织/血管规划、对已生成的草图做科学性审查与局部迭代、从「无字底图」推进到「带字参考版」。

---

## 一、 阶段 0：工作区上下文与参考图侦察

开始设计前，先完成三项轻量化事实核查（不拿事实问题反复问用户）：
1. **项目规则与期刊口径**：检查工作区是否存在 `FIG_RULES.md`、`CELL_STYLEBOOK.md`（或 `output/*/FIG_RULES.md`、`output/*/CELL_STYLEBOOK.md`）、`HANDOVER*.md`。确认目标期刊语言规范（如 *Nature* 系列用英式英文：`tumour`, `polarisation`, `signalling`, `antitumour`, `protumour`；小鼠基因斜体等）、定稿色卡与细胞母版表。
2. **论文正文锚点**：定位当前图对应的论文章节/段落，抽出必须体现的**核心因果链、空间分区、代表标志物及争议/边界条件**。
3. **高分参考图对标**：若用户提供了顶刊图集（如 *Nat Rev Immunol*、*Nat Immunol*、*Immunity*），先提炼其**组织切面画法、血管走向、细胞密度与留白节奏**，杜绝「粗糙拼贴、无空间规划」。

---

## 二、 阶段 1：先 Grill，定科学骨架（不动笔写长提示词之前）

用日常语言 + 简明比喻向用户汇报诊断，并针对**尚未敲定的科学/视觉权衡**发起 Grill（每次附 `(Recommended)` 选项）：
- **空间与组织切面规划**：是否需要清晰的解剖/微环境分区（例如：TLS 边缘带 + 高内皮微静脉 HEV + 肿瘤核心切面 + 基质成纤维细胞与胶原网）？
- **科学逻辑防踩坑审计**：
  - **独立维度必须错开颜色与坐标轴**：例如「起源（胚胎驻留 vs 单核招募）」与「功能极化（M1/M2 或单细胞转录组轴）」不可强行画成一一对应的因果连线，除非论文有直接谱系证据。
  - **亚型与标志物的呈现方式（默认硬规则）**：当多个亚型或单细胞转录组集群（如 M2a–d、`CXCL9+`/`SPP1+` 亚群）共享细胞形态、差异主要在功能标志物或转录程序时，**默认以干净的标志物标签 / 特征槽位（labelled slots / signature badges）挂靠在连续谱上呈现**，避免为每个亚群画一颗独立细胞造成视觉拥挤与形态误导（仅在论文明确证实形态截然不同时才单画独立细胞）。
  - **线型与证据强度匹配**：已证实通路用实线箭头；假说、相关性或待验证关联强制用虚线。
- **出图版本策略**：默认先锁定**无文字底图（Text-free base map）**，待构图与细胞形态全部满意后，再生成**带字参考版（Labelled version）**或转入模式 B 拆元件。

---

## 三、 阶段 2：按「有无新图」执行 Swarm 双工或单写手迭代

在 Antigravity 中，**有草图、生成图或参考图需要视觉诊断时**启动/复用 `vision-a` + `analyst-b` 双工流水线；**若本轮为无新图的纯文字改词/补丁迭代**，直接跳过步骤 1（不开 `vision-a`），由单写手结合 `prompt_patch_assembler.py` 完成（主窗已是目标推理模型且上下文干净时直接单窗输出）：

1. **派发给 `vision-a`（强视觉模型，如 `gemini-4-hydrogen-high`）**：
   - 输入：用户上传的草图/上一轮生成图 + 顶刊参考图（如有）。
   - 任务：逐区域扫描（血管壁与穿壁方向、组织切面边界、跨 Figure 细胞色系族与大类身份是否漂移如主角与间质撞色或巨噬细胞误画成 FDC、空槽/面板数量是否遗漏、配色是否冲突），输出**带位置坐标/区域指向的缺陷清单**与**保留优点清单**（不推倒已经画好的部分；对于将在 Illustrator 矢量重建阶段统一替换的亚像素细胞轮廓细节，不必吹毛求疵卡住整图过审）。
2. **派发给 `analyst-b`（强推理写作模型，默认 `gemini-4-neon-high`，备选 `claude-opus-5-5-high`）**：
   - 输入：`vision-a` 的诊断报告 + 论文正文证据摘要 + 用户 Grill 确认的设计决策 + `FIG_RULES.md`（如有）。
   - 任务：输出结构化提示词文档（落盘至 `output/` 下对应目录），包含：
     0. **顶部元信息区（严格置于提示词代码块之外）**：若当前工作区 `scripts/prompt_registry.json` 已配好该图版的 `google_flow_url` 或 `default_google_flow_url`，在文档顶部引用栏附上 `> Google Flow 生图入口：[前往本图版合集](<resolved_url>)`（勿写进英文提示词代码块，以免引入标点/字符干扰）。
     1. **设计变更说明**（本轮修了什么、保留了什么、为什么符合科学共识）。
     2. **主提示词（无字底图版，或用户指定的带字版）**：严格遵守**零数字/零色号铁律**，按「全局风格与构图 → 从左到右/从上到下的分区域描写 → 色彩与描边规范 → 文字策略」分层撰写。
     3. **负向提示词（Negative Prompt）**：排除错乱伪文字（无字版）、3D 塑料反光、过度阴影、解剖穿模、箭头混乱。
     4. **后期在 Illustrator / PPT 中的微调建议**（如果 AI 生成的某处细节仅需 10 秒手工微调，明确告知用户，不必为了 1% 的小瑕疵反复抽卡浪费时间）。
     5. **全彩防灰与自包含铁律**：
        - **无字底图版（Prompt A）与带字参考版（Prompt B）均须 100% 独立自包含**：严禁在带字版开头写“沿用无字版的构图与配色”而省略具体颜色描写，防止用户单独复制带字版到新窗口生图时丢失色彩变成黑白灰。
        - **防止去饱和词堆叠变灰**：明确声明 *vibrant yet refined full-colour editorial palette (never monochrome or greyscale)*，为每类核心细胞分配高区分度自然彩色，避免在整段中连用过多 `muted / dusty / pale / slate / grey`；负向提示词须包含 `monochrome, greyscale, desaturated grey wash`。
     6. **AI 栅格草图拓扑预算（防排版凌乱与断头箭头）**：
        - 相邻大区边界最多安排 **1–2 条主连线**（例如左→中合并为 1 根干净导引箭，中→右用对称 2 支分岔直连结局）；多套方案的差异尽量浓缩为左栏条带右侧的**极简局部微图标**，不要横跨整张图拉 3 条以上带复杂机关的平行长轨道。
        - 每条分支最多 1 处刹车闸门；关键嵌套解剖必须用显式排他句锁死位置（如 *strictly inside the blue B-cell follicle, never outside it*）。
     7. **跨 Figure 细胞「前松后紧」轻锚定防幻觉原则**：
        - 若工作区存在 `CELL_STYLEBOOK.md`，在整图 AI 提示词中**仅原样引用对应细胞大类的 3–6 词轻锚定短语**（`色彩族 + 细胞大类`），**严禁把单个细胞的波瓣数、肾形核几何、描边磅数等微观细节塞进整图提示词**（防止模型被过多约束扯散主体结构）；精确 Hex 色槽与三阶矢量替换口径一律放在文末 Illustrator 重建附录，以效果图作底模进 Illustrator 统一切母版。
   - **省额区块拼接与交付前硬安检（[scripts/prompt_patch_assembler.py](../scripts/prompt_patch_assembler.py)）**：
     - 迭代改图（`v2+`）优先执行「静态底库 + 增量区块拼接」：先跑 `python <skills_dir>\fig-design-workflow\scripts\prompt_patch_assembler.py --mode inspect --base <PROMPT_v1.md>` 看清已有章节与全部精确分区名，随后 `analyst-b` 只需输出轻量的 `patch.json`（含 `design_changes`、`surgical_patch`、按精准分区名匹配的 `zone_patches` / `replace_sections`、`negative_mode`、`appendix_additions`），由脚本自动拼回未改区块并输出 `[CROSS_ZONE_CHECK]` 邻区颜色/边界冲突提醒；
     - **保护历史防错词与双负向代码块**：既有文档含 `4.1 无字` + `4.2 带字` 双负向块或已积累图版专属防错词时，`negative_mode` 默认用 `"keep"` 或 `"append_text_free"` / `"append_labelled"`（配合 `negative_extra` 增量去重追加），避免覆盖丢失历史避坑词；若更改了 `§2 无字` 的布局或色彩，须确认 `§3 带字` 同步更新；
     - 无论是初稿还是拼接版，交付前一律跑 `python <skills_dir>\fig-design-workflow\scripts\prompt_patch_assembler.py --mode check --target <PROMPT.md>`（纯白底独立血管/器官切面素材加 `--strict-cutaway`）完成 0 阿拉伯数字、0 禁止符号、0 写实 3D 黑名单触发词、带字负向无禁字冲突与目标期刊拼写硬门禁；协调者复核附录文献表时，须逐条核查 `[N]` 文献编号未被误抄成文稿段落号 `〈N〉`。

---

## 四、 阶段 3：局部迭代与交付标准

- **手术刀式迭代（双轨交付）**：用户上传的草图若整体构图与画风已达 ~90% 水准，优先将**「图生图最小漂移定点修补提示词（Image-to-Image Surgical Patch，一律称 `the reference image`，禁写 `Image 1`/`v1`）」**放在首顺位，同时附完整自包含「纯文生图版」作备选，明确锁死已满意的区域描述。
- **带字版切换规则（完整自包含 + 无数字占位 + 1 对 1 替换表）**：当用户要求「生成带文字版本」时，必须输出**100% 独立自包含的完整全文提示词**（完整保留与无字底图一致的构图、细胞形态与全彩配色描写，严禁写成“沿用上版构图与配色”的省略版以防单发变灰），并遵守三条硬规程：
  1. **主提示词与图生图加字提示词仍守零数字/零符号铁律**：含数字或上标的学术术语（如 `M1-like`、`1 Gy`、`CD38ʰⁱ`、`CD8⁺`）在生图阶段统一改写为简洁可读的**无数字期刊语言占位词**（如 `Activated TAM`、`Lower-dose window`），每锚点 `≤ 2` 短行、禁气泡框与粗黑字盒。
  2. **带字版 Negative Prompt 切换**：**移除**独立的 `text, letters, words, labels` 禁令，改定向封杀 `misspelled words, garbled letters, duplicated labels, overlapping text, speech bubbles covering diagrams, heavy dark label boxes, random numbers, stray digits`。
  3. **必附「占位词 → 终稿术语替换对照表」**：在文档末尾列出 1 对 1 精确替换清单（含精确剂量、分子原生上标与已校对文献号），供 Illustrator 排终稿直接照抄。
- **向模式 B 衔接**：一旦某张整图（或某个 Panel）的画风与细胞造型获得用户认可，提示用户可直接进入**模式 B**，把底图里的细胞一键拆解为 Illustrator 可临摹的干净元件集合表。
- **强制仓库记录收口**：每次交付新提示词或审核完新出图后，必须将本轮图片与提示词写入 `scripts/prompt_registry.json` 并运行 `python scripts/sync_prompt_obsidian.py --scan` 更新 `Figures-Manuscript` 仓库与 `output/prompt_gallery.html`。
- **Google Flow 生图自动双路投喂收口**：完成上述自检与入库后，默认调用 **`fig-gflow-prompt`**（[dispatch-sop.md](../../fig-gflow-prompt/references/dispatch-sop.md)）按台账模式分流投喂：
  - 若本轮首选块为**修改版 / 图生图定点修补（`edit`）**，自动递送至对应底图的 `/edit/<media_id>` 编辑页直接在原图基础上修改（若在既有 Google Flow 成品上继续迭代，应在 `prompt_registry.json` 的 `input_images` 或说明里保留其 `/edit/<media_id>` 链接；若底图仅在本地则自动打开子合集并上传参考图）；
  - 若为**全新/独立文生图版（`generate`）**，则自动打开该图版的 `/collection/<cid>` 指定子合集并启动生成；
  - 若受登录墙/风控或调试端口未开限制，自动退回 `fig-gflow-prompt/scripts/open_google_flow.py`（`--variant edit|standalone`），复制对应提示词并直开桌面 Chrome 目标页。

---

## 五、 复杂局部改画降维策略：纯白底独立结构素材与画风统一

当整图局部改画（尤其是血管、导管、器官纵切面等复杂结构）出现**砖块描边脏乱、分支畸变或穿壁细胞黏连**时，不要在满屏复杂背景里继续硬抽，立即切换为**「纯白底独立空腔素材」**路线（出高颜值底件后，再在 Illustrator / PPT 中通过「正片叠底」或矢量重绘叠加细胞与解剖细节）：

1. **己方底图作「画风 + 几何锚点」（首选方案）**：
   - 补画需要拼进**已有机制图**的独立素材时，首选**只上传己方原图**一张作为画风与路径锚点——锁定原图的线条粗细、高明度粉彩填色及非对称走势，同时明文禁搬原图中的所有其他元素（细胞、组织背景、骨头、胚胎、肿瘤、箭头、虚线框、文字）。
   - 辅助提供一份不依赖上传图的纯文生图版作为备用。
2. **写实 3D 渲染触发词黑名单（防止「太真实、风格割裂」）**：
   - 当目标底图是轻盈、高明度的二维粉彩科研示意图（如 *Nature Reviews Immunology* 编辑风）时，**主提示词与负向提示词均严禁出现以下写实触发词**：`three-dimensional`、`bevel`、`terracotta`、`shadow`、`BioRender`、`rounded curvature`、`deepening`、`trough floor`、`cylindrical volume`（即使写在 `Avoid:` 后也可能被部分模型误当作正文吸收）。
   - 改用二维示意图词表：`clean minimalist flat-editorial two-dimensional scientific vector diagram`、`delicate thin uniform muted ink outline`、`airy high-key pastel flat fills`（限定 `two or three flat tones`）、`simple schematic cutaway with no modelling, no dark areas and no fleshy rendering`。
3. **纵切分叉血管/管道防翻车三件套**：
   - **入口过渡**：闭合管口向纵切开口过渡必须用**流畅大弧度 S 形斜切线**，明文禁止硬竖缝（纸筒拼接感）。
   - **切缘简化**：切缘只画**单薄简洁的连续单层浅色切面带**，不在 AI 栅格阶段强塞密密麻麻的黑框细胞砖块与双层动脉厚壁（内皮砖块、HEV 矮立方细胞、基底膜和周细胞留到矢量阶段补画，或只给极淡同色系微起伏可选开关）。
   - **分支几何**：显式写清**非对称走向比例**（防止画成对称音叉），并强制声明**所有分支从分叉口起持续保持纵切敞开**（显式封杀分支重新闭合为实心管，或末端敞口成碗/勺）。

---

## 六、 AI 生物机制图高频视觉/科学雷区自检清单（`vision-a` 与 `analyst-b` 共用）

1. **反证面 / 修饰条件区必须画清因果链**：当反证带或例外区引入修饰条件（如免疫缺陷、单药治疗、受体阻断）时，不可只在框外孤立放置一个条件图标，必须在框内显式画出**「条件门 → 目标细胞状态/数量变化（如调节型巨噬细胞扩增）→ 下游结局」**的完整因果序列。
2. **邻近异类细胞严禁与核心主角同色（防错标）**：若核心主角（如孔雀青调节型巨噬细胞）旁存在其他细胞（如炎症间质成纤维细胞），须显式锁定后者为**中性浅灰等隔离色**，防止模型把主角标签错贴到邻近细胞上。
3. **无生发中心（`GC⁻`）滤泡防双环**：仅写 `no germinal centre` 不够，须同时声明**「单一均匀纯平单色填充 + 严格唯一一条外轮廓线，零内圈/零深浅双环/零月牙」**，并在 Negative Prompt 中同步封杀 `inner circle, double boundary, two-tone follicle`。
4. **箭头防反向、防跨栏穿刺、防贴边框 & 单中枢防复制**：
   - 并行伴随虚线须显式锁定**箭头朝向**（如 `pointing strictly rightward`）与**终止边界**（`terminate at the left margin`），并在相邻列间明文保留**宽阔纯白隔离通道**。
   - 下方/内源虚线起点须与下方面板边框保留**宽阔空白缓冲带**，严禁从相邻面板框线长出。
   - 表达「双细胞共分泌」或「单中枢分出多臂」时，显式锁定**全图仅此一枚中心活化细胞**并写明平行共分泌箭头，禁止模型派生重复第二枚主细胞或串联误画 `A → B → C`。
5. **局部对比小插框严守等大细胞 footprint**：在角落小插框表现被豁免的淋巴岛/细胞团时，须明文要求**数枚正常尺寸的小圆细胞簇**并封杀 `oversized giant sphere`，防止模型用 1 颗 3 倍大的巨球替代细胞团。
