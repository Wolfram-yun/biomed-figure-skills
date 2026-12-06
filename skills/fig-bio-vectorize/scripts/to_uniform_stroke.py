# -*- coding: utf-8 -*-
"""Convert N-cavity silhouette-stacked Illustrator SVGs into native uniform-stroke SVGs (CV=0.0%)."""
from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path


def hex_lum(h: str) -> float:
    s = h.strip().lstrip("#")
    if len(s) != 6:
        return 255.0
    return 0.299 * int(s[0:2], 16) + 0.587 * int(s[2:4], 16) + 0.114 * int(s[4:6], 16)


def path_bbox_and_anchors(d: str) -> tuple[tuple[float, float, float, float], float, int]:
    toks = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.\d+|\.\d+|\d+)(?:[eE][-+]?\d+)?", d)
    xs, ys = [], []
    cx = cy = sx = sy = 0.0
    cmd = ""
    i = 0
    anchors = 0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                cx, cy = sx, sy
            continue
        if cmd in "Mm":
            x, y = float(toks[i]), float(toks[i + 1]); i += 2
            if cmd == "m":
                x += cx; y += cy
            cx = sx = x; cy = sy = y
            xs.append(cx); ys.append(cy); anchors += 1
            cmd = "L" if cmd == "M" else "l"
        elif cmd in "Ll":
            x, y = float(toks[i]), float(toks[i + 1]); i += 2
            if cmd == "l":
                x += cx; y += cy
            cx, cy = x, y; xs.append(cx); ys.append(cy); anchors += 1
        elif cmd in "Hh":
            x = float(toks[i]); i += 1
            cx = cx + x if cmd == "h" else x
            xs.append(cx); anchors += 1
        elif cmd in "Vv":
            y = float(toks[i]); i += 1
            cy = cy + y if cmd == "v" else y
            ys.append(cy); anchors += 1
        elif cmd in "Cc":
            x1, y1, x2, y2, x, y = [float(toks[i + k]) for k in range(6)]; i += 6
            if cmd == "c":
                x1 += cx; y1 += cy; x2 += cx; y2 += cy; x += cx; y += cy
            xs.extend([cx, x1, x2, x]); ys.extend([cy, y1, y2, y])
            cx, cy = x, y; anchors += 1
        else:
            i += 1
    if not xs or not ys:
        return ((0.0, 0.0, 0.0, 0.0), 0.0, anchors)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    return ((x0, y0, x1, y1), (x1 - x0) * (y1 - y0), anchors)


def bbox_contains_center(outer: tuple[float, float, float, float], inner: tuple[float, float, float, float]) -> bool:
    cx = 0.5 * (inner[0] + inner[2])
    cy = 0.5 * (inner[1] + inner[3])
    return outer[0] <= cx <= outer[2] and outer[1] <= cy <= outer[3]


