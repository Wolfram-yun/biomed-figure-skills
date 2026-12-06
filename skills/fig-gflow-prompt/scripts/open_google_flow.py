r"""Open a figure's Google Flow URL in the system default browser and copy its primary prompt to Windows clipboard.

Pure Python standard library only. Never hardcodes project URLs; reads <workspace>/scripts/prompt_registry.json.
"""

import argparse
import ctypes
from ctypes import wintypes
import json
import os
import re
import subprocess
import sys
import time
import webbrowser

sys.stdout.reconfigure(encoding="utf-8")

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_NEG_KEYWORDS = ("negative", "负向", "avoid", "黑名单")


def resolve_default_registry():
    cwd_reg = os.path.join(os.getcwd(), "scripts", "prompt_registry.json")
    if os.path.isfile(cwd_reg):
        return cwd_reg
    return os.environ.get("PROMPT_REGISTRY_PATH", cwd_reg)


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
                is_neg = any(k in heading.lower() for k in _NEG_KEYWORDS)
                if len(content) >= min_len or (is_neg and len(content) >= 40):
                    blocks.append({
                        "title": heading,
                        "lang": block_lang,
                        "content": content,
                        "is_negative": is_neg,
                    })
                buf = []
            else:
                buf.append(line)
    return blocks


def resolve_figure(registry, figure_query):
    figures = registry.get("figures", [])
    if not figures:
        raise ValueError("Registry contains no 'figures' entries.")
    if not figure_query:
        return figures[0]

    q_low = figure_query.strip().lower()
    for fig in figures:
        if fig.get("id", "").lower() == q_low:
            return fig
    for fig in figures:
        haystack = " ".join([
            fig.get("id", ""),
            fig.get("title", ""),
            fig.get("figure_slot", ""),
            fig.get("note_filename", ""),
        ]).lower()
        if q_low in haystack:
            return fig
    raise ValueError(f"No figure matching '{figure_query}' found in registry.")


def resolve_prompt_file(fig, explicit_prompt_file):
    if explicit_prompt_file:
        p = os.path.abspath(explicit_prompt_file)
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Prompt file not found: {p}")
        return p
    for it in fig.get("iterations", []):
        for p in it.get("prompt_files", []):
            if os.path.isfile(p):
                return os.path.abspath(p)
    return None


def select_prompt_block(prompt_path, block_index):
    with open(prompt_path, "r", encoding="utf-8", errors="replace") as f:
        txt = f.read()
    blocks = extract_fenced_blocks(txt, min_len=100)
    if not blocks:
        raise ValueError(f"No prompt code blocks (>= 100 chars) found in {prompt_path}")

    non_neg = [b for b in blocks if not b["is_negative"]]
    pool = non_neg if non_neg else blocks
    if block_index < 0 or block_index >= len(pool):
        raise IndexError(
            f"Block index {block_index} out of range (available non-negative blocks: 0..{len(pool) - 1})."
        )
    chosen = dict(pool[block_index])
    chosen["kind"] = classify_prompt_block(chosen)
    return chosen


