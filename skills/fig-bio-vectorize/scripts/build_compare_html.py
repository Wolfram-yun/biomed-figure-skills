# -*- coding: utf-8 -*-
"""Build interactive offline comparison viewer (compare.html) with live v3 stroke-width slider."""
from __future__ import annotations

import argparse
import base64
import html
import json
import re
from pathlib import Path


def read_svg_inline(svg_path: Path, uid_prefix: str, extra_cls: str = "") -> str:
    if not svg_path.exists():
        return '<div class="missing">无</div>'
    txt = svg_path.read_text(encoding="utf-8", errors="replace")
    txt = re.sub(r"<\?xml[^>]*\?>", "", txt, flags=re.I)
    txt = re.sub(r"<!DOCTYPE[^>]*>", "", txt, flags=re.I)
    txt = re.sub(r"<!--.*?-->", "", txt, flags=re.S)
    txt = re.sub(r'\bid="([^"]+)"', rf'id="{uid_prefix}_\1"', txt)
    txt = re.sub(r'url\(#([^)]+)\)', rf'url(#{uid_prefix}_\1)', txt)
    m_svg = re.search(r"<svg\b([^>]*)>", txt, flags=re.I | re.S)
    if m_svg:
        attrs = m_svg.group(1)
        if "viewBox" not in attrs and "viewbox" not in attrs:
            wm = re.search(r'\bwidth="([0-9.]+)', attrs)
            hm = re.search(r'\bheight="([0-9.]+)', attrs)
            if wm and hm:
                attrs += f' viewBox="0 0 {wm.group(1)} {hm.group(1)}"'
        attrs = re.sub(r'\b(width|height)="[^"]*"', "", attrs)
        cls = f"vecsvg {extra_cls}".strip()
        txt = txt[: m_svg.start()] + f'<svg class="{cls}" {attrs.strip()}>' + txt[m_svg.end() :]
    return txt.strip()


def png_data_uri(png_path: Path) -> str:
    if not png_path.exists():
        return ""
    return "data:image/png;base64," + base64.b64encode(png_path.read_bytes()).decode("ascii")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build offline comparison viewer with live stroke slider.")
    ap.add_argument("--work-dir", required=True, help="Working directory with inputs_4x/*_meta.json.")
    ap.add_argument("--out-html", required=True, help="Output HTML path.")
    ap.add_argument("--default-stroke", type=float, default=1.65)
    args = ap.parse_args()

    wd = Path(args.work_dir)
    metas = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((wd / "inputs_4x").glob("*_meta.json"))]
    cards_html = []

    for idx, m in enumerate(metas, 1):
        stem = m["stem"]
        pad_uri = png_data_uri(Path(m["pad_png"]))
        v2_svg = read_svg_inline(wd / "method1_illustrator" / f"{stem}_ai_v2.svg", f"v2_{idx}")
        v3_svg = read_svg_inline(wd / "v3_uniform_stroke" / f"{stem}_v3_stroke.svg", f"v3_{idx}", extra_cls="v3svg")
        vt_svg = read_svg_inline(wd / "method2_vtracer" / f"{stem}_vtracer.svg", f"vt_{idx}")

        v3_meta_f = wd / "v3_uniform_stroke" / f"{stem}_v3_meta.json"
        v3_info = json.loads(v3_meta_f.read_text(encoding="utf-8")) if v3_meta_f.exists() else {}
        warn_badge = '<span class="warn">渐变预警：建议改走原始 vtracer</span>' if m.get("gradient_warning") else f"腔体 {m.get('cavity_count', 0)} 个"

        cards_html.append(
            f"""<section class="card">
              <div class="card-hdr">
                <div><span class="num">#{idx}</span><span class="cname">{html.escape(stem)}</span></div>
                <div class="cdiff">{m['orig_w']}×{m['orig_h']} px · {warn_badge}</div>
              </div>
              <div class="panels cols3">
                <div class="panel">
                  <div class="ptitle">原位图 PNG</div>
                  <div class="stage"><img class="origimg" src="{pad_uri}" alt="{html.escape(stem)}"></div>
                  <div class="pmeta"><div>{m['orig_w']}×{m['orig_h']} px</div></div>
                </div>
                <div class="panel">
                  <div class="ptitle">AI 2024 临摹（剪影版） / vtracer</div>
                  <div class="stage vec-stage" data-kind="v2_or_vt">{v2_svg if 'SVG 缺失' not in v2_svg and '>无<' not in v2_svg else vt_svg}</div>
                  <div class="pmeta"><div>{html.escape(m.get('recommended_mode', ''))}</div></div>
                </div>
                <div class="panel highlight">
                  <div class="ptitle">v3 原生等宽描边版（CV=0.0%）</div>
                  <div class="stage vec-stage" data-kind="v3_stroke">{v3_svg}</div>
                  <div class="pmeta"><div><b>{v3_info.get('path_count', '-')}</b> 路径 / <b>{v3_info.get('anchor_count', '-')}</b> 锚点 · 线宽 <b class="swval">{v3_info.get('stroke_width_pt', args.default_stroke)}</b> pt</div></div>
                </div>
              </div>
            </section>"""
        )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>fig-bio-vectorize 对比看片台</title>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; background: #F6F6F3; color: #1F1F1D; }}
