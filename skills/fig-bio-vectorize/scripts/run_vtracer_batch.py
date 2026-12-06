# -*- coding: utf-8 -*-
"""Offline vtracer batch script (Python 3.14 safe: passes all 13 positional arguments)."""
from __future__ import annotations

import argparse
import glob
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image
import vtracer

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def parse_rgb(color_str: str | None) -> tuple[int, int, int] | None:
    if not color_str:
        return None
    s = color_str.strip().lower()
    if s.startswith("#") and len(s) == 7:
        return (int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16))
    m = re.match(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", s)
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def get_fill(elem: ET.Element) -> str:
    fill = elem.attrib.get("fill", "")
    if not fill and "style" in elem.attrib:
        m = re.search(r"fill\s*:\s*([^;]+)", elem.attrib["style"])
        if m:
            fill = m.group(1).strip()
    return fill


def main() -> None:
    ap = argparse.ArgumentParser(description="Run offline vtracer batch and remove white bg.")
    ap.add_argument("--inputs", nargs="+", required=True, help="Input PNGs or glob patterns.")
    ap.add_argument("--out-dir", required=True, help="Output directory for SVGs.")
    ap.add_argument("--scale-down", type=float, default=4.0, help="Divide PNG width/height for logical SVG size.")
    ap.add_argument("--filter-speckle", type=int, default=16)
    ap.add_argument("--color-precision", type=int, default=6)
    ap.add_argument("--layer-difference", type=int, default=16)
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    paths: list[Path] = []
    for pat in args.inputs:
        m = glob.glob(pat)
        paths.extend(Path(x) for x in sorted(m)) if m else paths.append(Path(pat))

    pos_args = (
        "color", "stacked", "spline",
        args.filter_speckle, args.color_precision, args.layer_difference,
        60, 4.0, 10, 45, 2,
    )

    results = []
    for p in paths:
        stem = p.stem[:-9] if p.stem.endswith("_4x_clean") else p.stem
        raw_svg = out_dir / f"{stem}_vtracer_raw.svg"
        clean_svg = out_dir / f"{stem}_vtracer.svg"
        with Image.open(p) as im:
            w, h = im.size

        t0 = time.perf_counter()
        vtracer.convert_image_to_svg_py(str(p), str(raw_svg), *pos_args)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

        tree = ET.parse(raw_svg)
        root = tree.getroot()
        root.attrib["viewBox"] = f"0 0 {w} {h}"
        root.attrib["width"] = str(round(w / args.scale_down, 2))
        root.attrib["height"] = str(round(h / args.scale_down, 2))

        parent_map = {c: pr for pr in root.iter() for c in pr}
        white_removed = 0
        for el in [e for e in root.iter() if e.tag.endswith("path")]:
            rgb = parse_rgb(get_fill(el))
            if rgb and all(c >= 245 for c in rgb):
                parent_map[el].remove(el)
                white_removed += 1
        tree.write(clean_svg, encoding="utf-8", xml_declaration=True)

        clean_paths = [e for e in root.iter() if e.tag.endswith("path")]
        results.append({
            "stem": stem,
            "clean_path_count": len(clean_paths),
            "white_paths_removed": white_removed,
            "elapsed_ms": elapsed_ms,
            "svg_bytes": clean_svg.stat().st_size,
            "clean_svg": str(clean_svg),
        })
        print(f"{stem:33s} | paths={len(clean_paths):2d} | -white={white_removed} | {elapsed_ms} ms")

    (out_dir / "metrics_vtracer.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
