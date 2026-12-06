#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Static-rule assembler, block/zone patcher & hard-rule QA checker for fig-design-workflow.

Modes:
  - inspect  : Print compact section & full zone map of an existing PROMPT_vN.md.
  - check    : Run 0-token mechanical QA on prompt code blocks (zero digits/symbols,
               3D blacklist with plural support, journal UK/US spelling, labelled neg conflict).
  - assemble : Merge compact patch.json onto --base PROMPT_vN.md (keeping untouched
               sections/zones byte-identical), safely update/append single or dual
               Negative Prompt sub-blocks, scan untouched zones for conflicts, and run QA.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NEGATIVE_BANK: Dict[str, str] = {
    "text_free": (
        "any text, letters, words, numbers, digits, labels, captions, watermark, signature, logo, "
        "monochrome, greyscale, desaturated grey wash, plastic gloss, volumetric shading, "
        "heavy dark rendering, metallic sheen, glossy highlights, photorealistic texture, gradients, "
        "airbrush shading, radial glow, heavy black outlines, speech bubbles, heavy dark label boxes, "
        "broken arrows, overlapping cells"
    ),
    "labelled": (
        "misspelled words, garbled letters, duplicated labels, overlapping text, speech bubbles "
        "covering diagrams, heavy dark label boxes, random numbers, stray digits, stray symbols, "
        "watermark, signature, logo, monochrome, greyscale, desaturated grey wash, plastic gloss, "
        "volumetric shading, heavy dark rendering, metallic sheen, glossy highlights, "
        "photorealistic texture, gradients, airbrush shading, radial glow, heavy black outlines"
    ),
}

# Tuple of (display_label, compiled_regex)
BLACKLIST_3D_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = tuple(
    (lbl, re.compile(pat, re.I))
    for lbl, pat in (
        ("three-dimensional", r"\bthree-dimensional\b"),
        ("3d", r"\b3d\b"),
        ("2.5d", r"\b2\.5d\b"),
        ("bevel(s)", r"\bbevels?\b"),
        ("shadow(s)", r"\bshadows?\b"),
        ("biorender", r"\bbiorender\b"),
        ("rounded curvature", r"\brounded\s+curvature\b"),
        ("deepening", r"\bdeepening\b"),
        ("trough floor", r"\btrough\s+floor\b"),
        ("cylindrical volume", r"\bcylindrical\s+volume\b"),
    )
)

UK_VS_US: Tuple[Tuple[str, str], ...] = (
    ("tumour", "tumor"),
    ("tumours", "tumors"),
    ("polarisation", "polarization"),
    ("polarised", "polarized"),
    ("signalling", "signaling"),
    ("antitumour", "antitumor"),
    ("protumour", "protumor"),
    ("leucocyte", "leukocyte"),
    ("leucocytes", "leukocytes"),
    ("haematopoietic", "hematopoietic"),
    ("oedema", "edema"),
    ("labelled", "labeled"),
    ("centre", "center"),
    ("fibres", "fibers"),
    ("colour", "color"),
    ("colours", "colors"),
)

# High-specificity lineage/accent colors (exclude ultra-common stage words like white/grey/slate/ivory)
FOCUS_COLOR_WORDS = (
    "teal", "peacock", "sage", "mint", "emerald", "forest", "coral", "apricot",
    "crimson", "amber", "ochre", "gold", "lavender", "violet", "purple", "blue",
    "cobalt", "navy", "cyan", "periwinkle", "cornflower", "pink", "rose", "blush",
    "magenta", "orange", "peach", "terracotta",
)

BOUNDARY_PHRASES = (
    "strictly inside", "never outside", "left margin", "rightward", "leftward",
    "only this", "no other", "buffer", "channel", "single outer", "no inner",
)

APPENDIX_KEYWORDS = ("附录", "appendix", "替换", "对照表", "json", "config", "参考文献")
NEG_KEYWORDS = ("negative", "负向", "avoid", "反向提示")
EDIT_KEYWORDS = ("image-to-image", "surgical patch", "recolour", "recolor", "修补", "修改版", "改色", "图生图")