def convert_one(in_svg: Path, out_svg: Path, stroke_pt: float) -> dict:
    tree = ET.parse(in_svg)
    root = tree.getroot()
    vb = root.attrib.get("viewBox", "0 0 200 200")
    vb_parts = vb.split()
    w_str = vb_parts[2] if len(vb_parts) == 4 else "200"
    h_str = vb_parts[3] if len(vb_parts) == 4 else "200"

    darks = []
    fills = []
    for el in root.iter():
        if not el.tag.endswith("path"):
            continue
        fill = el.attrib.get("fill", "").strip()
        d = el.attrib.get("d", "").strip()
        if not fill or fill.lower() in ("none", "#ffffff") or not d:
            continue
        bbox, area, anch = path_bbox_and_anchors(d)
        rec = {"fill": fill, "d": d, "bbox": bbox, "area": area, "anchors": anch}
        if hex_lum(fill) < 95.0:
            darks.append(rec)
        else:
            fills.append(rec)

    darks.sort(key=lambda r: r["area"], reverse=True)
    fills.sort(key=lambda r: r["area"], reverse=True)

    used_fills: set[int] = set()
    emitted_paths: list[str] = []
    total_anchors = 0
    colors: list[str] = []

    for k, dk in enumerate(darks):
        best_j = None
        for j, fl in enumerate(fills):
            if j in used_fills:
                continue
            if fl["area"] <= dk["area"] * 1.05 and bbox_contains_center(dk["bbox"], fl["bbox"]):
                best_j = j
                break
        if best_j is None:
            # Fallback: largest unassigned fill smaller than dk
            for j, fl in enumerate(fills):
                if j not in used_fills and fl["area"] <= dk["area"] * 1.05:
                    best_j = j
                    break
        if best_j is None:
            continue

        used_fills.add(best_j)
        fl = fills[best_j]
        if k == 0:
            pid = "part_01_cytoplasm"
        elif k == 1:
            pid = "part_02_nucleus"
        else:
            pid = f"part_{k + 1:02d}_cavity"

        emitted_paths.append(
            f'    <path id="{pid}" fill="{fl["fill"]}" stroke="{dk["fill"]}" '
            f'stroke-width="{stroke_pt}" stroke-linejoin="round" stroke-linecap="round" d="{dk["d"]}"/>'
        )
        total_anchors += dk["anchors"]
        for c in (dk["fill"], fl["fill"]):
            if c not in colors:
                colors.append(c)

    # Preserve any borderless interior fills (e.g., granules without dark outlines) on top
    extra_idx = 0
    for j, fl in enumerate(fills):
        if j in used_fills:
            continue
        extra_idx += 1
        emitted_paths.append(
            f'    <path id="granule_{extra_idx:02d}" fill="{fl["fill"]}" stroke="none" d="{fl["d"]}"/>'
        )
        total_anchors += fl["anchors"]
        if fl["fill"] not in colors:
            colors.append(fl["fill"])

    out_svg.parent.mkdir(parents=True, exist_ok=True)
    svg_txt = (
        f'<?xml version="1.0" encoding="utf-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{w_str}" height="{h_str}" viewBox="{vb}">\n'
        f'  <g id="cell_vector">\n'
        + "\n".join(emitted_paths)
        + "\n  </g>\n</svg>\n"
    )
    out_svg.write_text(svg_txt, encoding="utf-8")

    stem = in_svg.stem[:-6] if in_svg.stem.endswith("_ai_v2") else in_svg.stem
    meta = {
        "stem": stem,
        "path_count": len(emitted_paths),
        "stroked_cavity_count": len(used_fills),
        "borderless_granule_count": extra_idx,
        "anchor_count": total_anchors,
        "stroke_width_pt": stroke_pt,
        "stroke_cv_pct": 0.0,
        "colors": colors,
        "color_count": len(colors),
        "svg_bytes": out_svg.stat().st_size,
        "svg_path": str(out_svg),
        "viewBox": vb,
    }
    (out_svg.parent / f"{stem}_v3_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def main() -> None:
    ap = argparse.ArgumentParser(description="Convert N-cavity silhouette SVGs to native uniform-stroke SVGs.")
    ap.add_argument("--input", help="Single input *_ai_v2.svg.")
    ap.add_argument("--output", help="Output *_v3_stroke.svg.")
    ap.add_argument("--work-dir", help="Batch convert all *_ai_v2.svg in <work-dir>/method1_illustrator.")
    ap.add_argument("--stroke-pt", type=float, default=1.65, help="Uniform stroke width in pt (default: 1.65).")
    args = ap.parse_args()

    if args.input and args.output:
        res = convert_one(Path(args.input), Path(args.output), args.stroke_pt)
        print(f"{res['stem']:33s} | paths={res['path_count']} | anchors={res['anchor_count']} | stroke={res['stroke_width_pt']}pt (CV=0.0%)")
        return

    if args.work_dir:
        wd = Path(args.work_dir)
        m1 = wd / "method1_illustrator"
        v3 = wd / "v3_uniform_stroke"
        results = []
        for p in sorted(m1.glob("*_ai_v2.svg")):
            stem = p.stem[:-6]
            res = convert_one(p, v3 / f"{stem}_v3_stroke.svg", args.stroke_pt)
            results.append(res)
            print(f"{res['stem']:33s} | paths={res['path_count']} | anchors={res['anchor_count']} | stroke={res['stroke_width_pt']}pt (CV=0.0%)")
        (v3 / "metrics_v3.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        return

    raise SystemExit("Provide either (--input and --output) or --work-dir.")


if __name__ == "__main__":
    main()
