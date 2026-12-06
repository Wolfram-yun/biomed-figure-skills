r"""Portable sync engine: prompt_registry.json -> Obsidian Figures-Manuscript vault & prompt_gallery.html.

Features:
- Accepts --registry <path> (works across any manuscript/figure project, not tied to one workspace).
- Safe copy (MD5-checked) of all referenced images into Obsidian _assets/ (sources remain read-only).
- Preserves user-edited YAML `google_flow_url` / `status` and everything inside <!-- USER_NOTES_START --> ... <!-- USER_NOTES_END -->.
- Optional `--scan`: discovers new prompt .md files under project output_dir and new Google Flow images in _assets/inbox/<fig_id>/.
- Generates offline `prompt_gallery.html` side-by-side viewer with 1-click prompt copy.

Pure Python standard library only.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.parse

sys.stdout.reconfigure(encoding="utf-8")

IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def resolve_default_registry():
    cwd_reg = os.path.join(os.getcwd(), "scripts", "prompt_registry.json")
    if os.path.isfile(cwd_reg):
        return cwd_reg
    return os.environ.get("PROMPT_REGISTRY_PATH", cwd_reg)


def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_if_needed(src, dst):
    if not os.path.isfile(src):
        return False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isfile(dst) and md5_file(src) == md5_file(dst):
        return False
    shutil.copy2(src, dst)
    return True


def extract_fenced_blocks(md_text, min_len=100):
    lines = md_text.splitlines()
    blocks = []
    heading = "主提示词"
    in_block = False
    buf = []
    block_lang = "text"

    for line in lines:
        if not in_block:
            m_h = re.match(r"^(#{1,4})\s+(.+?)\s*$", line)
            if m_h:
                heading = m_h.group(2).strip()
                continue
            m_open = re.match(r"^```([a-zA-Z0-9_-]*)\s*$", line.strip())
            if m_open:
                in_block = True
                block_lang = m_open.group(1) or "text"
                buf = []
                continue
        else:
            if line.strip() == "```":
                in_block = False
                content = "\n".join(buf).strip("\n")
                is_neg = any(k in heading.lower() for k in ("negative", "负向", "avoid", "黑名单"))
                if len(content) >= min_len or (is_neg and len(content) >= 40):
                    blocks.append({
                        "title": heading,
                        "lang": block_lang,
                        "content": content,
                    })
                buf = []
            else:
                buf.append(line)
    return blocks


def format_callout_codeblock(title, lang, content):
    """Wrap a fenced code block inside an Obsidian collapsible callout cleanly."""
    out = [f"> [!quote]- 展开提示词：{title}（点代码块右上角一键复制）", f"> ```{lang or 'text'}"]
    for ln in content.splitlines():
        out.append("> " + ln if ln else ">")
    out.append("> ```")
    return "\n".join(out)


def resolve_figure_gflow_url(fig, registry):
    return (fig.get("google_flow_url") or registry.get("default_google_flow_url") or "").strip()


_GALLERY_STANDALONE_HINTS = (
    "standalone",
    "text-to-image",
    "from scratch",
    "独立文生图",
    "纯文生图",
    "全新带字重绘",
    "全新重绘",
    "自包含全新",
)
_GALLERY_EDIT_HINTS = (
    "image-to-image",
    "img2img",
    "surgical patch",
    "patch",
    "revision",
    "recolour",
    "style anchor",
    "定点修补",
    "局部修补",
    "图生图",
    "附带原图",
    "附带",
    "修改版",
    "改画",
    "锚点",
)
_GALLERY_EDIT_CONTENT_HINTS = (
    "of the reference image",
    "on the reference image",
    "the reference image",
    "provided reference image",
    "attached image",
    "minimal-drift",
    "surgical revision",
)
_GALLERY_NEG_HINTS = ("negative", "负向", "avoid", "黑名单")
_GALLERY_EDIT_URL_RE = re.compile(r"https://flow\.google\.com/project/[^\s)\"']+/edit/[0-9a-fA-F-]+")


def classify_prompt_block_kind(title, content):
    t_low = (title or "").lower()
    if any(k in t_low for k in _GALLERY_NEG_HINTS):
        return "negative"
    if any(k in t_low for k in _GALLERY_STANDALONE_HINTS):
        return "generate"
    c_head = (content or "")[:350].lower()
    if any(k in t_low for k in _GALLERY_EDIT_HINTS) or any(k in c_head for k in _GALLERY_EDIT_CONTENT_HINTS):
        return "edit"
    return "generate"


def _extract_img_edit_url(im):
    for k in ("edit_url", "google_flow_edit_url", "target_edit_url", "base_edit_url"):
        val = (im.get(k) or "").strip()
        if val and "/edit/" in val:
            return val
    m = _GALLERY_EDIT_URL_RE.search(im.get("caption") or "")
    return m.group(0) if m else ""


def resolve_gallery_block_route(fig, it, block, sub_collection_url):
    kind = classify_prompt_block_kind(block.get("title"), block.get("content"))
    if kind == "negative":
        return {"kind": "negative", "flow_route": "none", "flow_url": "", "flow_label": ""}
    if kind == "generate":
        return {
            "kind": "generate",
            "flow_route": "collection",
            "flow_url": sub_collection_url,
            "flow_label": "复制并去子合集生成",
        }

    # Edit block: try explicit target_edit_url on iteration or edit_url on input_images
    for k in ("target_edit_url", "base_edit_url"):
        val = (it.get(k) or "").strip()
        if val and "/edit/" in val:
            return {
                "kind": "edit",
                "flow_route": "edit_page",
                "flow_url": val,
                "flow_label": "复制并去该图修改",
            }
    for im in it.get("input_images", []):
        u = _extract_img_edit_url(im)
        if u:
            return {
                "kind": "edit",
                "flow_route": "edit_page",
                "flow_url": u,
                "flow_label": "复制并去该图修改",
            }
    if it.get("input_images"):
        return {
            "kind": "edit",
            "flow_route": "upload_in_collection",
            "flow_url": sub_collection_url,
            "flow_label": "复制并去子合集(需传底图)",
        }

    # No explicit local input image pinned on this iteration: fall back to primary / latest output /edit/<id>
    prim = (fig.get("primary_image") or "").strip().lower()
    all_imgs = []
    for iter_item in fig.get("iterations", []):
        all_imgs.extend(iter_item.get("output_images", []))
        all_imgs.extend(iter_item.get("input_images", []))
    if prim:
        for im in all_imgs:
            if (im.get("asset_name") or "").lower() == prim:
                u = _extract_img_edit_url(im)
                if u:
                    return {
                        "kind": "edit",
                        "flow_route": "edit_page",
                        "flow_url": u,
                        "flow_label": "复制并去该图修改",
                    }
    for im in all_imgs:
        u = _extract_img_edit_url(im)
        if u:
            return {
                "kind": "edit",
                "flow_route": "edit_page",
                "flow_url": u,
                "flow_label": "复制并去该图修改",
            }
    return {
        "kind": "edit",
        "flow_route": "upload_in_collection",
        "flow_url": sub_collection_url,
        "flow_label": "复制并去子合集(需传底图)",
    }


def read_existing_user_state(note_path, default_status, default_gflow, project_root_url="", sync_urls=False):
    """Preserve user-edited google_flow_url, status, and USER_NOTES block across sync runs."""
    if not os.path.isfile(note_path):
        return default_status, default_gflow, None

    with open(note_path, "r", encoding="utf-8", errors="replace") as f:
        txt = f.read()

    status = default_status
    gflow = default_gflow
    m_fm = re.match(r"^---\n(.*?)\n---\n", txt, re.S)
    if m_fm:
        fm = m_fm.group(1)
        m_st = re.search(r"^status:\s*(.+)$", fm, re.M)
        if m_st:
            val = m_st.group(1).strip().strip('"').strip("'")
            if val:
                status = val
        m_gf = re.search(r"^google_flow_url:\s*(.*)$", fm, re.M)
        if m_gf:
            val = m_gf.group(1).strip().strip('"').strip("'")
            if val:
                root_norm = (project_root_url or "").strip().rstrip("/")
                if sync_urls and default_gflow:
                    gflow = default_gflow
                elif (
                    root_norm
                    and val.rstrip("/") == root_norm
                    and default_gflow
                    and default_gflow.strip().rstrip("/") != root_norm
                ):
                    gflow = default_gflow
                else:
                    gflow = val

    m_notes = re.search(
        r"<!-- USER_NOTES_START -->\n?(.*?)\n?<!-- USER_NOTES_END -->",
        txt,
        re.S,
    )
    user_notes = m_notes.group(1) if m_notes else None
    return status, gflow, user_notes


def scan_new_assets(registry, registry_path, vault_root, output_dir):
    """Discover new prompt .md files under output_dir and new Google Flow images in _assets/inbox/."""
    proj_dir = os.path.join(vault_root, registry["obsidian_project_folder"])
    assets_dir = os.path.join(proj_dir, "_assets")
    inbox_root = os.path.join(assets_dir, "inbox")

    known_md5s = set()
    for fig in registry["figures"]:
        for g in fig.get("google_flow_inbox_images", []):
            if g.get("md5"):
                known_md5s.add(g["md5"])

    fig_by_id = {f["id"]: f for f in registry["figures"]}
    new_inbox_count = 0
    if os.path.isdir(inbox_root):
        for sub in sorted(os.listdir(inbox_root)):
            sub_dir = os.path.join(inbox_root, sub)
            if not os.path.isdir(sub_dir):
                continue
            target_fig = fig_by_id.get(sub)
            if not target_fig:
                for fid, fobj in fig_by_id.items():
                    if sub.lower().startswith(fid.split("_")[0].lower()):
                        target_fig = fobj
                        break
            if not target_fig and registry["figures"]:
                target_fig = fig_by_id[registry["figures"][0]["id"]]
            if not target_fig:
                continue
            for fn in sorted(os.listdir(sub_dir)):
                if not fn.lower().endswith(IMG_EXTS):
                    continue
                src = os.path.join(sub_dir, fn)
                h = md5_file(src)
                if h in known_md5s:
                    continue
                ext = os.path.splitext(fn)[1].lower()
                date_tag = datetime.datetime.fromtimestamp(os.path.getmtime(src)).strftime("%Y%m%d")
                asset_name = f"{target_fig['id']}_gflow_{date_tag}_{h[:8]}{ext}"
                dst = os.path.join(assets_dir, asset_name)
                copy_if_needed(src, dst)
                target_fig.setdefault("google_flow_inbox_images", []).append({
                    "source_path": src,
                    "asset_name": asset_name,
                    "role": "google_flow_inbox",
                    "caption": f"Google Flow 收件箱入库（原文件名 `{fn}`，入库时间 {date_tag}）",
                    "md5": h,
                })
                known_md5s.add(h)
                new_inbox_count += 1

    registered_files = set()
    for fig in registry["figures"]:
        for it in fig["iterations"]:
            for p in it.get("prompt_files", []):
                registered_files.add(os.path.normcase(os.path.abspath(p)))

    new_prompt_count = 0
    if output_dir and os.path.isdir(output_dir):
        for dp, _, fns in os.walk(output_dir):
            rel = os.path.relpath(dp, output_dir)
            if any(seg.startswith("_tmp") or seg == "structure_1101" for seg in rel.split(os.sep)):
                continue
            for fn in sorted(fns):
                low = fn.lower()
                if not low.endswith(".md"):
                    continue
                if "handoff" in low:
                    continue
                if "prompt" not in low and "提示词" not in fn:
                    continue
                full_p = os.path.abspath(os.path.join(dp, fn))
                if os.path.normcase(full_p) in registered_files:
                    continue
                matched = None
                for fig in registry["figures"]:
                    pdir = fig.get("prompt_dir", "")
                    if pdir and os.path.normcase(full_p).startswith(os.path.normcase(os.path.abspath(pdir))):
                        matched = fig
                        break
                if not matched:
                    for fig in registry["figures"]:
                        toks = [t.lower() for t in fig["id"].split("_") if len(t) >= 3]
                        if any(t in low for t in toks):
                            matched = fig
                            break
                if matched:
                    mtime = datetime.datetime.fromtimestamp(os.path.getmtime(full_p)).strftime("%Y-%m-%d")
                    matched["iterations"].insert(0, {
                        "version": f"自动发现新版本：{fn}",
                        "date": mtime,
                        "prompt_files": [full_p],
                        "input_images": [],
                        "output_images": [],
                        "audit_summary": f"通过 `--scan` 自动从 `{dp}` 发现并挂载的新提示词文档。",
                        "inline_prompts": [],
                    })
                    registered_files.add(os.path.normcase(full_p))
                    new_prompt_count += 1

    if new_inbox_count or new_prompt_count:
        with open(registry_path, "w", encoding="utf-8") as f:
            json.dump(registry, f, ensure_ascii=False, indent=2)
    print(f"Scan complete: +{new_inbox_count} Google Flow inbox images, +{new_prompt_count} new prompt files")


def ensure_inbox_structure(inbox_root, figures, registry_path):
    os.makedirs(inbox_root, exist_ok=True)
    for fig in figures:
        os.makedirs(os.path.join(inbox_root, fig["id"]), exist_ok=True)
    os.makedirs(os.path.join(inbox_root, "99_Unsorted"), exist_ok=True)
    readme_p = os.path.join(inbox_root, "README_GoogleFlow入库说明.md")
    lines = [
        "# Google Flow 新图自动入库收件箱",
        "",
        "把从 **Google Flow** 下载的新生图（`.png` / `.jpg` / `.webp`）直接丢进下面对应的图版文件夹，然后运行一次：",
        "",
        "```powershell",
        f"python \"{os.path.abspath(__file__)}\" --registry \"{os.path.abspath(registry_path)}\" --scan",
        "```",
        "",
        "脚本会自动安全复制并按标准命名归档到 `_assets\\`、自动挂进对应 Obsidian 图版卡片，同时刷新浏览器并排看片台（**绝不覆盖你在卡片顶部写的修改要求**）。",
        "",
        "文件夹对应关系：",
    ]
    for fig in figures:
        lines.append(f"- `{fig['id']}\\` → {fig['title']}")
    with open(readme_p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def yaml_quote(s):
    s = str(s or "").replace('"', '\\"')
    return f'"{s}"'


def collect_figure_blocks(fig):
    enriched_iters = []
    for it in fig["iterations"]:
        blocks = []
        for p in it.get("prompt_files", []):
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    txt = f.read()
                parsed = extract_fenced_blocks(txt, min_len=100)
                fname = os.path.basename(p)
                for b in parsed:
                    blocks.append({
                        "source_file": fname,
                        "source_path": p,
                        "title": f"{fname} · {b['title']}",
                        "lang": b["lang"],
                        "content": b["content"],
                    })
        for ib in it.get("inline_prompts", []):
            blocks.append({
                "source_file": "conversation_transcript",
                "source_path": "",
                "title": ib["title"],
                "lang": ib.get("lang", "text"),
                "content": ib["content"],
            })
        enriched_iters.append({
            **it,
            "extracted_blocks": blocks,
        })
    return enriched_iters


def render_figure_note(fig, enriched_iters, note_path, assets_dir, html_gallery_uri, default_gflow="", project_root_url="", sync_urls=False):
    status, gflow_url, existing_notes = read_existing_user_state(
        note_path, fig["status"], default_gflow, project_root_url=project_root_url, sync_urls=sync_urls
    )
    today = datetime.datetime.now().strftime("%Y-%m-%d")

    default_notes = (
        f"- **Google Flow 工程/图片备注**：（可在此贴链接，或直接 `Ctrl+V` 把 Google Flow 截图粘贴到这里，或丢进 `_assets/inbox/{fig['id']}/`）\n"
        "- **满意且必须锁死的部分**：\n"
        "- **下一轮想修改的具体点**："
    )
    notes_body = existing_notes if existing_notes is not None else default_notes

    gflow_line = (
        f"> Google Flow 生图入口：[🎨 打开本图版 Google Flow]({gflow_url})（`{gflow_url}`）"
        if gflow_url
        else "> Google Flow 生图入口：（未填写，可在顶部属性 `google_flow_url` 或下方批注区贴入）"
    )

    lines = [
        "---",
        f"figure_id: {fig['id']}",
        f"status: {yaml_quote(status)}",
        f"latest_version: {yaml_quote(fig['latest_version'])}",
        "target_journal: Nature Immunology",
        f"google_flow_url: {yaml_quote(gflow_url)}",
        f"source_conversations: [{', '.join(fig['source_conversations'])}]",
        f"prompt_dir: {yaml_quote(fig['prompt_dir'])}",
        f"updated: {today}",
        f"tags: [{', '.join(fig['tags'])}]",
        "---",
        "",
        f"# {fig['title']}",
        "",
        f"> 返回 [[00 配图提示词总控台]] ｜ [🖼️ 在浏览器打开并排看片台]({html_gallery_uri}) ｜ 归属：{fig['figure_slot']} ｜ 正文锚点：{fig['manuscript_anchor']}",
        f"> 提示词源目录：`{fig['prompt_dir']}` ｜ 来源对话：`{', '.join(c[:8] for c in fig['source_conversations'])}`",
        gflow_line,
        "",
        "## 📝 下次修改要求（手写区 · 同步脚本永不覆盖）",
        "<!-- USER_NOTES_START -->",
        notes_body,
        "<!-- USER_NOTES_END -->",
        "",
        "## 🖼️ 当前关键参考 / 实测图",
    ]

    primary = fig.get("primary_image", "")
    shown = set()
    if primary and os.path.isfile(os.path.join(assets_dir, primary)):
        lines.append(f"![[{primary}|750]]")
        shown.add(primary)

    for gim in fig.get("google_flow_inbox_images", []):
        an = gim["asset_name"]
        if an not in shown and os.path.isfile(os.path.join(assets_dir, an)):
            lines.append("")
            lines.append(f"- **Google Flow 新入库**：{gim['caption']}")
            lines.append(f"![[{an}|750]]")
            shown.add(an)

    lines.append("")
    lines.append("## 🔄 迭代链（最新在前，含图片与完整提示词）")

    for it in enriched_iters:
        lines.append("")
        lines.append(f"### {it['version']}（{it['date']}）")
        if it.get("prompt_files"):
            p_links = "、".join(f"`{os.path.basename(p)}`" for p in it["prompt_files"])
            lines.append(f"- **提示词文档**：{p_links}")
        if it.get("extra_docs"):
            e_links = "、".join(f"`{os.path.basename(p)}`" for p in it["extra_docs"])
            lines.append(f"- **配套审计/规格**：{e_links}")
        lines.append(f"- **本轮改了什么 / 诊断要点**：{it['audit_summary']}")

        if it.get("input_images"):
            lines.append("")
            lines.append("#### 输入参考 / 审计底图")
            for im in it["input_images"]:
                lines.append(f"- `{im['role']}`：{im['caption']}")
                lines.append(f"  ![[{im['asset_name']}|650]]")

        if it.get("output_images"):
            lines.append("")
            lines.append("#### 本轮实际出图")
            for im in it["output_images"]:
                lines.append(f"- `{im['role']}`：{im['caption']}")
                lines.append(f"  ![[{im['asset_name']}|650]]")

        if it.get("extracted_blocks"):
            lines.append("")
            lines.append("#### 完整提示词与诊断原文")
            for b in it["extracted_blocks"]:
                lines.append(format_callout_codeblock(b["title"], b["lang"], b["content"]))
                lines.append("")

    with open(note_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip() + "\n")

    return status, gflow_url


def render_dashboards(registry, registry_path, vault_root, proj_dir, summary_rows, html_gallery_uri, output_dir):
    today = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    proj_name = registry.get("project", registry["obsidian_project_folder"])
    proj_folder = registry["obsidian_project_folder"]

    dash_path = os.path.join(proj_dir, "00 配图提示词总控台.md")
    dash_lines = [
        "---",
        f"tags: [MOC, {proj_folder}, 提示词总控台]",
        f"updated: {today[:10]}",
        "---",
        "",
        f"# {proj_name} · 配图提示词与出图总控台",
        "",
        f"> 返回 [[00 仓库总索引]] ｜ [🖼️ 在浏览器打开并排看片台]({html_gallery_uri}) ｜ 更新时间：{today} ｜ 工作区源码：`{output_dir}`",
        f"> **专库说明**：本库（`{vault_root}`）专门记录科研配图、提示词迭代与改图批注，与个人档案库完全隔离。",
        "",
        f"## 一、全部 {len(summary_rows)} 大图版总览",
        "",
        "| # | 图版卡片（点击进入） | 最新提示词版本 | 归档图片数 | 当前状态 | Google Flow |",
        "|---|---|---|---|---|---|",
    ]
    for idx, row in enumerate(summary_rows, 1):
        gf = f"[打开]({row['gflow']})" if row["gflow"] else "待贴链接"
        note_stem = os.path.splitext(row["note_filename"])[0]
        dash_lines.append(
            f"| {idx:02d} | [[{note_stem}|{row['title']}]] | {row['latest_version']} | {row['img_count']} | {row['status']} | {gf} |"
        )

    dash_lines.extend([
        "",
        "## 二、怎么用这个工作台“看着图提修改要求”",
        "",
        "1. **看图写要求**：点进上面任一张卡片，顶部就是你的手写区 **`📝 下次修改要求`**（`<!-- USER_NOTES_START -->` 之间）。看完图直接在这里写「保留什么 / 改什么」，同步脚本**永远不会覆盖**你的批注。",
        "2. **下一轮让 AI 直接读**：回到 Antigravity 对话时，直接说：**「读取我 Obsidian `Figures-Manuscript` 里的对应卡片，按我在『下次修改要求』里写的意见出新版提示词」**，AI 会通过 `obsidian-figures` MCP 直读整张卡片。",
        "3. **衔接 Google Flow 的三种用法**：",
        "   - **精选收藏自动拉取**：在 Google Flow 里给喜欢的图点收藏（★/♥），在对话里说「同步 Google Flow 收藏」，AI 会按提示词指纹精准匹配入库（绝不拉废片）。",
        "   - **云端直达链接**：每张卡片顶部的 `google_flow_url` 字段留作工程直达链接。",
        "   - **本地收件箱归档**：下载新图丢进 `_assets/inbox/<对应图版文件夹>/` 再跑一次同步脚本即可零额度入库。",
        "4. **一键刷新同步命令**：",
        "```powershell",
        f"python \"{os.path.abspath(__file__)}\" --registry \"{os.path.abspath(registry_path)}\" --scan",
        "```",
        f"5. **浏览器并排看片台**：双击 `{registry['html_gallery_path']}` 可在 Chrome/Edge 中全屏放大、左右并排对比不同版本。",
        "",
    ])
    with open(dash_path, "w", encoding="utf-8") as f:
        f.write("\n".join(dash_lines))

    root_moc = os.path.join(vault_root, "00 仓库总索引.md")
    moc_lines = [
        "---",
        "tags: [MOC, Figures-Manuscript]",
        f"updated: {today[:10]}",
        "---",
        "",
        "# 00 仓库总索引（Figures-Manuscript）",
        "",
        f"> **专库定位**：本仓库专用于科研论文配图、生图提示词迭代、视觉质检与手稿工作台。[🖼️ 在浏览器打开并排看片台]({html_gallery_uri})。**个人档案、导师信息与通用协作规则请保持在独立个人库 `<personal_obsidian_vault>`。**",
        "",
        "## 在研项目入口",
        "",
        "| 项目 | 入口 | 说明 |",
        "|---|---|---|",
        f"| **{proj_name}** | [[{proj_folder}/00 配图提示词总控台|{proj_folder} · 配图提示词总控台]] | 收录本项目全部 {len(summary_rows)} 张图版卡片、历史出图与最新提示词 |",
        "",
        "## Google Flow 衔接工作流",
        "",
        "1. **Google Flow 负责生图/抽卡**；**本仓库负责“图 + 提示词 + 修改意见”绑定存档**。",
        "2. 喜欢的图在 Google Flow 点收藏即可；说「同步 Google Flow 收藏」或放入 `_assets/inbox/` 后运行：",
        "```powershell",
        f"python \"{os.path.abspath(__file__)}\" --registry \"{os.path.abspath(registry_path)}\" --scan",
        "```",
        "",
    ]
    with open(root_moc, "w", encoding="utf-8") as f:
        f.write("\n".join(moc_lines))


def build_html_gallery(registry, enriched_map, assets_dir, html_path, effective_gflow_map=None):
    html_dir = os.path.dirname(html_path)
    payload = []
    for fig in registry["figures"]:
        eff_url = ((effective_gflow_map or {}).get(fig["id"]) or resolve_figure_gflow_url(fig, registry)).strip()
        iters_out = []
        all_imgs = []
        seen_assets = set()

        def rel_url(asset_name):
            abs_p = os.path.join(assets_dir, asset_name)
            rel = os.path.relpath(abs_p, html_dir).replace("\\", "/")
            return urllib.parse.quote(rel, safe="/.:")

        for gim in fig.get("google_flow_inbox_images", []):
            an = gim["asset_name"]
            if an not in seen_assets and os.path.isfile(os.path.join(assets_dir, an)):
                seen_assets.add(an)
                all_imgs.append({
                    "asset": an,
                    "url": rel_url(an),
                    "role": "google_flow_inbox",
                    "caption": gim["caption"],
                    "version": "Google Flow Inbox",
                })

        for it in enriched_map[fig["id"]]:
            imgs_it = []
            for im in it.get("input_images", []) + it.get("output_images", []):
                an = im["asset_name"]
                if os.path.isfile(os.path.join(assets_dir, an)):
                    u = rel_url(an)
                    entry = {
                        "asset": an,
                        "url": u,
                        "role": im["role"],
                        "caption": im["caption"],
                        "version": it["version"],
                    }
                    imgs_it.append(entry)
                    if an not in seen_assets:
                        seen_assets.add(an)
                        all_imgs.append(entry)
            iters_out.append({
                "version": it["version"],
                "date": it["date"],
                "audit_summary": it["audit_summary"],
                "prompt_files": [os.path.basename(p) for p in it.get("prompt_files", [])],
                "images": imgs_it,
                "blocks": [
                    (lambda r: {
                        "title": b["title"],
                        "lang": b["lang"],
                        "content": b["content"],
                        "kind": r["kind"],
                        "flow_route": r["flow_route"],
                        "flow_url": r["flow_url"],
                        "flow_label": r["flow_label"],
                    })(resolve_gallery_block_route(fig, it, b, eff_url))
                    for b in it.get("extracted_blocks", [])
                ],
            })
        payload.append({
            "id": fig["id"],
            "title": fig["title"],
            "slot": fig["figure_slot"],
            "anchor": fig["manuscript_anchor"],
            "status": fig["status"],
            "latest_version": fig["latest_version"],
            "prompt_dir": fig["prompt_dir"],
            "google_flow_url": eff_url,
            "is_collection_url": "/collection/" in eff_url,
            "primary_url": rel_url(fig["primary_image"]) if fig.get("primary_image") and os.path.isfile(os.path.join(assets_dir, fig["primary_image"])) else (all_imgs[0]["url"] if all_imgs else ""),
            "all_images": all_imgs,
            "iterations": iters_out,
        })

    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    generated_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    proj_name = registry.get("project", registry["obsidian_project_folder"])

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{proj_name} · 提示词 × 出图对照台</title>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: -apple-system, "Segoe UI", "Microsoft YaHei", system-ui, sans-serif; background: #FAFAF8; color: #1F1F1D; }}
header {{ position: sticky; top: 0; z-index: 20; background: #fff; border-bottom: 1px solid #E5E5E0; padding: 14px 22px 12px; }}
.top-row {{ display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }}
h1 {{ font-size: 17px; font-weight: 600; margin: 0; }}
.sub {{ font-size: 12px; color: #6E6E66; margin: 4px 0 10px; }}
.toolbar {{ display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }}
.tabs {{ display: flex; gap: 6px; flex-wrap: wrap; }}
.tab {{ padding: 6px 11px; font-size: 12.5px; border: 1px solid #DBDBD4; border-radius: 7px; background: #fff; cursor: pointer; color: #333; }}
.tab.active {{ background: #185FA5; border-color: #185FA5; color: #fff; font-weight: 500; }}
.search {{ flex: 1 1 220px; max-width: 320px; padding: 6px 10px; font-size: 12.5px; border: 1px solid #DBDBD4; border-radius: 7px; }}
.btn {{ padding: 6px 11px; font-size: 12.5px; border: 1px solid #185FA5; border-radius: 7px; background: #EFF5FB; color: #185FA5; cursor: pointer; font-weight: 500; }}
.btn:hover {{ background: #DDEAF7; }}
main {{ padding: 18px 22px 60px; max-width: 1440px; margin: 0 auto; }}
.fig-head {{ background: #fff; border: 1px solid #E5E5E0; border-radius: 10px; padding: 14px 18px; margin-bottom: 16px; }}
.fig-head-top {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 6px; }}
.fig-head h2 {{ margin: 0; font-size: 16px; }}
.gflow-link {{ display: inline-flex; align-items: center; gap: 5px; padding: 6px 12px; font-size: 12.5px; font-weight: 500; border-radius: 7px; background: #185FA5; color: #fff; text-decoration: none; flex-shrink: 0; }}
.gflow-link:hover {{ background: #134C85; }}
.fig-meta {{ font-size: 12.5px; color: #5F5F58; line-height: 1.6; }}
.iter-card {{ background: #fff; border: 1px solid #E5E5E0; border-radius: 10px; padding: 16px 18px; margin-bottom: 18px; }}
.iter-title {{ font-size: 15px; font-weight: 600; margin: 0 0 6px; color: #185FA5; }}
.iter-summary {{ font-size: 13px; line-height: 1.6; color: #2D2D2A; margin-bottom: 12px; background: #F7F7F4; padding: 9px 12px; border-radius: 7px; border-left: 3px solid #185FA5; }}
.img-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 14px; margin-bottom: 14px; }}
.img-box {{ border: 1px solid #E5E5E0; border-radius: 8px; overflow: hidden; background: #F4F4F0; cursor: zoom-in; display: flex; flex-direction: column; }}
.img-box img {{ width: 100%; height: 210px; object-fit: contain; background: #fff; display: block; }}
.img-cap {{ padding: 8px 10px; font-size: 12px; color: #444; background: #FAFAF8; border-top: 1px solid #EAEAE4; line-height: 1.45; }}
.role-tag {{ display: inline-block; font-size: 11px; padding: 1px 6px; border-radius: 4px; background: #E6EEF8; color: #185FA5; margin-right: 6px; font-weight: 500; }}
.prompt-acc {{ border: 1px solid #E2E2DC; border-radius: 8px; margin-top: 8px; overflow: hidden; }}
.prompt-head {{ display: flex; align-items: center; justify-content: space-between; padding: 8px 12px; background: #F5F5F1; cursor: pointer; font-size: 12.5px; font-weight: 500; gap: 10px; flex-wrap: wrap; }}
.prompt-actions {{ display: flex; gap: 8px; align-items: center; flex-shrink: 0; }}
.copy-btn {{ padding: 4px 10px; font-size: 12px; border: 1px solid #185FA5; border-radius: 6px; background: #fff; color: #185FA5; cursor: pointer; flex-shrink: 0; }}
.copy-btn:hover {{ background: #185FA5; color: #fff; }}
.copy-flow-btn {{ padding: 4px 10px; font-size: 12px; border: 1px solid #185FA5; border-radius: 6px; background: #185FA5; color: #fff; cursor: pointer; flex-shrink: 0; font-weight: 500; }}
.copy-flow-btn:hover {{ background: #134C85; border-color: #134C85; }}
.prompt-body {{ display: none; margin: 0; padding: 12px; background: #FCFCFA; font-family: Consolas, "Courier New", monospace; font-size: 12px; line-height: 1.55; white-space: pre-wrap; word-break: break-word; border-top: 1px solid #E2E2DC; max-height: 460px; overflow: auto; }}
.prompt-acc.open .prompt-body {{ display: block; }}
.lightbox {{ display: none; position: fixed; inset: 0; background: rgba(18,18,16,.86); z-index: 50; align-items: center; justify-content: center; flex-direction: column; padding: 20px; }}
.lightbox.on {{ display: flex; }}
.lightbox img {{ max-width: 94vw; max-height: 82vh; background: #fff; border-radius: 6px; }}
.lightbox-cap {{ color: #eee; font-size: 13px; margin-top: 10px; max-width: 90vw; text-align: center; }}
.compare-panel {{ display: none; background: #fff; border: 1px solid #185FA5; border-radius: 10px; padding: 14px; margin-bottom: 16px; }}
.compare-panel.on {{ display: block; }}
.compare-cols {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 10px; }}
.compare-col select {{ width: 100%; padding: 6px; border: 1px solid #DBDBD4; border-radius: 6px; margin-bottom: 8px; font-size: 12.5px; }}
.compare-col img {{ width: 100%; max-height: 500px; object-fit: contain; border: 1px solid #E5E5E0; border-radius: 6px; background: #fff; }}
.toast {{ position: fixed; bottom: 22px; right: 22px; background: #1F1F1D; color: #fff; padding: 8px 14px; border-radius: 7px; font-size: 12.5px; opacity: 0; transition: opacity .2s; pointer-events: none; z-index: 60; }}
.toast.on {{ opacity: 1; }}
@media (max-width: 820px) {{ .compare-cols {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>{proj_name} · 提示词 × 出图对照台</h1>
    <span style="font-size:12px;color:#777;">生成时间：{generated_at} ｜ 对应 Obsidian 专库：<code>{registry['obsidian_vault_root']}</code></span>
  </div>
  <div class="sub">按图版浏览参考图、实测出图与完整英文提示词（支持一键复制 & 左右并排放大对比）。手写修改要求请记在 Obsidian 卡片顶部。</div>
  <div class="toolbar">
    <div class="tabs" id="tabs"></div>
    <input class="search" id="q" type="search" placeholder="筛选提示词或修改要点关键词...">
    <button class="btn" id="toggleCompare">开启并排对比</button>
  </div>
</header>
<main>
  <div class="compare-panel" id="comparePanel">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <strong style="font-size:13.5px;color:#185FA5;">并排版本对比（选任意两张图对比细节差异）</strong>
      <button class="tab" onclick="document.getElementById('comparePanel').classList.remove('on')">关闭</button>
    </div>
    <div class="compare-cols">
      <div class="compare-col"><select id="cmpL"></select><img id="imgL" alt=""></div>
      <div class="compare-col"><select id="cmpR"></select><img id="imgR" alt=""></div>
    </div>
  </div>
  <div id="content"></div>
</main>
<div class="lightbox" id="lb" onclick="this.classList.remove('on')">
  <img id="lbImg" alt="">
  <div class="lightbox-cap" id="lbCap"></div>
</div>
<div class="toast" id="toast">已复制到剪贴板</div>

<script>
const DATA = {data_json};
let activeId = DATA[0]?.id || "";
const tabsEl = document.getElementById('tabs');
const contentEl = document.getElementById('content');
const qEl = document.getElementById('q');

function toast(msg) {{
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('on');
  setTimeout(() => t.classList.remove('on'), 1500);
}}

function esc(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}

function formatCaption(cap) {{
  return esc(cap).replace(/\\[([^\\]]+)\\]\\((https?:\\/\\/[^\\s)]+)\\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()" style="color:#185FA5;text-decoration:underline;">$1</a>');
}}

function copyTextToClipboard(txt) {{
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    return navigator.clipboard.writeText(txt).catch(() => fallbackCopy(txt));
  }}
  return fallbackCopy(txt);
}}

function fallbackCopy(txt) {{
  return new Promise((resolve) => {{
    const ta = document.createElement('textarea');
    ta.value = txt;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    try {{ document.execCommand('copy'); }} catch (e) {{}}
    document.body.removeChild(ta);
    resolve();
  }});
}}

function renderTabs() {{
  tabsEl.innerHTML = DATA.map(f => `<button class="tab ${{f.id===activeId?'active':''}}" onclick="selectFig('${{f.id}}')">${{esc(f.id.replace('_',' '))}}</button>`).join('');
}}

function selectFig(id) {{
  activeId = id;
  renderTabs();
  renderMain();
  populateCompare();
}}

function populateCompare() {{
  const fig = DATA.find(f => f.id === activeId);
  if (!fig) return;
  const imgs = fig.all_images || [];
  const opts = imgs.map((im, i) => `<option value="${{esc(im.url)}}">${{i+1}}. [${{esc(im.role)}}] ${{esc(im.asset)}}</option>`).join('');
  const cmpL = document.getElementById('cmpL');
  const cmpR = document.getElementById('cmpR');
  cmpL.innerHTML = opts; cmpR.innerHTML = opts;
  if (imgs.length > 1) cmpR.selectedIndex = 1;
  const upd = () => {{
    document.getElementById('imgL').src = cmpL.value || '';
    document.getElementById('imgR').src = cmpR.value || '';
  }};
  cmpL.onchange = upd; cmpR.onchange = upd;
  upd();
}}

function copyPrompt(idxIter, idxBlk, ev) {{
  ev.stopPropagation();
  const fig = DATA.find(f => f.id === activeId);
  const txt = fig.iterations[idxIter].blocks[idxBlk].content;
  copyTextToClipboard(txt).then(() => toast('提示词已复制到剪贴板'));
}}

function copyAndOpenFlow(idxIter, idxBlk, ev) {{
  ev.stopPropagation();
  const fig = DATA.find(f => f.id === activeId);
  const blk = fig.iterations[idxIter].blocks[idxBlk];
  const txt = blk.content;
  const targetUrl = blk.flow_url || fig.google_flow_url;
  const msg = blk.flow_route === 'edit_page'
    ? '已复制修改提示词，正在打开目标图片编辑页...'
    : (blk.flow_route === 'upload_in_collection'
      ? '已复制修改提示词，正在打开子合集（请上传对应底图）...'
      : '已复制提示词，正在打开 Google Flow 子合集...');
  copyTextToClipboard(txt).then(() => {{
    toast(msg);
    if (targetUrl) {{
      window.open(targetUrl, '_blank', 'noopener');
    }}
  }});
}}

function zoomImg(url, cap) {{
  document.getElementById('lbImg').src = url;
  document.getElementById('lbCap').textContent = cap;
  document.getElementById('lb').classList.add('on');
}}

function renderMain() {{
  const fig = DATA.find(f => f.id === activeId);
  if (!fig) return;
  const kw = (qEl.value || '').trim().toLowerCase();
  const flowBadge = fig.google_flow_url
    ? `<a class="gflow-link" href="${{esc(fig.google_flow_url)}}" target="_blank" rel="noopener noreferrer">🎨 打开 Google Flow（${{fig.is_collection_url ? '本图版子合集' : '项目主页'}}）</a>`
    : '';
  let html = `
    <div class="fig-head">
      <div class="fig-head-top">
        <h2>${{esc(fig.title)}}</h2>
        ${{flowBadge}}
      </div>
      <div class="fig-meta">
        <div><strong>归属：</strong>${{esc(fig.slot)}} ｜ <strong>正文锚点：</strong>${{esc(fig.anchor)}}</div>
        <div><strong>状态：</strong>${{esc(fig.status)}} ｜ <strong>最新版本：</strong>${{esc(fig.latest_version)}}</div>
        <div><strong>提示词源目录：</strong><code>${{esc(fig.prompt_dir)}}</code></div>
      </div>
    </div>
  `;
  fig.iterations.forEach((it, ii) => {{
    const matchText = (it.version + ' ' + it.audit_summary + ' ' + it.blocks.map(b => b.title + ' ' + b.content).join(' ')).toLowerCase();
    if (kw && !matchText.includes(kw)) return;
    html += `<div class="iter-card">
      <div class="iter-title">${{esc(it.version)}} <span style="font-size:12px;font-weight:400;color:#777;">(${{esc(it.date)}})</span></div>
      <div class="iter-summary">${{esc(it.audit_summary)}}</div>`;
    if (it.images && it.images.length) {{
      html += `<div class="img-grid">` + it.images.map(im => `
        <div class="img-box" onclick="zoomImg('${{esc(im.url)}}', '${{esc(im.caption)}}')">
          <img src="${{esc(im.url)}}" alt="${{esc(im.asset)}}">
          <div class="img-cap"><span class="role-tag">${{esc(im.role)}}</span>${{formatCaption(im.caption)}}<div style="color:#888;font-size:11px;margin-top:3px;">${{esc(im.asset)}}</div></div>
        </div>
      `).join('') + `</div>`;
    }}
    if (it.blocks && it.blocks.length) {{
      html += it.blocks.map((b, bi) => `
        <div class="prompt-acc ${{bi===0 && ii===0 ? 'open' : ''}}">
          <div class="prompt-head" onclick="this.parentElement.classList.toggle('open')">
            <span>▶ ${{esc(b.title)}} <span style="color:#888;font-weight:400;">(${{b.content.length}} 字符)</span></span>
            <div class="prompt-actions">
              <button class="copy-btn" onclick="copyPrompt(${{ii}}, ${{bi}}, event)">复制全文</button>
              ${{(b.flow_url || fig.google_flow_url) && b.kind !== 'negative' ? `<button class="copy-flow-btn" onclick="copyAndOpenFlow(${{ii}}, ${{bi}}, event)">${{esc(b.flow_label || '复制并去 Google Flow')}}</button>` : ''}}
            </div>
          </div>
          <pre class="prompt-body">${{esc(b.content)}}</pre>
        </div>
      `).join('');
    }}
    html += `</div>`;
  }});
  contentEl.innerHTML = html;
}}

document.getElementById('toggleCompare').onclick = () => {{
  document.getElementById('comparePanel').classList.toggle('on');
  populateCompare();
}};
qEl.oninput = renderMain;
renderTabs();
renderMain();
populateCompare();
</script>
</body>
</html>
"""
    os.makedirs(html_dir, exist_ok=True)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_doc)