LABELLED_NEG_CONFLICT_RE = re.compile(
    r"(?:^|,|;|\n)\s*(?:any\s+text|text|letters|words|labels|typography|captions)\s*(?=,|;|$|\n)",
    re.I,
)


def detect_spelling_mode(rules_paths: List[Path], explicit: str) -> str:
    if explicit in ("uk", "us"):
        return explicit
    uk_score = 0
    us_score = 0
    for p in rules_paths:
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8", errors="replace").lower()
        # Strip negated examples like "禁用美式拼写 tumor" / "never us english" before checking declarations
        cleaned_lines = []
        us_words_re = re.compile(r"\b(?:" + "|".join(re.escape(us_w) for _, us_w in UK_VS_US) + r")\b", re.I)
        for ln in txt.splitlines():
            if any(neg in ln for neg in ("禁用美式", "不用美式", "禁止美式", "avoid american", "never us ", "not us ")):
                ln_clean = re.sub(r"(?:美式英文|美式拼写|american\s+english|american|us\s+english)", "", ln)
                ln_clean = us_words_re.sub("", ln_clean)
                cleaned_lines.append(ln_clean)
            else:
                cleaned_lines.append(ln)
        cleaned = "\n".join(cleaned_lines)
        if any(k in cleaned for k in ("british english", "uk english", "英式英文", "英式拼写", "nature immunology", "nature reviews")):
            uk_score += 20
        if any(k in cleaned for k in ("us english", "american english", "美式英文", "美式拼写")):
            us_score += 20
        for uk_w, us_w in UK_VS_US:
            uk_score += len(re.findall(rf"\b{re.escape(uk_w)}\b", cleaned))
            us_score += len(re.findall(rf"\b{re.escape(us_w)}\b", cleaned))
    return "us" if us_score > uk_score else "uk"


def parse_sections(md_text: str) -> Tuple[str, List[Dict[str, str]]]:
    """Split Markdown into preamble (before first `## `) and ordered `## ` sections."""
    lines = md_text.splitlines()
    preamble: List[str] = []
    sections: List[Dict[str, str]] = []
    cur_title: Optional[str] = None
    cur_body: List[str] = []

    for ln in lines:
        m = re.match(r"^##\s+(.+?)\s*$", ln)
        if m:
            if cur_title is not None:
                sections.append({"title": cur_title, "body": "\n".join(cur_body).strip("\n")})
            cur_title = m.group(1).strip()
            cur_body = []
        else:
            if cur_title is None:
                preamble.append(ln)
            else:
                cur_body.append(ln)
    if cur_title is not None:
        sections.append({"title": cur_title, "body": "\n".join(cur_body).strip("\n")})
    return "\n".join(preamble).strip("\n"), sections


def rebuild_markdown(preamble: str, sections: List[Dict[str, str]]) -> str:
    parts: List[str] = []
    if preamble.strip():
        parts.append(preamble.strip())
    for sec in sections:
        parts.append(f"## {sec['title']}\n\n{sec['body'].strip()}".strip())
    return "\n\n".join(parts) + "\n"