header {{ position: sticky; top: 0; z-index: 20; background: #fff; border-bottom: 1px solid #E2E2DC; padding: 12px 22px; }}
h1 {{ margin: 0 0 6px; font-size: 16px; }}
.toolbar {{ display: flex; flex-wrap: wrap; gap: 12px; align-items: center; font-size: 12.5px; }}
.btn {{ padding: 5px 11px; border: 1px solid #D0D0C8; border-radius: 6px; background: #fff; cursor: pointer; }}
.btn.active {{ background: #185FA5; color: #fff; border-color: #185FA5; }}
.ctrl {{ display: inline-flex; align-items: center; gap: 6px; background: #F4F6F9; padding: 4px 10px; border-radius: 6px; border: 1px solid #DCE3EC; }}
.inspector {{ margin-left: auto; font-size: 12px; background: #F1F3F6; padding: 5px 10px; border-radius: 6px; min-width: 260px; }}
main {{ padding: 18px 22px 48px; max-width: 1450px; margin: 0 auto; }}
.card {{ background: #fff; border: 1px solid #E2E2DC; border-radius: 10px; margin-bottom: 16px; overflow: hidden; }}
.card-hdr {{ padding: 10px 14px; background: #FAFAF7; border-bottom: 1px solid #ECECE6; display: flex; justify-content: space-between; align-items: center; }}
.num {{ font-weight: 700; color: #185FA5; margin-right: 6px; }}
.cname {{ font-weight: 600; font-size: 14px; }}
.cdiff {{ font-size: 12px; color: #666; }}
.warn {{ background: #FDF1ED; color: #A33B22; padding: 2px 8px; border-radius: 99px; font-size: 11px; }}
.panels {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; padding: 12px 14px; }}
.panel {{ border: 1px solid #EAEAE4; border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; }}
.panel.highlight {{ border-color: #84B3E6; }}
.ptitle {{ padding: 6px 10px; font-size: 12px; font-weight: 600; background: #F7F7F4; border-bottom: 1px solid #EAEAE4; }}
.stage {{ height: 220px; display: flex; align-items: center; justify-content: center; overflow: auto; padding: 10px; background: #fff; }}
body.checker .stage {{
  background-image: linear-gradient(45deg, #E6E6E0 25%, transparent 25%), linear-gradient(-45deg, #E6E6E0 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, #E6E6E0 75%), linear-gradient(-45deg, transparent 75%, #E6E6E0 75%);
  background-size: 16px 16px; background-position: 0 0, 0 8px, 8px -8px, -8px 0;
}}
.stage img.origimg, .stage svg.vecsvg {{ max-width: 92%; max-height: 92%; width: auto; height: auto; transform-origin: center center; }}
body.wireframe svg.vecsvg path {{ fill: none !important; stroke: #D92B2B !important; stroke-width: 0.9px !important; vector-effect: non-scaling-stroke; }}
.pmeta {{ padding: 7px 10px; font-size: 11.5px; border-top: 1px solid #EFEFEA; background: #FCFCFA; }}
</style>
</head>
<body>
<header>
  <h1>fig-bio-vectorize 对比看片台（共 {len(metas)} 项）</h1>
  <div class="toolbar">
    <button class="btn active" id="btn-bg">底纹：透明棋盘格</button>
    <button class="btn" id="btn-wire">Ctrl+Y 线框透视</button>
    <label class="ctrl">放大：<input type="range" id="zoom" min="1" max="4" step="0.25" value="1"> <span id="zoom-val">1.0×</span></label>
    <label class="ctrl"><b>v3 实时线宽：</b><input type="range" id="sw" min="0.8" max="3.0" step="0.05" value="{args.default_stroke}"> <span id="sw-val">{args.default_stroke} pt</span></label>
    <div class="inspector" id="inspector">悬停任意矢量色块查看路径详情</div>
  </div>
</header>
<main>{''.join(cards_html)}</main>
<script>
document.body.classList.add('checker');
document.getElementById('btn-bg').addEventListener('click', (e) => {{
  const on = document.body.classList.toggle('checker'); e.target.classList.toggle('active', on);
}});
document.getElementById('btn-wire').addEventListener('click', (e) => {{
  const on = document.body.classList.toggle('wireframe'); e.target.classList.toggle('active', on);
}});
document.getElementById('zoom').addEventListener('input', (e) => {{
  const z = parseFloat(e.target.value);
  document.getElementById('zoom-val').textContent = z.toFixed(2).replace(/\\.00$/, '.0') + '×';
  document.querySelectorAll('.stage img.origimg, .stage svg.vecsvg').forEach(el => {{ el.style.transform = 'scale(' + z + ')'; }});
}});
document.getElementById('sw').addEventListener('input', (e) => {{
  const w = parseFloat(e.target.value).toFixed(2);
  document.getElementById('sw-val').textContent = w + ' pt';
  document.querySelectorAll('svg.v3svg path').forEach(p => {{ if (p.getAttribute('stroke') !== 'none') p.setAttribute('stroke-width', w); }});
  document.querySelectorAll('.swval').forEach(el => {{ el.textContent = w; }});
}});
const insp = document.getElementById('inspector');
document.querySelectorAll('.vec-stage svg path').forEach((sh, i) => {{
  sh.addEventListener('mouseenter', () => {{
    insp.textContent = (sh.getAttribute('id') || ('#'+(i+1))) + ' · fill=' + (sh.getAttribute('fill')||'none') + ' · stroke=' + (sh.getAttribute('stroke')||'none');
  }});
}});
</script>
</body>
</html>
"""
    out_p = Path(args.out_html)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(page, encoding="utf-8")
    print(f"Generated {out_p} ({out_p.stat().st_size} B)")


if __name__ == "__main__":
    main()