def main():
    parser = argparse.ArgumentParser(description="Sync prompt registry to Obsidian Figures-Manuscript vault & HTML gallery.")
    parser.add_argument("--registry", default=resolve_default_registry(), help="Path to prompt_registry.json")
    parser.add_argument("--scan", action="store_true", help="Scan output_dir for new prompt .md files and _assets/inbox/ for new Google Flow images.")
    parser.add_argument("--sync-urls", action="store_true", help="Force refresh google_flow_url in Obsidian notes from prompt_registry.json while preserving USER_NOTES and status.")
    args = parser.parse_args()

    registry_path = os.path.abspath(args.registry)
    with open(registry_path, "r", encoding="utf-8") as f:
        registry = json.load(f)

    vault_root = registry["obsidian_vault_root"]
    if not os.path.isdir(os.path.join(vault_root, ".obsidian")):
        raise RuntimeError(f"Expected Obsidian vault (.obsidian) not found at {vault_root}")

    html_path = registry["html_gallery_path"]
    output_dir = registry.get("output_dir") or os.path.dirname(html_path)
    html_gallery_uri = "file:///" + os.path.abspath(html_path).replace("\\", "/")

    proj_dir = os.path.join(vault_root, registry["obsidian_project_folder"])
    assets_dir = os.path.join(proj_dir, "_assets")
    inbox_root = os.path.join(assets_dir, "inbox")
    os.makedirs(proj_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)
    ensure_inbox_structure(inbox_root, registry["figures"], registry_path)

    if args.scan:
        scan_new_assets(registry, registry_path, vault_root, output_dir)

    copied_cnt = 0
    enriched_map = {}
    effective_gflow_map = {}
    summary_rows = []
    project_root_url = (registry.get("default_google_flow_url") or "").strip()

    for fig in registry["figures"]:
        fig_assets = set()
        for it in fig["iterations"]:
            for im in it.get("input_images", []) + it.get("output_images", []):
                dst = os.path.join(assets_dir, im["asset_name"])
                if copy_if_needed(im["source_path"], dst):
                    copied_cnt += 1
                if os.path.isfile(dst):
                    fig_assets.add(im["asset_name"])
        for gim in fig.get("google_flow_inbox_images", []):
            dst = os.path.join(assets_dir, gim["asset_name"])
            if os.path.isfile(dst):
                fig_assets.add(gim["asset_name"])

        enriched = collect_figure_blocks(fig)
        enriched_map[fig["id"]] = enriched

        note_path = os.path.join(proj_dir, fig["note_filename"])
        default_gflow = resolve_figure_gflow_url(fig, registry)
        status, gflow = render_figure_note(
            fig,
            enriched,
            note_path,
            assets_dir,
            html_gallery_uri,
            default_gflow=default_gflow,
            project_root_url=project_root_url,
            sync_urls=args.sync_urls,
        )
        effective_gflow_map[fig["id"]] = gflow
        summary_rows.append({
            "id": fig["id"],
            "note_filename": fig["note_filename"],
            "title": fig["title"],
            "latest_version": fig["latest_version"],
            "img_count": len(fig_assets),
            "status": status,
            "gflow": gflow,
        })

    render_dashboards(registry, registry_path, vault_root, proj_dir, summary_rows, html_gallery_uri, output_dir)
    build_html_gallery(registry, enriched_map, assets_dir, html_path, effective_gflow_map=effective_gflow_map)

    print(f"Synced {len(registry['figures'])} figure notes to {proj_dir} (newly copied images: {copied_cnt}).")
    print(f"Updated HTML gallery: {html_path}")


if __name__ == "__main__":
    main()
