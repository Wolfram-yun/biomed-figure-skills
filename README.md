# biomed-figure-skills

[English](#english) | [简体中文](#简体中文)

---

<a id="english"></a>
## English

An end-to-end AI agent skill suite for **biomedical mechanism illustration**: from structured prompt design and incremental zone patching to Google Flow batch dispatching, Obsidian visual gallery archiving, and uniform-stroke SVG/Adobe Illustrator vectorization.

> **Interactive Vector Workbench & Live Assembly Studio**: Pair this suite with [**BioFig-Studio**](https://github.com/Wolfram-yun/BioFig-Studio) ([Try Live Demo](https://wolfram-yun.github.io/BioFig-Studio/)) for 7-layer `tight_body` SVG assembly, zero-port desktop fine-tuning, live scientific QA, and `.biofig/handoff.json` Human ↔ AI pin collaboration.

### Included Skills

| Skill | Role | Core Scripts & Capabilities |
|---|---|---|
| [`fig-design-workflow`](./skills/fig-design-workflow/SKILL.md) | Mechanism figure design & QA | `prompt_patch_assembler.py` (`--mode inspect/assemble/check`), `element_cutout_utils.py`, zero-digit / zero-symbol / 3D-blacklist static gates |
| [`fig-gflow-prompt`](./skills/fig-gflow-prompt/SKILL.md) | Google Flow batch dispatcher | `gflow_batch_dispatch.py` (0-token CDP batching with 4-green-light circuit breaker & `--resume`), `build_gflow_js.py`, `open_google_flow.py` |
| [`fig-obsidian-sync`](./skills/fig-obsidian-sync/SKILL.md) | Prompt & image archive hub | `sync_prompt_obsidian.py` (MD5-deduplicated `_assets` copy, `USER_NOTES` preservation, offline side-by-side `prompt_gallery.html`) |
| [`fig-bio-vectorize`](./skills/fig-bio-vectorize/SKILL.md) | Bitmap-to-vector pipeline | `purify_4x.py`, `gen_illustrator_jsx.py`, `run_illustrator_jsx.py`, `run_vtracer_batch.py`, `to_uniform_stroke.py` (`CV=0.0%`, `1.65 pt`), `build_compare_html.py` |

### Workflow Pipeline

```text
Reference / Draft Image
  ──▶ fig-design-workflow (audit + surgical patch + static QA gate)
  ──▶ fig-obsidian-sync   (archive prompt + images to Obsidian & HTML gallery)
  ──▶ fig-gflow-prompt    (dispatch to Google Flow /edit or /collection via CDP)
  ──▶ fig-bio-vectorize   (4x purify -> Illustrator/vtracer -> 1.65 pt uniform SVG)
```

### Installation & Configuration

1. **Install Python dependencies**:
   ```bash
   pip install -r requirements.txt
   ```
2. **Mount into your AI agent**:
   - **Antigravity**: Place this repository in your plugins directory (`plugin.json` + `skills/`).
   - **Claude Code / Codex / Open-Standard Agents**: Copy the four folders under `skills/` into your agent's `skills/` directory.
3. **Optional environment variables**:
   - `PROMPT_REGISTRY_PATH`: Path to your project's `prompt_registry.json` (defaults to `./scripts/prompt_registry.json`).
4. **Optional desktop tools**:
   - **Google Chrome** (`chrome://inspect/#remote-debugging`) for `fig-gflow-prompt` CDP batching.
   - **Adobe Illustrator** (optional; falls back cleanly to offline `vtracer` via `run_vtracer_batch.py`).

---

<a id="简体中文"></a>
## 简体中文

面向**生物医学机制插图**的端到端 AI Agent 技能套件：覆盖结构化生图提示词设计与局部补丁拼装、Google Flow 桌面 Chrome 零 Token 批量投喂、Obsidian 提示词与离线看片台归档，以及 4× 拓扑纯化与原生等宽描边（`CV = 0.0%`）SVG/AI 矢量化。

> **配套可视化矢量装配工作台**：与独立旗舰仓 [**BioFig-Studio**](https://github.com/Wolfram-yun/BioFig-Studio)（[浏览器免安装在线试玩](https://wolfram-yun.github.io/BioFig-Studio/)）衔接，完成 7 图层真实胞体比例装配、零端口桌面精调、实时科研质检与 `.biofig/handoff.json` 人机批注闭环。

### 包含技能

| 技能 | 定位 | 核心脚本与能力 |
|---|---|---|
| [`fig-design-workflow`](./skills/fig-design-workflow/SKILL.md) | 机制图设计与提示词质检 | `prompt_patch_assembler.py`（分区增量拼装、跨区冲突预警与零数字/禁用词硬门禁）、`element_cutout_utils.py` |
| [`fig-gflow-prompt`](./skills/fig-gflow-prompt/SKILL.md) | Google Flow 批量投喂 | `gflow_batch_dispatch.py`（直连桌面 Chrome CDP 批量投喂、四重绿灯熔断与 `--resume` 断点续传）、`build_gflow_js.py`、`open_google_flow.py` |
| [`fig-obsidian-sync`](./skills/fig-obsidian-sync/SKILL.md) | 提示词与生图归档看板 | `sync_prompt_obsidian.py`（MD5 去重拷贝、保留 `USER_NOTES` 手写意见区、生成离线 `prompt_gallery.html` 并排看片台） |
| [`fig-bio-vectorize`](./skills/fig-bio-vectorize/SKILL.md) | 位图转等宽矢量管线 | `purify_4x.py`、`gen_illustrator_jsx.py`、`run_illustrator_jsx.py`、`run_vtracer_batch.py`、`to_uniform_stroke.py`（默认 `1.65 pt` 等宽原生描边）、`build_compare_html.py` |

### 安装与配置

1. **安装依赖**：
   ```bash
   pip install -r requirements.txt
   ```
2. **挂载至客户端**：
   - **Antigravity**：整仓置于插件目录即可通过 `plugin.json` 加载。
   - **Claude Code / Codex / 其他 Agent**：将 `skills/` 下的 4 个目录放入对应客户端技能目录即可使用。
3. **环境变量（按需）**：
   - `PROMPT_REGISTRY_PATH`：指定项目的 `prompt_registry.json` 路径（未设置时默认读取当前工作目录 `./scripts/prompt_registry.json`）。

## License

[MIT License](./LICENSE)