def extract_prompt_blocks(md_text: str) -> List[Dict[str, Any]]:
    """Extract fenced code blocks (3 or 4 backticks) with heading & subheading context."""
    lines = md_text.splitlines()
    blocks: List[Dict[str, Any]] = []
    heading = "Document"
    in_block = False
    fence_ticks = "```"
    lang = "text"
    start_line = 0
    buf: List[str] = []

    for idx, ln in enumerate(lines, 1):
        if not in_block:
            mh = re.match(r"^#{1,4}\s+(.+?)\s*$", ln)
            if mh:
                heading = mh.group(1).strip()
                continue
            mo = re.match(r"^(`{3,4})([A-Za-z0-9_-]*)\s*$", ln.strip())
            if mo:
                in_block = True
                fence_ticks = mo.group(1)
                lang = (mo.group(2) or "text").lower()
                start_line = idx + 1
                buf = []
        else:
            if ln.strip() == fence_ticks:
                in_block = False
                h_low = heading.lower()
                is_appendix = lang in ("json", "yaml", "yml", "csv", "python", "bash", "powershell") or any(
                    k in h_low for k in APPENDIX_KEYWORDS
                )
                is_neg = any(k in h_low for k in NEG_KEYWORDS)
                is_edit = any(k in h_low for k in EDIT_KEYWORDS)
                is_labelled = any(k in h_low for k in ("带字", "labelled", "labeled")) and not (
                    ("无字" in h_low or "text-free" in h_low) and ("带字" in h_low or "labelled" in h_low)
                )
                blocks.append({
                    "heading": heading,
                    "lang": lang,
                    "start_line": start_line,
                    "content": "\n".join(buf),
                    "is_appendix": is_appendix,
                    "is_neg": is_neg,
                    "is_edit": is_edit,
                    "is_labelled": is_labelled,
                })
                buf = []
            else:
                buf.append(ln)
    return blocks


def _extract_zone_label(para: str, idx: int) -> str:
    head = para.splitlines()[0].strip()
    # 1. Explicit [ZONE] or **Title**
    m_br = re.match(r"^\[([^\]]+)\]", head)
    if m_br:
        return m_br.group(1).strip()[:48]
    m_bold = re.match(r"^\*\*([^*]+)\*\*", head)
    if m_bold:
        return m_bold.group(1).strip()[:48]
    # 2. ALL-CAPS architectural headers: "MAIN STAGE PART ONE — ... (...):" or "UPPER-LEFT COMPACT CONTRAST INSET (...):"
    m_caps = re.match(r"^([A-Z][A-Z0-9\s\-/]{3,60}?)(?:\s+[—–-]\s+([^(:]+))?(?:\s*\([^)]*\))?\s*(?::|—|\n|$)", head)
    if m_caps and sum(1 for c in m_caps.group(1) if c.isupper()) >= 4:
        base = m_caps.group(1).strip(" -—:")
        sub = (m_caps.group(2) or "").strip(" -—:")
        lbl = f"{base} — {sub}" if sub else base
        return lbl[:48].strip()
    # 3. Title-case prefix with colon: "Rendering style:", "Unified ColorBrewer pastel palette:", "Overall composition:"
    m_colon = re.match(r"^([A-Z][A-Za-z0-9\s\-/&]{2,46}):(?:\s|$)", head)
    if m_colon:
        return m_colon.group(1).strip()
    return f"Para_{idx}"