_STANDALONE_TITLE_HINTS = (
    "standalone",
    "text-to-image",
    "from scratch",
    "独立文生图",
    "纯文生图",
    "全新带字重绘",
    "全新重绘",
    "自包含全新",
)
_EDIT_TITLE_HINTS = (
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
_EDIT_CONTENT_HINTS = (
    "of the reference image",
    "on the reference image",
    "the reference image",
    "provided reference image",
    "attached image",
    "minimal-drift",
    "surgical revision",
)
_EDIT_URL_RE = re.compile(r"https://flow\.google\.com/project/[^\s)\"']+/edit/[0-9a-fA-F-]+")
_PROJECT_BASE_RE = re.compile(r"(https://flow\.google\.com/project/[^/\s]+)")
_IMG_REF_RE = re.compile(r"[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)", re.I)


def classify_prompt_block(block):
    """Classify a prompt block as 'edit' (image-to-image / surgical patch) or 'generate' (standalone text-to-image)."""
    title = (block.get("title") or "").lower()
    if any(k in title for k in _STANDALONE_TITLE_HINTS):
        return "generate"
    content_head = (block.get("content") or "")[:350].lower()
    if any(k in title for k in _EDIT_TITLE_HINTS) or any(k in content_head for k in _EDIT_CONTENT_HINTS):
        return "edit"
    return "generate"


def extract_edit_url(item):
    """Extract a Google Flow single-image /edit/<media_id> URL from an image dict or string."""
    if isinstance(item, dict):
        for key in ("edit_url", "google_flow_edit_url", "target_edit_url", "base_edit_url"):
            val = (item.get(key) or "").strip()
            if val and "/edit/" in val:
                return val
        m = _EDIT_URL_RE.search(item.get("caption") or "")
        return m.group(0) if m else ""
    if isinstance(item, str):
        m = _EDIT_URL_RE.search(item)
        return m.group(0) if m else ""
    return ""


def extract_project_base_url(fig, registry):
    """Return https://flow.google.com/project/<pid> from the figure or registry default URL."""
    for candidate in (
        (fig.get("google_flow_url") or "").strip(),
        (registry.get("default_google_flow_url") or "").strip(),
    ):
        m = _PROJECT_BASE_RE.search(candidate)
        if m:
            return m.group(1)
    return ""


def select_prompt_block_by_variant(prompt_path, block_index=0, variant="auto"):
    """Select a non-negative prompt block optionally filtered by variant ('auto', 'edit', 'standalone')."""
    with open(prompt_path, "r", encoding="utf-8", errors="replace") as f:
        txt = f.read()
    blocks = extract_fenced_blocks(txt, min_len=100)
    if not blocks:
        raise ValueError(f"No prompt code blocks (>= 100 chars) found in {prompt_path}")

    non_neg = [b for b in blocks if not b["is_negative"]]
    pool = non_neg if non_neg else blocks
    for b in pool:
        b["kind"] = classify_prompt_block(b)

    if variant == "auto":
        if block_index < 0 or block_index >= len(pool):
            raise IndexError(
                f"Block index {block_index} out of range (available non-negative blocks: 0..{len(pool) - 1})."
            )
        return dict(pool[block_index])

    want_kind = "edit" if variant == "edit" else "generate"
    matches = [b for b in pool if b["kind"] == want_kind]
    if not matches:
        raise ValueError(f"No prompt block of variant '{variant}' found in {prompt_path}")
    return dict(matches[0])


def load_direct_prompt(prompt_text="", prompt_file="", block_index=0, variant="auto"):
    """Load prompt directly from inline text or an arbitrary .md/.txt file without a registry."""
    if prompt_text and prompt_text.strip():
        txt = prompt_text.strip()
        return {
            "title": "Direct Inline Prompt",
            "lang": "text",
            "content": txt,
            "is_negative": False,
            "kind": classify_prompt_block({"title": "", "content": txt}),
        }

    if prompt_file and prompt_file.strip():
        p = os.path.abspath(prompt_file)
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Prompt file not found: {p}")
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read()
        blocks_100 = extract_fenced_blocks(raw, min_len=100)
        if blocks_100:
            return select_prompt_block_by_variant(p, block_index=block_index, variant=variant)
        blocks_40 = extract_fenced_blocks(raw, min_len=40)
        if blocks_40:
            non_neg = [b for b in blocks_40 if not b["is_negative"]]
            pool = non_neg if non_neg else blocks_40
            for b in pool:
                b["kind"] = classify_prompt_block(b)
            if variant == "auto":
                if block_index < 0 or block_index >= len(pool):
                    raise IndexError(f"Block index {block_index} out of range (0..{len(pool) - 1}).")
                return dict(pool[block_index])
            want_kind = "edit" if variant == "edit" else "generate"
            matches = [b for b in pool if b["kind"] == want_kind]
            if not matches:
                raise ValueError(f"No prompt block of variant '{variant}' found in {p}")
            return dict(matches[0])

        stripped = raw.strip()
        if not stripped:
            raise ValueError(f"Prompt file is empty: {p}")
        return {
            "title": os.path.basename(p),
            "lang": "text",
            "content": stripped,
            "is_negative": False,
            "kind": classify_prompt_block({"title": os.path.basename(p), "content": stripped}),
        }

    raise ValueError("Provide either prompt_text or prompt_file in direct mode.")


def _collect_image_records(fig):
    records = []
    for idx, it in enumerate(fig.get("iterations", [])):
        for im in it.get("input_images", []):
            records.append({
                "asset_name": im.get("asset_name") or "",
                "source_path": im.get("source_path") or "",
                "role": im.get("role") or "",
                "caption": im.get("caption") or "",
                "edit_url": extract_edit_url(im),
                "iter_idx": idx,
                "is_input": True,
            })
        for im in it.get("output_images", []):
            records.append({
                "asset_name": im.get("asset_name") or "",
                "source_path": im.get("source_path") or "",
                "role": im.get("role") or "",
                "caption": im.get("caption") or "",
                "edit_url": extract_edit_url(im),
                "iter_idx": idx,
                "is_input": False,
            })
    for gim in fig.get("google_flow_inbox_images", []):
        records.append({
            "asset_name": gim.get("asset_name") or "",
            "source_path": gim.get("source_path") or "",
            "role": gim.get("role") or "google_flow_inbox",
            "caption": gim.get("caption") or "",
            "edit_url": extract_edit_url(gim),
            "iter_idx": -1,
            "is_input": False,
        })
    return records


def _record_matches_filename(rec, fname):
    f_low = fname.lower()
    stem = os.path.splitext(f_low)[0]
    src_base = os.path.basename(rec["source_path"]).lower() if rec["source_path"] else ""
    asset_low = rec["asset_name"].lower()
    if f_low in (src_base, asset_low):
        return True
    m_hex = re.search(r"([0-9a-f]{8})$", stem)
    if m_hex:
        tok = m_hex.group(1)
        if tok in asset_low or tok in src_base or tok in rec["edit_url"].lower():
            return True
    return False


def _find_matching_iteration(fig, prompt_path):
    iters = fig.get("iterations", [])
    if prompt_path:
        p_norm = os.path.normcase(os.path.abspath(prompt_path))
        for idx, it in enumerate(iters):
            for pf in it.get("prompt_files", []):
                if os.path.normcase(os.path.abspath(pf)) == p_norm:
                    return idx, it
    if iters:
        return 0, iters[0]
    return -1, None


def _primary_fallback_edit_url(fig, records):
    prim = (fig.get("primary_image") or "").strip().lower()
    if prim:
        for r in records:
            if r["edit_url"] and r["asset_name"].lower() == prim:
                return r["edit_url"]
    for r in records:
        if r["edit_url"] and not r["is_input"]:
            return r["edit_url"]
    return ""


def resolve_dispatch_plan(
    registry,
    fig,
    prompt_path=None,
    block_index=0,
    variant="auto",
    target_mode="auto",
    image_query="",
    explicit_url="",
    explicit_edit_id="",
):
    """Determine Google Flow target URL and route kind for a figure and prompt block."""
    collection_url = (
        (fig.get("google_flow_url") or "").strip()
        or (registry.get("default_google_flow_url") or "").strip()
    )
    project_base = extract_project_base_url(fig, registry)

    selected = select_prompt_block_by_variant(prompt_path, block_index=block_index, variant=variant) if prompt_path else None
    block_kind = selected["kind"] if selected else "generate"

    if target_mode == "edit":
        effective_intent = "edit"
    elif target_mode == "collection":
        effective_intent = "generate"
    else:
        effective_intent = block_kind

    plan = {
        "figure_id": fig.get("id") or "",
        "prompt_file": prompt_path or "",
        "selected": selected,
        "block_title": selected["title"] if selected else "",
        "block_kind": block_kind,
        "effective_intent": effective_intent,
        "route_kind": "collection",
        "target_url": collection_url,
        "matched_image": "",
        "local_base_image": "",
        "fallback_primary_edit_url": "",
        "chrome_profile": (registry.get("chrome_profile") or "").strip(),
    }

    if explicit_url and explicit_url.strip():
        u = explicit_url.strip()
        plan["target_url"] = u
        plan["route_kind"] = "edit_page" if "/edit/" in u else "collection"
        return plan

    if explicit_edit_id and explicit_edit_id.strip():
        if not project_base:
            raise ValueError(f"Cannot build /edit/<id> URL without project base URL for figure '{fig.get('id')}'.")
        plan["target_url"] = f"{project_base}/edit/{explicit_edit_id.strip()}"
        plan["route_kind"] = "edit_page"
        return plan

    if effective_intent == "generate":
        if not collection_url:
            raise ValueError(
                f"No Google Flow URL resolved for figure '{fig.get('id')}'. "
                "Set 'google_flow_url' on the figure or 'default_google_flow_url' in prompt_registry.json."
            )
        return plan

    records = _collect_image_records(fig)
    fallback_edit = _primary_fallback_edit_url(fig, records)
    plan["fallback_primary_edit_url"] = fallback_edit

    # Priority A: explicit --image query
    if image_query and image_query.strip():
        q = image_query.strip().lower()
        matched = None
        for r in records:
            hay = " ".join([r["asset_name"], r["role"], r["caption"], r["edit_url"], r["source_path"]]).lower()
            if q in hay:
                matched = r
                break
        if not matched:
            raise ValueError(f"No image matching '{image_query}' found for figure '{fig.get('id')}'.")
        plan["matched_image"] = matched["asset_name"] or os.path.basename(matched["source_path"])
        if matched["edit_url"]:
            plan["route_kind"] = "edit_page"
            plan["target_url"] = matched["edit_url"]
        elif matched["source_path"] and os.path.isfile(matched["source_path"]):
            plan["route_kind"] = "upload_in_collection"
            plan["target_url"] = collection_url
            plan["local_base_image"] = matched["source_path"]
        else:
            plan["route_kind"] = "collection"
            plan["target_url"] = collection_url
        return plan

    # Priority B: inspect first 60 lines of prompt_path
    if prompt_path and os.path.isfile(prompt_path):
        with open(prompt_path, "r", encoding="utf-8", errors="replace") as f:
            header_lines = [next(f, "") for _ in range(60)]
        header = "".join(header_lines)
        hdr_edit = extract_edit_url(header)
        if hdr_edit:
            plan["route_kind"] = "edit_page"
            plan["target_url"] = hdr_edit
            return plan

        for fname in _IMG_REF_RE.findall(header):
            for r in records:
                if _record_matches_filename(r, fname):
                    plan["matched_image"] = r["asset_name"] or os.path.basename(r["source_path"])
                    if r["edit_url"]:
                        plan["route_kind"] = "edit_page"
                        plan["target_url"] = r["edit_url"]
                    else:
                        plan["route_kind"] = "upload_in_collection"
                        plan["target_url"] = collection_url
                        if r["source_path"] and os.path.isfile(r["source_path"]):
                            plan["local_base_image"] = r["source_path"]
                    return plan

    # Priority C: matching iteration target_edit_url / input_images edit_url
    _, matched_it = _find_matching_iteration(fig, prompt_path)
    if matched_it:
        it_edit = extract_edit_url(matched_it)
        if it_edit:
            plan["route_kind"] = "edit_page"
            plan["target_url"] = it_edit
            return plan
        for im in matched_it.get("input_images", []):
            im_edit = extract_edit_url(im)
            if im_edit:
                plan["matched_image"] = im.get("asset_name") or ""
                plan["route_kind"] = "edit_page"
                plan["target_url"] = im_edit
                return plan

    # Priority D: figure-level best image fallback for new edit round
    prim = (fig.get("primary_image") or "").strip().lower()
    if prim:
        for r in records:
            if r["edit_url"] and r["asset_name"].lower() == prim:
                plan["matched_image"] = r["asset_name"]
                plan["route_kind"] = "edit_page"
                plan["target_url"] = r["edit_url"]
                return plan
    for r in records:
        if r["edit_url"] and not r["is_input"]:
            plan["matched_image"] = r["asset_name"]
            plan["route_kind"] = "edit_page"
            plan["target_url"] = r["edit_url"]
            return plan
    for r in records:
        if r["is_input"] and r["source_path"] and os.path.isfile(r["source_path"]):
            plan["matched_image"] = r["asset_name"]
            plan["route_kind"] = "upload_in_collection"
            plan["target_url"] = collection_url
            plan["local_base_image"] = r["source_path"]
            return plan

    if not collection_url:
        raise ValueError(f"No Google Flow URL resolved for figure '{fig.get('id')}'.")
    plan["route_kind"] = "collection"
    plan["target_url"] = collection_url
    return plan


def set_clipboard_unicode(text):
    """Write Unicode text to the Windows clipboard with 64-bit safe ctypes declarations."""
    if os.name != "nt":
        raise RuntimeError("Native clipboard copy is only implemented for Windows.")

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    data = normalized.encode("utf-16-le") + b"\x00\x00"

    hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not hglobal:
        raise ctypes.WinError(ctypes.get_last_error())

    ptr = kernel32.GlobalLock(hglobal)
    if not ptr:
        err = ctypes.get_last_error()
        kernel32.GlobalFree(hglobal)
        raise ctypes.WinError(err)

    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        kernel32.GlobalUnlock(hglobal)

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)

    if not opened:
        err = ctypes.get_last_error()
        kernel32.GlobalFree(hglobal)
        raise ctypes.WinError(err)

    try:
        if not user32.EmptyClipboard():
            err = ctypes.get_last_error()
            kernel32.GlobalFree(hglobal)
            raise ctypes.WinError(err)
        if not user32.SetClipboardData(CF_UNICODETEXT, hglobal):
            err = ctypes.get_last_error()
            kernel32.GlobalFree(hglobal)
            raise ctypes.WinError(err)
        # Ownership of hglobal transfers to the OS after SetClipboardData succeeds.
        hglobal = None
    finally:
        user32.CloseClipboard()
        if hglobal:
            kernel32.GlobalFree(hglobal)


