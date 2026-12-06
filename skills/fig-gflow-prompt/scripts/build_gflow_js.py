r"""Generate compact, single-shot atomic JS snippets for chrome-devtools-mcp evaluate_script on Google Flow.

Minimizes token usage by avoiding full DOM snapshots and screenshots during routine prompt submission.
Pure Python standard library only.
"""

import argparse
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from open_google_flow import (  # noqa: E402
    load_direct_prompt,
    resolve_default_registry,
    resolve_dispatch_plan,
    resolve_figure,
    resolve_prompt_file,
    select_prompt_block,
)

sys.stdout.reconfigure(encoding="utf-8")


def load_selectors(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_fill_js(prompt_text, selectors_cfg, disable_agent=True, legacy_js_click=False, expected_url=""):
    sel_json = json.dumps(selectors_cfg.get("selectors", {}), ensure_ascii=False)
    fb_json = json.dumps(selectors_cfg.get("text_fallbacks", {}), ensure_ascii=False)
    prompt_json = json.dumps(prompt_text, ensure_ascii=False)
    expected_url_json = json.dumps((expected_url or "").strip(), ensure_ascii=False)
    disable_agent_js = "true" if disable_agent else "false"
    legacy_click_js = "true" if legacy_js_click else "false"

    return f"""async () => {{
  const SEL = {sel_json};
  const FB = {fb_json};
  const PROMPT = {prompt_json};
  const EXPECTED_URL = {expected_url_json};
  const DISABLE_AGENT = {disable_agent_js};
  const LEGACY_JS_CLICK = {legacy_click_js};

  const isVis = (el) => {{
    if (!el) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }};

  const capFrame = Array.from(document.querySelectorAll("iframe[src*='recaptcha'], iframe[title*='recaptcha' i]")).find(isVis);
  if (location.hostname.includes('accounts.google.com') || location.pathname.startsWith('/about') || capFrame) {{
    return {{ ok: false, reason: 'auth_or_captcha', url: location.href }};
  }}

  if (EXPECTED_URL && !location.href.includes(EXPECTED_URL)) {{
    return {{ ok: false, reason: 'url_mismatch', expected_url: EXPECTED_URL, url: location.href }};
  }}

  let inputEl = null;
  let inputSel = '';
  for (let attempt = 0; attempt < 16; attempt++) {{
    for (const s of (SEL.prompt_input || [])) {{
      const cand = Array.from(document.querySelectorAll(s)).find(isVis);
      if (cand) {{ inputEl = cand; inputSel = s; break; }}
    }}
    if (inputEl) break;
    await new Promise((r) => setTimeout(r, 250));
  }}

  let agentDisabled = false;
  let agentPressed = null;
  if (DISABLE_AGENT && !location.pathname.includes('/edit/')) {{
    for (const s of (SEL.flow_agent_toggle || ["button[aria-label='Flow 智能体']"])) {{
      const toggle = Array.from(document.querySelectorAll(s)).find(isVis);
      if (toggle) {{
        agentPressed = toggle.getAttribute('aria-pressed');
        if (agentPressed === 'true') {{
          toggle.click();
          agentDisabled = true;
          await new Promise((r) => setTimeout(r, 600));
          agentPressed = toggle.getAttribute('aria-pressed');
          inputEl = null;
          for (const s2 of (SEL.prompt_input || [])) {{
            const cand2 = Array.from(document.querySelectorAll(s2)).find(isVis);
            if (cand2) {{ inputEl = cand2; inputSel = s2; break; }}
          }}
        }}
        break;
      }}
    }}
  }}

  if (!inputEl) {{
    return {{ ok: false, reason: 'selector_miss', missing: 'prompt_input', agent_disabled: agentDisabled, url: location.href }};
  }}

  inputEl.focus();
  if (inputEl.tagName === 'TEXTAREA' || inputEl.tagName === 'INPUT') {{
    const proto = inputEl.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (setter) setter.call(inputEl, PROMPT);
    else inputEl.value = PROMPT;
    inputEl.dispatchEvent(new Event('input', {{ bubbles: true }}));
    inputEl.dispatchEvent(new Event('change', {{ bubbles: true }}));
  }} else {{
    try {{
      const range = document.createRange();
      range.selectNodeContents(inputEl);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      if (!document.execCommand('insertText', false, PROMPT)) {{
        inputEl.textContent = PROMPT;
      }}
    }} catch (e) {{
      inputEl.textContent = PROMPT;
    }}
    inputEl.dispatchEvent(new InputEvent('input', {{ bubbles: true, inputType: 'insertText', data: PROMPT }}));
  }}

  await new Promise((r) => setTimeout(r, 400));

  const filledChars = (inputEl.tagName === 'TEXTAREA' || inputEl.tagName === 'INPUT')
    ? String(inputEl.value || '').trim().length
    : String(inputEl.innerText || '').trim().length;

  let btnEl = null;
  let btnSel = '';
  for (const s of (SEL.generate_button || [])) {{
    const cand = Array.from(document.querySelectorAll(s)).find((el) => isVis(el));
    if (cand) {{ btnEl = cand; btnSel = s; break; }}
  }}
  if (!btnEl) {{
    const words = (FB.generate_button || []).map((w) => w.toLowerCase());
    btnEl = Array.from(document.querySelectorAll('button, [role="button"]')).find((el) => {{
      if (!isVis(el)) return false;
      const txt = ((el.innerText || '') + ' ' + (el.getAttribute('aria-label') || '')).toLowerCase();
      return words.some((w) => txt.includes(w));
    }});
    if (btnEl) btnSel = 'text_fallback';
  }}

  if (!btnEl) {{
    return {{ ok: false, reason: 'selector_miss', missing: 'generate_button', input_sel: inputSel, filled_chars: filledChars, url: location.href }};
  }}

  const btnDisabled = !!btnEl.disabled || btnEl.getAttribute('aria-disabled') === 'true';
  if (btnDisabled) {{
    return {{
      ok: false,
      reason: 'generate_button_disabled',
      input_sel: inputSel,
      button_sel: btnSel,
      filled_chars: filledChars,
      prompt_chars: PROMPT.length,
      agent_disabled: agentDisabled,
      agent_pressed: agentPressed,
      url: location.href
    }};
  }}

  if (LEGACY_JS_CLICK) {{
    btnEl.click();
    return {{
      ok: true,
      action: 'legacy_js_clicked',
      warning: 'Verify canvas with --mode verify; Angular Material may ignore untrusted click.',
      page_kind: location.pathname.includes('/edit/') ? 'edit_page' : 'collection',
      prompt_chars: PROMPT.length,
      filled_chars: filledChars,
      agent_disabled: agentDisabled,
      agent_pressed: agentPressed,
      input_sel: inputSel,
      button_sel: btnSel,
      url: location.href
    }};
  }}

  btnEl.scrollIntoView({{ block: 'center', inline: 'center' }});
  const br = btnEl.getBoundingClientRect();

  return {{
    ok: true,
    action: 'filled_ready_for_mcp_click',
    next_step: 'mcp_click_generate_button',
    page_kind: location.pathname.includes('/edit/') ? 'edit_page' : 'collection',
    prompt_chars: PROMPT.length,
    filled_chars: filledChars,
    btn_disabled: false,
    btn_center: {{
      x: Math.round(br.left + br.width / 2),
      y: Math.round(br.top + br.height / 2),
      width: Math.round(br.width),
      height: Math.round(br.height)
    }},
    agent_disabled: agentDisabled,
    agent_pressed: agentPressed,
    input_sel: inputSel,
    button_sel: btnSel,
    url: location.href
  }};
}}"""


def build_verify_js(selectors_cfg):
    sel_json = json.dumps(selectors_cfg.get("selectors", {}), ensure_ascii=False)
    return f"""async () => {{
  const SEL = {sel_json};
  const isVis = (el) => {{
    if (!el) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }};

  let inputEl = null;
  for (const s of (SEL.prompt_input || [])) {{
    const cand = Array.from(document.querySelectorAll(s)).find(isVis);
    if (cand) {{ inputEl = cand; break; }}
  }}
  const inputLen = inputEl
    ? ((inputEl.tagName === 'TEXTAREA' || inputEl.tagName === 'INPUT')
        ? String(inputEl.value || '').trim().length
        : String(inputEl.innerText || '').trim().length)
    : -1;

  const emptyStatePresent = (document.body.innerText || '').includes('开始创建或拖放媒体');

  const imgSrcSet = new Set();
  for (const s of (SEL.completed_tile_img || ["img[src*='/asb/']", "img[alt*='显示用户图片']"])) {{
    for (const img of document.querySelectorAll(s)) {{
      if (isVis(img)) imgSrcSet.add(img.currentSrc || img.src || img.getAttribute('data-media-id') || Math.random().toString());
    }}
  }}

  const activeProgress = Array.from(document.querySelectorAll("*"))
    .filter((el) => isVis(el) && el.children.length === 0 && /^\\d+%$/.test((el.innerText || '').trim()))
    .map((el) => (el.innerText || '').trim());

  const capFrame = Array.from(document.querySelectorAll("iframe[src*='recaptcha'], iframe[title*='recaptcha' i]")).find(isVis);
  const authOrCaptcha = location.hostname.includes('accounts.google.com') || location.pathname.startsWith('/about') || !!capFrame;

  const alerts = Array.from(document.querySelectorAll("[role='alert'], [role='status'], mat-snack-bar-container"))
    .filter(isVis)
    .map((e) => (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 140))
    .filter((t) => t && !t.includes('我们要做些什么'));

  return {{
    ok: !authOrCaptcha && inputLen === 0 && (!emptyStatePresent || imgSrcSet.size > 0 || activeProgress.length > 0),
    auth_or_captcha: authOrCaptcha,
    url: location.href,
    input_len: inputLen,
    empty_state_present: emptyStatePresent,
    completed_image_count: imgSrcSet.size,
    active_progress: activeProgress,
    alerts
  }};
}}"""


def build_create_collection_js(name, selectors_cfg):
    sel_json = json.dumps(selectors_cfg.get("selectors", {}), ensure_ascii=False)
    name_json = json.dumps(name.strip(), ensure_ascii=False)
    return f"""async () => {{
  const SEL = {sel_json};
  const TARGET_NAME = {name_json};
  const isVis = (el) => {{
    if (!el) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }};

  const capFrame = Array.from(document.querySelectorAll("iframe[src*='recaptcha'], iframe[title*='recaptcha' i]")).find(isVis);
  if (location.hostname.includes('accounts.google.com') || location.pathname.startsWith('/about') || capFrame) {{
    return {{ ok: false, reason: 'auth_or_captcha', url: location.href }};
  }}

  const allMediaBtn = Array.from(document.querySelectorAll("button, [role='button'], a"))
    .find((el) => isVis(el) && (el.innerText || '').includes('所有媒体'));
  if (allMediaBtn) {{
    allMediaBtn.click();
    await new Promise((r) => setTimeout(r, 300));
  }}

  const toggleBtn = document.querySelector("button[aria-label='展开/收起库列表']");
  if (toggleBtn && document.querySelectorAll("aside button, [role='navigation'] button").length < 8) {{
    toggleBtn.click();
    await new Promise((r) => setTimeout(r, 400));
  }}

  const existing = Array.from(document.querySelectorAll("a[href*='/collection/'], nav button, [role='navigation'] button"))
    .find((el) => isVis(el) && (el.innerText || '').trim() === TARGET_NAME);
  if (existing) {{
    existing.click();
    await new Promise((r) => setTimeout(r, 500));
    return {{
      ok: true,
      already_existed: true,
      name: TARGET_NAME,
      sidebar_x: Math.round(existing.getBoundingClientRect().x),
      url: location.href
    }};
  }}

  let createBtn = null;
  for (const s of (SEL.new_collection_button || ["button[aria-label*='创建集合']"])) {{
    const cand = Array.from(document.querySelectorAll(s)).find(isVis);
    if (cand) {{ createBtn = cand; break; }}
  }}
  if (!createBtn) {{
    return {{ ok: false, reason: 'selector_miss', missing: 'new_collection_button', url: location.href }};
  }}
  createBtn.click();
  await new Promise((r) => setTimeout(r, 500));

  let renameInp = null;
  for (const s of (SEL.rename_collection_input || ["input[aria-label='重命名列表项']"])) {{
    const cand = Array.from(document.querySelectorAll(s)).find(isVis);
    if (cand) {{ renameInp = cand; break; }}
  }}
  if (!renameInp) {{
    return {{ ok: false, reason: 'selector_miss', missing: 'rename_collection_input', url: location.href }};
  }}

  renameInp.focus();
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  if (setter) setter.call(renameInp, TARGET_NAME);
  else renameInp.value = TARGET_NAME;
  renameInp.dispatchEvent(new Event('input', {{ bubbles: true }}));
  renameInp.dispatchEvent(new Event('change', {{ bubbles: true }}));
  renameInp.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }}));
  renameInp.dispatchEvent(new KeyboardEvent('keyup', {{ key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }}));
  renameInp.blur();
  await new Promise((r) => setTimeout(r, 800));

  const createdEl = Array.from(document.querySelectorAll("a[href*='/collection/'], nav button"))
    .find((el) => isVis(el) && (el.innerText || '').trim().includes(TARGET_NAME));
  const sidebarX = createdEl ? Math.round(createdEl.getBoundingClientRect().x) : null;
  if (createdEl) {{
    createdEl.click();
    await new Promise((r) => setTimeout(r, 600));
  }}

  return {{
    ok: location.href.includes('/collection/'),
    already_existed: false,
    name: TARGET_NAME,
    sidebar_x: sidebarX,
    url: location.href
  }};
}}"""


def build_find_image_js(selectors_cfg, query=""):
    sel_json = json.dumps(selectors_cfg.get("selectors", {}), ensure_ascii=False)
    query_json = json.dumps((query or "").strip().lower(), ensure_ascii=False)
    return f"""async () => {{
  const SEL = {sel_json};
  const Q = {query_json};
  const mProj = location.href.match(/(https:\\/\\/flow\\.google\\.com\\/project\\/[^/?#]+)/);
  const projectBase = mProj ? mProj[1] : '';
  const imgs = Array.from(document.querySelectorAll((SEL.collection_tile_img || ["img[data-media-id]"]).join(', ')));
  const seen = new Set();
  const matches = [];
  for (const img of imgs) {{
    const mid = (img.getAttribute('data-media-id') || '').trim();
    if (!mid || seen.has(mid)) continue;
    const alt = (img.getAttribute('alt') || img.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
    const hay = (mid + ' ' + alt).toLowerCase();
    if (Q && !hay.includes(Q)) continue;
    seen.add(mid);
    matches.push({{
      media_id: mid,
      edit_url: projectBase ? `${{projectBase}}/edit/${{mid}}` : '',
      alt: alt.slice(0, 120)
    }});
    if (matches.length >= 20) break;
  }}
  return {{ ok: true, project_base: projectBase, count: matches.length, matches }};
}}"""


def build_list_collections_js(selectors_cfg):
    sel_json = json.dumps(selectors_cfg.get("selectors", {}), ensure_ascii=False)
    return f"""async () => {{
  const SEL = {sel_json};
  const seen = new Set();
  const collections = [];
  for (const s of (SEL.collection_links || ["a[href*='/collection/']"])) {{
    for (const a of document.querySelectorAll(s)) {{
      const href = a.href || a.getAttribute('href') || '';
      if (!href || seen.has(href)) continue;
      seen.add(href);
      const name = (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').slice(0, 120);
      collections.push({{ name, href }});
    }}
  }}
  return {{ ok: true, url: location.href, count: collections.length, collections }};
}}"""


def build_probe_js():
    return """async () => {
  const isVis = (el) => {
    if (!el) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const trim = (s, n = 60) => String(s || '').trim().replace(/\\s+/g, ' ').slice(0, n);
  const summarize = (el) => ({
    tag: el.tagName.toLowerCase(),
    role: el.getAttribute('role') || '',
    type: el.getAttribute('type') || '',
    placeholder: trim(el.getAttribute('placeholder')),
    aria: trim(el.getAttribute('aria-label')),
    testid: el.getAttribute('data-testid') || '',
    text: trim(el.innerText, 50),
    disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true'
  });

  const inputs = Array.from(document.querySelectorAll("textarea, [contenteditable='true'], input[type='file'], input[type='text']"))
    .filter((el) => isVis(el) || el.tagName === 'INPUT')
    .slice(0, 15)
    .map(summarize);
  const buttons = Array.from(document.querySelectorAll("button, [role='button']"))
    .filter(isVis)
    .slice(0, 30)
    .map(summarize);
  const collections = Array.from(document.querySelectorAll("a[href*='/collection/']"))
    .slice(0, 30)
    .map((a) => ({ name: trim(a.innerText || a.getAttribute('aria-label'), 80), href: a.href || a.getAttribute('href') || '' }));

  return { ok: true, url: location.href, inputs, buttons, collections };
}"""


def main():
    parser = argparse.ArgumentParser(description="Build compact atomic JS for Google Flow via chrome-devtools-mcp.")
    parser.add_argument("--registry", default=resolve_default_registry(), help="Path to prompt_registry.json")
    parser.add_argument("--figure", default="", help="Figure id or substring (registry mode; omit with --prompt-text/--prompt-file for direct mode)")
    parser.add_argument("--prompt-file", default="", help="Optional prompt .md/.txt path")
    parser.add_argument("--prompt-text", default="", help="Optional inline prompt text for direct registry-free mode")
    parser.add_argument("--block", type=int, default=0, help="0-based index among non-negative prompt blocks")
    parser.add_argument("--variant", choices=("auto", "edit", "standalone"), default="auto", help="Select prompt block variant")
    parser.add_argument("--target", choices=("auto", "edit", "collection"), default="auto", help="Target route override")
    parser.add_argument("--image", default="", help="Asset name, role, or media_id substring for targeting an image")
    parser.add_argument("--edit-id", default="", help="Explicit Google Flow media UUID for /edit/<edit_id>")
    parser.add_argument("--url", default="", help="Optional explicit URL override")
    parser.add_argument("--expected-url", default="", help="Optional URL substring guard for --mode fill (returns url_mismatch if page drifted)")
    parser.add_argument("--query", default="", help="Optional filter query for --mode find_image")
    parser.add_argument("--name", default="", help="Collection name for --mode create_collection")
    parser.add_argument("--selectors", default=os.path.join(SCRIPT_DIR, "google_flow_selectors.json"), help="Path to selectors JSON")
    parser.add_argument(
        "--mode",
        choices=("fill", "submit", "verify", "create_collection", "route", "find_image", "list_collections", "probe"),
        default="fill",
        help="JS generation or routing mode",
    )
    parser.add_argument("--keep-agent", action="store_true", help="Keep Flow 智能体 toggle unchanged instead of turning it OFF")
    parser.add_argument("--no-click", action="store_true", help="Deprecated compatibility flag (fill/submit already skip untrusted JS click by default)")
    parser.add_argument("--legacy-js-click", action="store_true", help="Opt-in to untrusted DOM .click() on generate button (not recommended)")
    parser.add_argument("--out", default="", help="Optional output .js path")
    args = parser.parse_args()

    selectors_cfg = load_selectors(os.path.abspath(args.selectors))

    if args.mode == "list_collections":
        js = build_list_collections_js(selectors_cfg)
    elif args.mode == "find_image":
        js = build_find_image_js(selectors_cfg, query=args.query)
    elif args.mode == "probe":
        js = build_probe_js()
    elif args.mode == "verify":
        js = build_verify_js(selectors_cfg)
    elif args.mode == "create_collection":
        if not args.name.strip():
            raise ValueError("--name is required for --mode create_collection")
        js = build_create_collection_js(args.name, selectors_cfg)
    elif args.mode == "route":
        if not args.figure:
            raise ValueError("--figure is required for --mode route")
        reg_path = os.path.abspath(args.registry)
        with open(reg_path, "r", encoding="utf-8") as f:
            registry = json.load(f)
        fig = resolve_figure(registry, args.figure)
        prompt_path = resolve_prompt_file(fig, args.prompt_file)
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
        route_summary = {
            "figure_id": plan["figure_id"],
            "prompt_file": plan["prompt_file"],
            "block_title": plan["block_title"],
            "block_kind": plan["block_kind"],
            "route_kind": plan["route_kind"],
            "target_url": plan["target_url"],
            "matched_image": plan["matched_image"],
            "local_base_image": plan["local_base_image"],
            "fallback_primary_edit_url": plan["fallback_primary_edit_url"],
            "prompt_chars": len(plan["selected"]["content"]) if plan.get("selected") else 0,
            "chrome_profile": plan["chrome_profile"],
        }
        out_text = json.dumps(route_summary, ensure_ascii=False, indent=2)
        if args.out:
            out_p = os.path.abspath(args.out)
            os.makedirs(os.path.dirname(out_p), exist_ok=True)
            with open(out_p, "w", encoding="utf-8") as f:
                f.write(out_text)
            print(f"Wrote route JSON to {out_p}")
        else:
            print(out_text)
        return
    else:
        if args.figure.strip():
            reg_path = os.path.abspath(args.registry)
            with open(reg_path, "r", encoding="utf-8") as f:
                registry = json.load(f)
            fig = resolve_figure(registry, args.figure)
            prompt_path = "" if args.prompt_text.strip() else resolve_prompt_file(fig, args.prompt_file)
            if not prompt_path and not args.prompt_text.strip():
                raise FileNotFoundError(f"No prompt_files found for figure '{fig.get('id')}'")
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
            blk = load_direct_prompt(prompt_text=args.prompt_text) if args.prompt_text.strip() else plan["selected"]
        else:
            if not (args.prompt_text.strip() or args.prompt_file.strip()):
                raise ValueError(
                    f"--figure or (--prompt-text / --prompt-file) is required for --mode {args.mode}"
                )
            blk = load_direct_prompt(
                prompt_text=args.prompt_text,
                prompt_file=args.prompt_file,
                block_index=args.block,
                variant=args.variant,
            )
        js = build_fill_js(
            blk["content"],
            selectors_cfg,
            disable_agent=(not args.keep_agent),
            legacy_js_click=(args.legacy_js_click and not args.no_click),
            expected_url=args.expected_url,
        )

    if args.out:
        out_p = os.path.abspath(args.out)
        os.makedirs(os.path.dirname(out_p), exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            f.write(js)
        print(f"Wrote JS ({len(js)} chars) to {out_p}")
    else:
        print(js)


if __name__ == "__main__":
    main()