def split_zones(prompt_text: str) -> List[Tuple[str, str]]:
    """Split a long prompt block into (zone_label, paragraph_text) pairs."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", prompt_text.strip()) if p.strip()]
    return [(_extract_zone_label(p, i), p) for i, p in enumerate(paras, 1)]


def run_qa_check(
    md_text: str,
    spelling_mode: str,
    expected_placeholders: Optional[List[str]] = None,
    strict_cutaway: bool = False,
) -> Tuple[List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    blocks = extract_prompt_blocks(md_text)
    prompt_blocks = [b for b in blocks if not b["is_appendix"]]

    if not prompt_blocks:
        warnings.append("[WARN_NO_PROMPT_BLOCKS] 未发现围栏提示词代码块")
        return errors, warnings

    spell_bad_to_good = {us: uk for uk, us in UK_VS_US} if spelling_mode == "uk" else {uk: us for uk, us in UK_VS_US}
    spell_re = re.compile(r"\b(" + "|".join(re.escape(k) for k in spell_bad_to_good) + r")\b", re.I)

    for b in prompt_blocks:
        txt = b["content"]
        tag = f"{b['heading']} (L{b['start_line']})"

        # 1. Zero Arabic digits
        digits = re.findall(r"\b\w*\d\w*\b", txt)
        if digits:
            errors.append(f"[ERR_DIGIT] {tag}: 发现数字词 {digits[:5]}")

        # 2. Forbidden symbols (#, %, degree)
        syms = re.findall(r"[#%°]", txt)
        if syms:
            errors.append(f"[ERR_SYMBOL] {tag}: 发现禁止符号 {sorted(set(syms))}")

        # 3. 3D realistic rendering trigger blacklist (singular & plural)
        for bad_lbl, bad_rx in BLACKLIST_3D_PATTERNS:
            if bad_rx.search(txt):
                errors.append(f"[ERR_3D_BLACKLIST] {tag}: 命中写实黑名单词 '{bad_lbl}'")

        if strict_cutaway:
            if re.search(r"\bterracotta\b", txt, re.I):
                errors.append(f"[ERR_3D_BLACKLIST] {tag}: 切面素材严格模式禁止 'terracotta'")
        else:
            # Allow ColorBrewer palette compounds like 'terracotta-rose' / 'terracotta-peach'
            if re.search(r"\bterracotta\b(?![-\s]*(?:rose|peach|coral|pink|orange))", txt, re.I):
                warnings.append(f"[WARN_TERRACOTTA_CUTAWAY] {tag}: 发现独立 'terracotta'，若用于纯白底切面素材请加 --strict-cutaway 核验")

        # 4. Journal spelling check
        sp_hits = spell_re.findall(txt)
        if sp_hits:
            uniq = sorted({h.lower() for h in sp_hits})
            sugg = [f"{u}->{spell_bad_to_good[u]}" for u in uniq[:5]]
            errors.append(f"[ERR_SPELLING:{spelling_mode.upper()}] {tag}: 拼写不一致 {sugg}")

        # 5. Soft warnings on positive prompt blocks
        if not b["is_neg"]:
            desat = re.findall(r"\b(muted|dusty|pale|slate|grey|gray)\b", txt, re.I)
            has_color_anchor = bool(re.search(r"\b(full-colou?r|colorbrewer|pastel\s+editorial)\b", txt, re.I))
            if len(desat) >= 8 and not has_color_anchor:
                warnings.append(f"[WARN_DESATURATION] {tag}: 去饱和词出现 {len(desat)} 次且缺少 full-colour / ColorBrewer 锚点")
            if b["is_edit"] and not re.search(r"\bthe reference (?:image|figure|schematic|biomedical|diagram)\b", txt, re.I):
                warnings.append(f"[WARN_EDIT_ANCHOR] {tag}: 图生图修改版建议显式使用 'the reference image'")
        elif b["is_labelled"]:
            m_con = LABELLED_NEG_CONFLICT_RE.search(txt)
            if m_con:
                errors.append(f"[ERR_LABELLED_NEG_CONFLICT] {tag}: 带字版负向提示词误含独立禁字词 '{m_con.group(0).strip(' ,;')}'")

    # 6. Optional appendix sync check
    if expected_placeholders:
        _, secs = parse_sections(md_text)
        app_txt = "\n".join(s["body"] for s in secs if any(k in s["title"].lower() for k in APPENDIX_KEYWORDS))
        for term in expected_placeholders:
            if term and term not in app_txt:
                warnings.append(f"[WARN_APPENDIX_SYNC] 新增占位词 '{term}' 未在文末附录替换表中找到")

    return errors, warnings


def scan_cross_zone_conflicts(changed_texts: List[str], untouched_texts: List[Tuple[str, str]]) -> List[str]:
    joined_chg = "\n".join(changed_texts).lower()
    active_colors = [c for c in FOCUS_COLOR_WORDS if re.search(rf"\b{re.escape(c)}\b", joined_chg)]
    active_bounds = [bp for bp in BOUNDARY_PHRASES if bp in joined_chg]
    alerts: List[str] = []

    for label, utxt in untouched_texts:
        per_zone = 0
        for line in utxt.splitlines():
            llow = line.lower()
            hit_c = [c for c in active_colors if re.search(rf"\b{re.escape(c)}\b", llow)]
            hit_b = [b for b in active_bounds if b in llow]
            if hit_c or hit_b:
                tags = ",".join((hit_c + hit_b)[:3])
                alerts.append(f"  [{label}] ({tags}): {line.strip()[:120]}")
                per_zone += 1
                if len(alerts) >= 12:
                    return alerts
                if per_zone >= 2:
                    break
    return alerts


def _update_negative_section(
    sections: List[Dict[str, str]],
    neg_mode: str,
    neg_extra: str,
    neg_target: str,
    touched_titles: set,
) -> Optional[str]:
    """Safely update or append to single or dual (4.1/4.2) Negative Prompt blocks."""
    if neg_mode in ("", "keep"):
        return None

    neg_idx = None
    for idx, s in enumerate(sections):
        if any(k in s["title"].lower() for k in ("negative prompt", "负向提示词")):
            neg_idx = idx
            break

    extra_items = [x.strip() for x in neg_extra.split(",") if x.strip()]

    # Determine action & variant
    if neg_mode in ("append", "append_text_free", "append_labelled"):
        action = "append"
        variant = neg_mode.replace("append_", "") if "_" in neg_mode else neg_target
    elif neg_mode in ("replace_text_free", "replace_labelled", "text_free", "labelled"):
        action = "replace"
        variant = neg_mode.replace("replace_", "")
    else:
        return f"ERROR: unsupported negative_mode '{neg_mode}'"

    if neg_idx is None:
        if action == "append" and not extra_items:
            return None
        base_str = NEGATIVE_BANK.get(variant, NEGATIVE_BANK["text_free"]) if action == "replace" else ", ".join(extra_items)
        if action == "replace" and extra_items:
            base_str = f"{base_str}, {', '.join(extra_items)}"
        sections.append({"title": "Negative Prompt（负向提示词）", "body": f"```text\n{base_str}\n```"})
        touched_titles.add("Negative Prompt（负向提示词）")
        return None

    body = sections[neg_idx]["body"]
    # Find all fenced blocks inside this negative section along with preceding subheading
    fence_matches = list(re.finditer(r"(`{3,4}[A-Za-z0-9_-]*\n)(.*?)(\n`{3,4})", body, flags=re.DOTALL))
    if not fence_matches:
        return f"ERROR: no fenced code block in Negative Prompt section '{sections[neg_idx]['title']}'"

    if len(fence_matches) >= 2 and variant not in ("text_free", "labelled"):
        return (
            "ERROR: Negative Prompt section contains multiple blocks (e.g. 4.1 text-free & 4.2 labelled); "
            "use 'keep', 'append_text_free', 'append_labelled', 'replace_text_free', or 'replace_labelled'"
        )

    target_match = fence_matches[0]
    if len(fence_matches) >= 2:
        chosen_m = None
        for m in fence_matches:
            pre_ctx = body[:m.start()].splitlines()
            sub_h = next((ln.lower() for ln in reversed(pre_ctx) if ln.strip().startswith("#")), "")
            if variant == "text_free" and any(k in sub_h for k in ("无字", "text-free", "text_free", "4.1")):
                chosen_m = m
                break
            if variant == "labelled" and any(k in sub_h for k in ("带字", "labelled", "labeled", "4.2")):
                chosen_m = m
                break
        if chosen_m is None:
            return f"ERROR: could not locate '{variant}' sub-block inside multi-block Negative Prompt section"
        target_match = chosen_m

    old_inner = target_match.group(2).strip()
    if action == "append":
        existing = [x.strip() for x in old_inner.split(",") if x.strip()]
        existing_low = {x.lower() for x in existing}
        for item in extra_items:
            if item.lower() not in existing_low:
                existing.append(item)
                existing_low.add(item.lower())
        new_inner = ", ".join(existing)
    else:
        new_inner = NEGATIVE_BANK[variant]
        if extra_items:
            existing_low = {x.strip().lower() for x in new_inner.split(",")}
            fresh = [x for x in extra_items if x.lower() not in existing_low]
            if fresh:
                new_inner = f"{new_inner}, {', '.join(fresh)}"

    sections[neg_idx]["body"] = body[:target_match.start(2)] + new_inner + body[target_match.end(2):]
    touched_titles.add(sections[neg_idx]["title"])
    return None


def cmd_inspect(base_path: Path) -> int:
    txt = base_path.read_text(encoding="utf-8")
    _, sections = parse_sections(txt)
    blocks = extract_prompt_blocks(txt)
    print(f"INSPECT: {base_path} | chars={len(txt)} | sections={len(sections)} | blocks={len(blocks)}")
    for i, sec in enumerate(sections, 1):
        print(f"  S{i}: ## {sec['title']} ({len(sec['body'])} chars)")
    for b in blocks:
        if not b["is_appendix"] and not b["is_neg"]:
            zones = split_zones(b["content"])
            if len(zones) >= 2 or len(b["content"]) > 400:
                print(f"  ZONES[{b['heading']}] ({len(zones)} zones):")
                for lbl, pt in zones:
                    print(f"    - {lbl} ({len(pt)} chars)")
    return 0


def cmd_assemble(
    base_path: Path,
    patch_path: Path,
    out_path: Path,
    spelling_mode: str,
    strict_cutaway: bool,
) -> int:
    base_txt = base_path.read_text(encoding="utf-8")
    patch = json.loads(patch_path.read_text(encoding="utf-8"))
    preamble, sections = parse_sections(base_txt)

    changed_texts: List[str] = []
    touched_titles: set = set()
    untouched_zones: List[Tuple[str, str]] = []

    def find_sec_idx(key: str) -> Optional[int]:
        kl = key.lower()
        for idx, s in enumerate(sections):
            if s["title"].lower() == kl:
                return idx
        for idx, s in enumerate(sections):
            if kl in s["title"].lower():
                return idx
        return None

    # 1. Design changes section
    if patch.get("design_changes"):
        dc = str(patch["design_changes"]).strip()
        idx = find_sec_idx("设计变更")
        if idx is not None:
            sections[idx]["body"] = dc
            touched_titles.add(sections[idx]["title"])
        else:
            sections.insert(0, {"title": "设计变更说明", "body": dc})
            touched_titles.add("设计变更说明")

    # 2. Surgical patch (placed right after 设计变更说明 for priority)
    if patch.get("surgical_patch"):
        sp_txt = str(patch["surgical_patch"]).strip()
        sp_block = sp_txt if "```" in sp_txt else f"```text\n{sp_txt}\n```"
        idx = find_sec_idx("Surgical Patch")
        if idx is None:
            idx = find_sec_idx("图生图")
        if idx is not None:
            sections[idx]["body"] = sp_block
            touched_titles.add(sections[idx]["title"])
        else:
            dc_idx = find_sec_idx("设计变更")
            ins_at = (dc_idx + 1) if dc_idx is not None else 0
            title = "Image-to-Image Surgical Patch（图生图定点修补，首选）"
            sections.insert(ins_at, {"title": title, "body": sp_block})
            touched_titles.add(title)
        changed_texts.append(sp_txt)

    # 3. Replace whole sections
    for sec_key, new_body in (patch.get("replace_sections") or {}).items():
        idx = find_sec_idx(sec_key)
        if idx is not None:
            sections[idx]["body"] = str(new_body).strip()
            touched_titles.add(sections[idx]["title"])
        else:
            sections.append({"title": sec_key, "body": str(new_body).strip()})
            touched_titles.add(sec_key)
        changed_texts.append(str(new_body))

    # 4. Zone-level patches inside a long prompt block (fail loudly on unmatched key unless +append:)
    allow_append_all = bool(patch.get("allow_append_zones"))
    for block_key, zmap in (patch.get("zone_patches") or {}).items():
        idx = find_sec_idx(block_key)
        if idx is None:
            print(f"ERROR: zone_patches target section '{block_key}' not found in {base_path}", file=sys.stderr)
            return 1
        body = sections[idx]["body"]
        m_fence = re.search(r"(`{3,4}[A-Za-z0-9_-]*\n)(.*?)(\n`{3,4})", body, flags=re.DOTALL)
        if not m_fence:
            print(f"ERROR: no fenced code block in section '{sections[idx]['title']}'", file=sys.stderr)
            return 1
        zones = split_zones(m_fence.group(2))
        new_paras: List[str] = []
        used_keys = set()
        for lbl, ptxt in zones:
            matched_key = None
            matched_val = None
            for zk, zv in zmap.items():
                clean_zk = zk[8:].strip() if zk.startswith("+append:") else zk
                if clean_zk.lower() == lbl.lower() or clean_zk.lower() in ptxt[:100].lower():
                    if matched_key is not None:
                        print(f"ERROR: multiple zone_patches keys ('{matched_key}', '{zk}') matched zone '{lbl}'", file=sys.stderr)
                        return 1
                    matched_key = zk
                    matched_val = str(zv).strip()
            if matched_val is not None and matched_key is not None:
                used_keys.add(matched_key)
                new_paras.append(matched_val)
                changed_texts.append(matched_val)
            else:
                new_paras.append(ptxt)
                untouched_zones.append((f"{sections[idx]['title']} > {lbl}", ptxt))

        unmatched = [zk for zk in zmap.keys() if zk not in used_keys]
        for zk in unmatched:
            if allow_append_all or zk.startswith("+append:"):
                val = str(zmap[zk]).strip()
                new_paras.append(val)
                changed_texts.append(val)
            else:
                avail = [lbl for lbl, _ in zones]
                print(
                    f"ERROR: zone_patches key '{zk}' did not match any zone in '{sections[idx]['title']}'. "
                    f"Available zones: {avail}. Prefix key with '+append:' if adding a new zone.",
                    file=sys.stderr,
                )
                return 1

        updated_prompt = "\n\n".join(new_paras)
        sections[idx]["body"] = body[:m_fence.start(2)] + updated_prompt + body[m_fence.end(2):]
        touched_titles.add(sections[idx]["title"])

    # 5. Negative Prompt safe update
    neg_err = _update_negative_section(
        sections,
        (patch.get("negative_mode") or "keep").lower(),
        str(patch.get("negative_extra") or ""),
        str(patch.get("negative_target") or "").lower(),
        touched_titles,
    )
    if neg_err:
        print(neg_err, file=sys.stderr)
        return 1

    # 6. Appendix additions (deduplicated)
    app_adds = [str(x).rstrip() for x in (patch.get("appendix_additions") or []) if str(x).strip()]
    if app_adds:
        app_idx = None
        for i, s in enumerate(sections):
            if any(k in s["title"].lower() for k in APPENDIX_KEYWORDS):
                app_idx = i
                break
        if app_idx is None:
            sections.append({"title": "参考附录表与占位词替换清单", "body": "\n".join(app_adds)})
            touched_titles.add("参考附录表与占位词替换清单")
        else:
            existing_lines = set(ln.strip() for ln in sections[app_idx]["body"].splitlines())
            fresh = [ln for ln in app_adds if ln.strip() not in existing_lines]
            if fresh:
                sections[app_idx]["body"] = sections[app_idx]["body"].rstrip() + "\n" + "\n".join(fresh)
                touched_titles.add(sections[app_idx]["title"])

    final_md = rebuild_markdown(preamble, sections)

    untouched = [
        (s["title"], s["body"])
        for s in sections
        if s["title"] not in touched_titles and not any(k in s["title"].lower() for k in APPENDIX_KEYWORDS + NEG_KEYWORDS)
    ] + untouched_zones
    conflicts = scan_cross_zone_conflicts(changed_texts, untouched)
    errors, warnings = run_qa_check(
        final_md,
        spelling_mode,
        expected_placeholders=patch.get("placeholder_terms"),
        strict_cutaway=strict_cutaway,
    )

    # Protect base_path from accidental overwrite if QA fails when --out == --base
    eff_out = out_path
    if errors and out_path.resolve() == base_path.resolve():
        eff_out = out_path.with_suffix(".failed.md")
        print(f"SAFEGUARD: QA failed with --out == --base; wrote draft to {eff_out} instead of overwriting {base_path}", file=sys.stderr)

    eff_out.parent.mkdir(parents=True, exist_ok=True)
    eff_out.write_text(final_md, encoding="utf-8")

    status = "FAIL" if errors else "PASS"
    print(f"ASSEMBLE_{status}: out={eff_out} | chars={len(final_md)} | errors={len(errors)} | warnings={len(warnings)}")
    for e in errors[:8]:
        print(f"  {e}")
    for w in warnings[:6]:
        print(f"  {w}")
    if conflicts:
        print("[CROSS_ZONE_CHECK] 改动涉及的聚焦颜色/边界词在未改区块中也有出现，请确认无冲突：")
        for c in conflicts:
            print(c)
    return 2 if errors else 0


def _collect_rules_paths(explicit_rules: List[Path], anchor_file: Optional[Path]) -> List[Path]:
    paths: List[Path] = []
    seen = set()

    def add(p: Path) -> None:
        rp = p.resolve() if p.exists() else p
        if rp not in seen and p.exists():
            seen.add(rp)
            paths.append(p)

    for r in explicit_rules:
        add(r)
    for name in ("FIG_RULES.md", "CELL_STYLEBOOK.md"):
        add(Path.cwd() / name)
        for cand in sorted(Path.cwd().glob(f"output/*/{name}")):
            add(cand)
        if anchor_file:
            for parent in list(anchor_file.resolve().parents)[:3]:
                add(parent / name)
                for cand in sorted(parent.glob(f"*/{name}")):
                    add(cand)
    return paths


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Static-rule assembler & QA checker for fig-design-workflow.")
    ap.add_argument("--mode", choices=["inspect", "check", "assemble"], required=True)
    ap.add_argument("--base", type=Path, help="Base PROMPT_vN.md (for inspect / assemble)")
    ap.add_argument("--target", type=Path, help="Target PROMPT_vN.md (for check)")
    ap.add_argument("--patch", type=Path, help="Compact patch.json (for assemble)")
    ap.add_argument("--out", type=Path, help="Output PROMPT_vN+1.md (for assemble)")
    ap.add_argument("--rules", type=Path, nargs="*", default=[], help="Optional FIG_RULES.md / CELL_STYLEBOOK.md")
    ap.add_argument("--spelling", choices=["auto", "uk", "us"], default="auto")
    ap.add_argument("--strict-cutaway", action="store_true", help="Treat 'terracotta' as hard 3D error (for standalone cutaway assets)")
    args = ap.parse_args()

    anchor = args.target or args.base
    rules_paths = _collect_rules_paths(list(args.rules), anchor)
    sp_mode = detect_spelling_mode(rules_paths, args.spelling)

    if args.mode == "inspect":
        if not args.base or not args.base.exists():
            print("ERROR: --base file required for inspect", file=sys.stderr)
            return 1
        return cmd_inspect(args.base)

    if args.mode == "check":
        tgt = args.target or args.base
        if not tgt or not tgt.exists():
            print("ERROR: --target (or --base) file required for check", file=sys.stderr)
            return 1
        txt = tgt.read_text(encoding="utf-8")
        errors, warnings = run_qa_check(txt, sp_mode, strict_cutaway=args.strict_cutaway)
        status = "FAIL" if errors else "PASS"
        print(f"QA_{status}: file={tgt} | spelling={sp_mode.upper()} | errors={len(errors)} | warnings={len(warnings)}")
        for e in errors[:10]:
            print(f"  {e}")
        for w in warnings[:8]:
            print(f"  {w}")
        return 2 if errors else 0

    if not args.base or not args.base.exists() or not args.patch or not args.patch.exists() or not args.out:
        print("ERROR: --base, --patch, and --out are required for assemble", file=sys.stderr)
        return 1
    return cmd_assemble(args.base, args.patch, args.out, sp_mode, args.strict_cutaway)


if __name__ == "__main__":
    raise SystemExit(main())