def find_chrome_exe():
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return None


def open_url(url, chrome_profile=""):
    if os.name == "nt":
        if chrome_profile:
            chrome_exe = find_chrome_exe()
            if chrome_exe:
                subprocess.Popen(
                    [chrome_exe, f"--profile-directory={chrome_profile}", url],
                    close_fds=True,
                )
                return
        os.startfile(url)
    else:
        webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(
        description="Resolve a Google Flow URL (from prompt_registry.json or direct --url), copy prompt, and open Chrome."
    )
    parser.add_argument("--registry", default=resolve_default_registry(), help="Path to prompt_registry.json")
    parser.add_argument("--figure", default="", help="Figure id or substring (registry mode; omit for direct --url mode)")
    parser.add_argument("--url", default="", help="Explicit Google Flow URL (required in direct mode, or override in registry mode)")
    parser.add_argument("--prompt-file", default="", help="Optional prompt .md/.txt path")
    parser.add_argument("--prompt-text", default="", help="Optional inline prompt text (direct mode or override)")
    parser.add_argument("--block", type=int, default=0, help="0-based index among non-negative prompt blocks")
    parser.add_argument("--variant", choices=("auto", "edit", "standalone"), default="auto", help="Select prompt block variant")
    parser.add_argument("--target", choices=("auto", "edit", "collection"), default="auto", help="Target route override")
    parser.add_argument("--image", default="", help="Asset name, role, or media_id substring for targeting an image")
    parser.add_argument("--edit-id", default="", help="Explicit Google Flow media UUID for /edit/<edit_id>")
    parser.add_argument("--chrome-profile", default="", help="Optional Chrome profile directory (e.g. 'Profile 1')")
    parser.add_argument("--no-copy", action="store_true", help="Skip copying prompt text to clipboard")
    parser.add_argument("--dry-run", action="store_true", help="Print resolved URL & prompt info without side effects")
    args = parser.parse_args()

    if args.figure.strip():
        registry_path = os.path.abspath(args.registry)
        if not os.path.isfile(registry_path):
            raise FileNotFoundError(f"Registry file not found: {registry_path}")
        with open(registry_path, "r", encoding="utf-8") as f:
            registry = json.load(f)

        fig = resolve_figure(registry, args.figure)
        prompt_path = "" if args.prompt_text.strip() else resolve_prompt_file(fig, args.prompt_file)
        plan = resolve_dispatch_plan(
            registry,
            fig,
            prompt_path=prompt_path,
            block_index=args.block,
            variant=args.variant,
            target_mode=args.target,
            image_query=args.image,
            explicit_url=args.url,
            explicit_edit_id=args.edit_id,
        )
        if args.prompt_text.strip():
            plan["selected"] = load_direct_prompt(prompt_text=args.prompt_text)
        target_url = plan["target_url"]
        if not target_url:
            raise ValueError(
                f"No Google Flow URL resolved for figure '{fig.get('id')}'. "
                "Set 'google_flow_url' on the figure or 'default_google_flow_url' in prompt_registry.json."
            )
        fig_label = f"{fig.get('id')} ({fig.get('title')})"
        fig_id_short = fig.get("id")
        chrome_profile = (args.chrome_profile or plan.get("chrome_profile") or "").strip()
        selected = None if args.no_copy else plan.get("selected")
    else:
        target_url = args.url.strip()
        if not target_url.startswith("https://flow.google.com/"):
            raise ValueError(
                "Direct mode (without --figure) requires --url starting with 'https://flow.google.com/'."
            )
        prompt_path = os.path.abspath(args.prompt_file) if args.prompt_file.strip() else ""
        selected = None
        if not args.no_copy and (args.prompt_text.strip() or prompt_path):
            selected = load_direct_prompt(
                prompt_text=args.prompt_text,
                prompt_file=prompt_path,
                block_index=args.block,
                variant=args.variant,
            )
        block_kind = selected["kind"] if selected else ("edit" if "/edit/" in target_url else "generate")
        route_kind = "edit_page" if "/edit/" in target_url else "collection"
        plan = {
            "block_kind": block_kind,
            "route_kind": route_kind,
            "matched_image": "",
            "local_base_image": "",
            "fallback_primary_edit_url": "",
        }
        fig_label = "direct (registry-free)"
        fig_id_short = "direct"
        chrome_profile = args.chrome_profile.strip()

    if args.dry_run:
        print(f"[DRY-RUN] Mode/Figure: {fig_label}")
        print(f"[DRY-RUN] Block Kind: {plan['block_kind']} | Route Kind: {plan['route_kind']}")
        print(f"[DRY-RUN] URL: {target_url}")
        if plan["matched_image"]:
            print(f"[DRY-RUN] Matched Image: {plan['matched_image']}")
        if plan["local_base_image"]:
            print(f"[DRY-RUN] Local Base Image: {plan['local_base_image']}")
        if plan["fallback_primary_edit_url"] and plan["route_kind"] == "upload_in_collection":
            print(f"[DRY-RUN] Fallback Primary Edit URL: {plan['fallback_primary_edit_url']}")
        print(f"[DRY-RUN] Chrome Profile: {chrome_profile or '(system default)'}")
        if selected:
            print(f"[DRY-RUN] Prompt Source: {prompt_path or 'inline --prompt-text'}")
            print(f"[DRY-RUN] Block #{args.block} ({args.variant}): {selected['title']} ({len(selected['content'])} chars)")
        else:
            print("[DRY-RUN] Prompt Copy: skipped (--no-copy or no prompt supplied)")
        return

    copied_msg = "skipped"
    if selected:
        set_clipboard_unicode(selected["content"])
        src_name = os.path.basename(prompt_path) if prompt_path else "inline"
        copied_msg = f"copied '{selected['title']}' ({len(selected['content'])} chars) from {src_name}"

    open_url(target_url, chrome_profile=chrome_profile)
    print(
        f"Figure: {fig_id_short} | Route: {plan['route_kind']} ({plan['block_kind']}) | "
        f"URL: {target_url} | Profile: {chrome_profile or 'default'} | Clipboard: {copied_msg}"
    )


if __name__ == "__main__":
    main()
