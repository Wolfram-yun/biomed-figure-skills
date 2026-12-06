# -*- coding: utf-8 -*-
"""Audit Bezier stroke-width uniformity on native-stroke or silhouette-stacked SVGs."""
from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np


def sample_subpaths(d: str, sc: float = 1.0, tx: float = 0.0, ty: float = 0.0) -> list[np.ndarray]:
    toks = re.findall(r"[A-Za-z]|[-+]?(?:\d+\.\d+|\.\d+|\d+)(?:[eE][-+]?\d+)?", d)
    sps, pts = [], []
    cx = cy = sx = sy = 0.0
    cmd = ""
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                if pts:
                    pts.extend([(cx + (sx - cx) * k / 20, cy + (sy - cy) * k / 20) for k in range(1, 21)])
                    sps.append((np.array(pts) + [tx, ty]) * sc)
                    pts = []
                cx, cy = sx, sy
            continue
        if cmd in "Mm":
            if pts:
                sps.append((np.array(pts) + [tx, ty]) * sc)
                pts = []
            x, y = float(toks[i]), float(toks[i + 1]); i += 2
            if cmd == "m":
                x += cx; y += cy
            cx = sx = x; cy = sy = y; pts.append((cx, cy))
            cmd = "L" if cmd == "M" else "l"
        elif cmd in "Ll":
            x, y = float(toks[i]), float(toks[i + 1]); i += 2
            if cmd == "l":
                x += cx; y += cy
            pts.extend([(cx + (x - cx) * k / 20, cy + (y - cy) * k / 20) for k in range(1, 21)])
            cx, cy = x, y
        elif cmd in "Hh":
            x = float(toks[i]); i += 1
            nx = cx + x if cmd == "h" else x
            pts.extend([(cx + (nx - cx) * k / 20, cy) for k in range(1, 21)]); cx = nx
        elif cmd in "Vv":
            y = float(toks[i]); i += 1
            ny = cy + y if cmd == "v" else y
            pts.extend([(cx, cy + (ny - cy) * k / 20) for k in range(1, 21)]); cy = ny
        elif cmd in "Cc":
            x1, y1, x2, y2, x, y = [float(toks[i + k]) for k in range(6)]; i += 6
            if cmd == "c":
                x1 += cx; y1 += cy; x2 += cx; y2 += cy; x += cx; y += cy
            u = np.linspace(1 / 60, 1.0, 60); v = 1.0 - u
            px = v**3 * cx + 3 * v**2 * u * x1 + 3 * v * u**2 * x2 + u**3 * x
            py = v**3 * cy + 3 * v**2 * u * y1 + 3 * v * u**2 * y2 + u**3 * y
            pts.extend(zip(px, py)); cx, cy = x, y
        else:
            i += 1
    if pts:
        sps.append((np.array(pts) + [tx, ty]) * sc)
    return sps


def dist_stats(A: np.ndarray, B: np.ndarray) -> tuple[float, float, float, float]:
    ds = np.sqrt(((np.diff(A, axis=0)) ** 2).sum(1))
    s = np.concatenate([[0.0], np.cumsum(ds)])
    if s[-1] > 0:
        grid = np.linspace(0, s[-1], 600, endpoint=False)
        idx = np.clip(np.searchsorted(s, grid, side="right") - 1, 0, len(A) - 2)
        denom = np.where(ds[idx] > 0, ds[idx], 1.0)
        seg = np.where(ds[idx] > 0, (grid - s[idx]) / denom, 0.0)
        Au = A[idx] * (1 - seg[:, None]) + A[idx + 1] * seg[:, None]
    else:
        Au = A
    out = np.empty(len(Au))
    for j in range(0, len(Au), 200):
        a = Au[j : j + 200]
        out[j : j + 200] = np.sqrt(((a[:, None, :] - B[None, :, :]) ** 2).sum(2).min(1))
    p5, p50, p95 = np.percentile(out, [5, 50, 95])
    cv = float(out.std() / out.mean() * 100) if out.mean() > 0 else 0.0
    return float(p50), float(p5), float(p95), cv


def main() -> None:
    ap = argparse.ArgumentParser(description="Audit SVG stroke width uniformity.")
    ap.add_argument("--svg", required=True, help="Path to SVG file.")
    ap.add_argument("--is-vtracer", action="store_true", help="Scale coordinates by 0.25 if 4x vtracer viewBox.")
    args = ap.parse_args()

    svg_path = Path(args.svg)
    root = ET.parse(svg_path).getroot()
    paths = [el for el in root.iter() if el.tag.endswith("path")]

    # Check if native-stroke SVG
    stroked = [el for el in paths if el.attrib.get("stroke", "none") not in ("", "none") and el.attrib.get("stroke-width")]
    if stroked and len(stroked) == len([el for el in paths if el.attrib.get("stroke", "none") != "none"]):
        widths = sorted({float(el.attrib["stroke-width"]) for el in stroked})
        print(f"[NATIVE_STROKE] {svg_path.name} | paths={len(paths)} | stroked={len(stroked)} | stroke_pt={widths} | CV=0.0%")
        return

    sc = 0.25 if args.is_vtracer else 1.0
    darks, fills = [], []
    for el in paths:
        f = el.attrib.get("fill", "").strip().lower()
        if not f or f in ("none", "#ffffff"):
            continue
        m = re.search(r"translate\(([-0-9.]+)[,\s]+([-0-9.]+)\)", el.attrib.get("transform", ""))
        tx, ty = (float(m.group(1)), float(m.group(2))) if m else (0.0, 0.0)
        sps = sample_subpaths(el.attrib.get("d", ""), sc, tx, ty)
        h = f.lstrip("#")
        if len(h) != 6:
            continue
        lum = 0.299 * int(h[0:2], 16) + 0.587 * int(h[2:4], 16) + 0.114 * int(h[4:6], 16)
        (darks if lum < 95 else fills).append(sps)

    area = lambda s: (s[:, 0].max() - s[:, 0].min()) * (s[:, 1].max() - s[:, 1].min())
    if darks and len(darks[0]) >= 2:
        dr = sorted(darks, key=lambda x: area(x[0]), reverse=True)
        for k, sps in enumerate(dr):
            med, p5, p95, cv = dist_stats(sps[0], sps[1])
            print(f"[RING#{k+1}] {svg_path.name} | med={med:.2f}pt [P5={p5:.2f}~P95={p95:.2f}] | CV={cv:.1f}%")
    elif darks and fills:
        dd = sorted([x[0] for x in darks], key=area, reverse=True)
        fd = sorted([x[0] for x in fills], key=area, reverse=True)
        for k in range(min(len(dd), len(fd))):
            med, p5, p95, cv = dist_stats(dd[k], fd[k])
            print(f"[SILH#{k+1}] {svg_path.name} | med={med:.2f}pt [P5={p5:.2f}~P95={p95:.2f}] | CV={cv:.1f}%")
    else:
        print(f"[INFO] {svg_path.name}: unable to pair dark/fill rings automatically (paths={len(paths)}).")


if __name__ == "__main__":
    main()
