# -*- coding: utf-8 -*-
"""Generalized 4x smooth upscale + N-cavity topological color purification + gradient warning."""
from __future__ import annotations

import argparse
import glob
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def smooth_mask(mask_bool: np.ndarray, radius: float) -> np.ndarray:
    if radius <= 0:
        return mask_bool
    im = Image.fromarray((mask_bool.astype(np.uint8) * 255), mode="L")
    sm = im.filter(ImageFilter.GaussianBlur(radius=radius))
    return np.asarray(sm) >= 128


def erode_mask(mask_bool: np.ndarray, size: int = 7) -> np.ndarray:
    im = Image.fromarray((mask_bool.astype(np.uint8) * 255), mode="L")
    er = im.filter(ImageFilter.MinFilter(size=size))
    return np.asarray(er) >= 128


def label_interior_components(dark_mask: np.ndarray, max_comps: int = 48) -> tuple[np.ndarray, list[dict], bool]:
    """C-fast PIL.ImageDraw.floodfill labeling for exterior bg and closed ~dark cavities (with fragmentation cap)."""
    h, w = dark_mask.shape
    canvas = np.zeros((h, w, 3), dtype=np.uint8)
    canvas[~dark_mask] = (255, 255, 255)
    im = Image.fromarray(canvas, mode="RGB")

    ImageDraw.floodfill(im, (0, 0), (1, 1, 1), thresh=0)
    arr = np.asarray(im)
    bg_mask = (arr[:, :, 0] == 1) & (arr[:, :, 1] == 1) & (arr[:, :, 2] == 1)

    comps = []
    cid = 2
    fragmented = False
    while True:
        unlabeled = (arr[:, :, 0] == 255) & (arr[:, :, 1] == 255) & (arr[:, :, 2] == 255)
        ys, xs = np.where(unlabeled)
        if len(ys) == 0:
            break
        if len(comps) >= max_comps:
            fragmented = True
            break
        col = ((cid >> 16) & 0xFF, (cid >> 8) & 0xFF, cid & 0xFF)
        if col in ((0, 0, 0), (1, 1, 1), (255, 255, 255)):
            cid += 1
            continue
        ImageDraw.floodfill(im, (int(xs[0]), int(ys[0])), col, thresh=0)
        arr = np.asarray(im)
        m = (arr[:, :, 0] == col[0]) & (arr[:, :, 1] == col[1]) & (arr[:, :, 2] == col[2])
        comps.append({"cid": cid, "area": int(m.sum()), "mask": m})
        cid += 1
    return bg_mask, comps, fragmented


def median_core_rgb(rgb_arr: np.ndarray, mask: np.ndarray, darkest_half: bool = False) -> tuple[int, int, int]:
    pts = rgb_arr[mask]
    if len(pts) == 0:
        return (0, 0, 0)
    if darkest_half and len(pts) > 20:
        lum = 0.299 * pts[:, 0] + 0.587 * pts[:, 1] + 0.114 * pts[:, 2]
        thresh = np.percentile(lum, 50)
        core = pts[lum <= thresh]
        if len(core) > 0:
            pts = core
    med = np.median(pts, axis=0)
    return (int(round(med[0])), int(round(med[1])), int(round(med[2])))


def cluster_cavity_colors(
    major_comps: list[dict], rgb_arr: np.ndarray, merge_dist: float
) -> list[tuple[int, int, int]]:
    """Assign each major cavity its core median RGB, merging near-identical shades."""
    raw_rgbs = []
    for c in major_comps:
        core = erode_mask(c["mask"], size=5)
        use_mask = core if int(core.sum()) >= 16 else c["mask"]
        raw_rgbs.append(median_core_rgb(rgb_arr, use_mask))

    clusters: list[list[int]] = []
    for idx, col in enumerate(raw_rgbs):
        placed = False
        for cl in clusters:
            ref = raw_rgbs[cl[0]]
            dist = float(np.sqrt(sum((a - b) ** 2 for a, b in zip(col, ref))))
            if dist <= merge_dist:
                cl.append(idx)
                placed = True
                break
        if not placed:
            clusters.append([idx])

    merged = list(raw_rgbs)
    for cl in clusters:
        avg = tuple(
            int(round(np.mean([raw_rgbs[k][ch] for k in cl]))) for ch in range(3)
        )
        for k in cl:
            merged[k] = avg  # type: ignore[assignment]
    return merged


def detect_gradient(rgb_arr: np.ndarray, major_comps: list[dict], bg_mask: np.ndarray) -> tuple[bool, dict]:
    """Detect non-flat shading/gradients inside cavity cores or foreground."""
    lum = 0.299 * rgb_arr[:, :, 0] + 0.587 * rgb_arr[:, :, 1] + 0.114 * rgb_arr[:, :, 2]
    max_std = 0.0
    max_p90_p10 = 0.0
    if major_comps:
        for c in major_comps:
            core = erode_mask(c["mask"], size=7)
            if int(core.sum()) < 30:
                continue
            vals = lum[core]
            std = float(vals.std())
            p10, p90 = np.percentile(vals, [10, 90])
            max_std = max(max_std, std)
            max_p90_p10 = max(max_p90_p10, float(p90 - p10))
    else:
        fg_core = erode_mask(~bg_mask, size=7)
        if int(fg_core.sum()) >= 30:
            vals = lum[fg_core]
            max_std = float(vals.std())
            p10, p90 = np.percentile(vals, [10, 90])
            max_p90_p10 = float(p90 - p10)

    warn = (max_std > 12.0) or (max_p90_p10 > 24.0)
    return warn, {"max_core_lum_std": round(max_std, 2), "max_core_p90_p10": round(max_p90_p10, 2)}


def process_one(
    src_path: Path,
    out_dir: Path,
    scale: int,
    pad: int,
    min_cavity_px: int,
    color_merge_dist: float,
    force_flat: bool,
    t_override: int | None,
) -> dict:
    in_pad_dir = out_dir / "inputs"
    in_4x_dir = out_dir / "inputs_4x"
    in_pad_dir.mkdir(parents=True, exist_ok=True)
    in_4x_dir.mkdir(parents=True, exist_ok=True)

    stem = src_path.stem
    with Image.open(src_path) as im:
        orig_w, orig_h = im.size
        rgba = im.convert("RGBA")
        canvas = Image.new("RGBA", (orig_w + pad * 2, orig_h + pad * 2), (255, 255, 255, 255))
        canvas.paste(rgba, (pad, pad), rgba)
        pad_rgb = canvas.convert("RGB")
        pad_w, pad_h = pad_rgb.size
        pad_png = in_pad_dir / f"{stem}_pad.png"
        pad_rgb.save(pad_png, format="PNG")

        # Fast precheck on <=360px thumbnail so large 1024px+ images never stall floodfill
        pre_im = pad_rgb.copy()
        pre_im.thumbnail((360, 360), Image.Resampling.BILINEAR)
        arr1 = np.asarray(pre_im, dtype=np.uint8)
        lum1 = 0.299 * arr1[:, :, 0] + 0.587 * arr1[:, :, 1] + 0.114 * arr1[:, :, 2]
        pre_scale = pre_im.width / float(pad_w)
        min_pre_area = max(6, int(min_cavity_px * (pre_scale / float(scale)) ** 2))

        bg1, clist1, frag1 = label_interior_components(lum1 < 120, max_comps=48)
        major1 = [c for c in clist1 if c["area"] >= min_pre_area]
        if (frag1 or not major1) and not force_flat:
            bg1_b, clist1_b, frag1_b = label_interior_components(lum1 < 138, max_comps=48)
            major1_b = [c for c in clist1_b if c["area"] >= min_pre_area]
            if not frag1_b and major1_b:
                bg1, major1, frag1 = bg1_b, major1_b, frag1_b

        eff_scale = max(1, min(scale, 1400 // max(pad_w, pad_h)))
        w4, h4 = pad_w * eff_scale, pad_h * eff_scale

        if (frag1 or not major1) and not force_flat:
            fg1_bg, _, _ = label_interior_components(lum1 < 245, max_comps=4)
            _, grad1_stats = detect_gradient(arr1, [], fg1_bg)
            meta = {
                "stem": stem,
                "src_png": str(src_path),
                "pad_png": str(pad_png),
                "orig_w": orig_w,
                "orig_h": orig_h,
                "pad": pad,
                "pad_w": pad_w,
                "pad_h": pad_h,
                "scale": eff_scale,
                "requested_scale": scale,
                "w4": w4,
                "h4": h4,
                "t_dark": None,
                "cavity_count": 0,
                "gradient_warning": True,
                "gradient_stats": grad1_stats,
                "recommended_mode": "vtracer_raw_or_manual",
                "status": "WARN_GRADIENT_OR_NO_OUTLINE",
            }
            (in_4x_dir / f"{stem}_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            return meta

        grad1, grad1_stats = detect_gradient(arr1, major1, bg1)
        if grad1 and not force_flat:
            meta = {
                "stem": stem,
                "src_png": str(src_path),
                "pad_png": str(pad_png),
                "orig_w": orig_w,
                "orig_h": orig_h,
                "pad": pad,
                "pad_w": pad_w,
                "pad_h": pad_h,
                "scale": eff_scale,
                "requested_scale": scale,
                "w4": w4,
                "h4": h4,
                "t_dark": None,
                "cavity_count": len(major1),
                "gradient_warning": True,
                "gradient_stats": grad1_stats,
                "recommended_mode": "vtracer_raw_or_manual",
                "status": "WARN_GRADIENT_PRECHECK",
            }
            (in_4x_dir / f"{stem}_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            return meta

        up = pad_rgb.resize((w4, h4), Image.Resampling.LANCZOS) if eff_scale > 1 else pad_rgb

    arr = np.asarray(up, dtype=np.uint8)
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    t_candidates = (t_override,) if t_override is not None else (108, 114, 120, 126, 132, 138)
    chosen_t = None
    bg_mask = None
    dark_mask = None
    comps = None
    for t_dark in t_candidates:
        dmask = lum < t_dark
        bmask, clist, fragmented = label_interior_components(dmask, max_comps=48)
        major = [c for c in clist if c["area"] >= min_cavity_px]
        interior_area = sum(c["area"] for c in major)
        if len(major) >= 1 and interior_area >= 0.03 * (w4 * h4) and not fragmented:
            chosen_t = t_dark
            bg_mask = bmask
            dark_mask = dmask
            comps = clist
            break

    if chosen_t is None or bg_mask is None or dark_mask is None or comps is None:
        # Fallback: no closed dark outline detected -> run gradient check on foreground
        fg_bmask, _, _ = label_interior_components(lum < 245, max_comps=8)
        grad_warn, grad_stats = detect_gradient(arr, [], fg_bmask)
        meta = {
            "stem": stem,
            "src_png": str(src_path),
            "pad_png": str(pad_png),
            "orig_w": orig_w,
            "orig_h": orig_h,
            "pad": pad,
            "pad_w": pad_w,
            "pad_h": pad_h,
            "scale": eff_scale,
            "requested_scale": scale,
            "w4": w4,
            "h4": h4,
            "t_dark": None,
            "cavity_count": 0,
            "gradient_warning": True,
            "gradient_stats": grad_stats,
            "recommended_mode": "vtracer_raw_or_manual",
            "status": "WARN_NO_CLOSED_OUTLINE",
        }
        (in_4x_dir / f"{stem}_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return meta

    major = sorted([c for c in comps if c["area"] >= min_cavity_px], key=lambda c: c["area"], reverse=True)
    grad_warn, grad_stats = detect_gradient(arr, major, bg_mask)

    if grad_warn and not force_flat:
        meta = {
            "stem": stem,
            "src_png": str(src_path),
            "pad_png": str(pad_png),
            "orig_w": orig_w,
            "orig_h": orig_h,
            "pad": pad,
            "pad_w": pad_w,
            "pad_h": pad_h,
            "scale": eff_scale,
            "requested_scale": scale,
            "w4": w4,
            "h4": h4,
            "t_dark": chosen_t,
            "cavity_count": len(major),
            "gradient_warning": True,
            "gradient_stats": grad_stats,
            "recommended_mode": "vtracer_raw_or_manual",
            "status": "WARN_GRADIENT_DETECTED",
        }
        (in_4x_dir / f"{stem}_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return meta

    c_outline = median_core_rgb(arr, dark_mask, darkest_half=True)
    cavity_rgbs = cluster_cavity_colors(major, arr, color_merge_dist)

    # Merge tiny pinched tip compartments into nearest major cavity by color
    major_masks = [c["mask"].copy() for c in major]
    for c in comps:
        if c["area"] >= min_cavity_px or c["area"] < 16:
            continue
        crgb = median_core_rgb(arr, c["mask"])
        best_idx = min(
            range(len(cavity_rgbs)),
            key=lambda idx: sum((a - b) ** 2 for a, b in zip(crgb, cavity_rgbs[idx])),
        )
        major_masks[best_idx] |= c["mask"]

    m_cell_outer = smooth_mask(~bg_mask, radius=1.2)
    out_arr = np.full((h4, w4, 3), 255, dtype=np.uint8)
    out_arr[m_cell_outer] = c_outline

    for idx, (m_cav, col) in enumerate(zip(major_masks, cavity_rgbs)):
        rad = 0.8 if idx == 0 else 1.0
        sm = smooth_mask(m_cav, radius=rad)
        out_arr[sm] = col

    out_im = Image.fromarray(out_arr, mode="RGB")
    clean_4x_png = in_4x_dir / f"{stem}_4x_clean.png"
    out_im.save(clean_4x_png, format="PNG")

    unique_cols = sorted(rgb_to_hex(tuple(int(v) for v in c)) for _, c in out_im.getcolors(maxcolors=256))
    meta = {
        "stem": stem,
        "src_png": str(src_path),
        "pad_png": str(pad_png),
        "clean_4x_png": str(clean_4x_png),
        "orig_w": orig_w,
        "orig_h": orig_h,
        "pad": pad,
        "pad_w": pad_w,
        "pad_h": pad_h,
        "scale": eff_scale,
        "requested_scale": scale,
        "w4": w4,
        "h4": h4,
        "t_dark": chosen_t,
        "cavity_count": len(major),
        "gradient_warning": grad_warn,
        "gradient_stats": grad_stats,
        "color_outline": rgb_to_hex(c_outline),
        "cavity_colors": [rgb_to_hex(c) for c in cavity_rgbs],
        "unique_colors": unique_cols,
        "unique_color_count": len(unique_cols),
        "recommended_mode": "illustrator_and_uniform_stroke",
        "status": "OK",
    }
    (in_4x_dir / f"{stem}_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for cand in (
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\msyh.ttc",
    ):
        p = Path(cand)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def build_contact_sheet(results: list[dict], out_path: Path, cols: int = 2) -> Path:
    """Render a crisp 2-column side-by-side QC contact sheet [Orig Pad | 4x Clean]."""
    cols = max(1, cols)
    rows = (len(results) + cols - 1) // cols
    box_sz = 240
    inner_pad = 10
    hdr_h = 32
    sub_h = 20
    tile_pad = 12
    tile_w = tile_pad * 2 + box_sz * 2 + inner_pad
    tile_h = hdr_h + sub_h + box_sz + tile_pad
    gap = 14
    sheet_pad = 16

    sheet_w = sheet_pad * 2 + cols * tile_w + (cols - 1) * gap
    sheet_h = sheet_pad * 2 + rows * tile_h + (rows - 1) * gap
    sheet = Image.new("RGB", (sheet_w, sheet_h), (247, 248, 250))
    draw = ImageDraw.Draw(sheet)
    font_hdr = _load_font(14)
    font_sub = _load_font(12)

    for idx, meta in enumerate(results):
        r = idx // cols
        c = idx % cols
        tx = sheet_pad + c * (tile_w + gap)
        ty = sheet_pad + r * (tile_h + gap)
        is_warn = bool(meta.get("gradient_warning")) or meta.get("status") != "OK"

        border_col = (217, 83, 79) if is_warn else (203, 213, 225)
        hdr_bg = (253, 236, 234) if is_warn else (232, 245, 233)
        hdr_fg = (153, 35, 35) if is_warn else (30, 90, 48)

        draw.rectangle([tx, ty, tx + tile_w, ty + tile_h], fill=(255, 255, 255), outline=border_col, width=2 if is_warn else 1)
        draw.rectangle([tx + 1, ty + 1, tx + tile_w - 1, ty + hdr_h], fill=hdr_bg)

        stem = meta.get("stem", "")
        stem_short = stem if len(stem) <= 24 else stem[:21] + "..."
        t_val = meta.get("t_dark")
        t_txt = str(t_val) if t_val is not None else "-"
        hdr_txt = f"#{idx + 1} {stem_short} | {meta.get('status', '')} | cav={meta.get('cavity_count', 0)} | T={t_txt}"
        draw.text((tx + 10, ty + 7), hdr_txt, fill=hdr_fg, font=font_hdr)

        left_x = tx + tile_pad
        right_x = tx + tile_pad + box_sz + inner_pad
        box_y = ty + hdr_h + sub_h
        draw.text((left_x + 4, ty + hdr_h + 3), "Orig Pad", fill=(71, 85, 105), font=font_sub)
        draw.text((right_x + 4, ty + hdr_h + 3), "4x Clean", fill=(71, 85, 105), font=font_sub)

        for bx, key, miss_txt in (
            (left_x, "pad_png", "Missing Pad"),
            (right_x, "clean_4x_png", "WARN: skipped"),
        ):
            img_p_str = meta.get(key)
            if img_p_str and Path(img_p_str).exists():
                draw.rectangle([bx, box_y, bx + box_sz, box_y + box_sz], fill=(255, 255, 255), outline=(208, 215, 222))
                with Image.open(img_p_str) as im:
                    rgb = im.convert("RGB")
                    rgb.thumbnail((box_sz - 8, box_sz - 8), Image.Resampling.LANCZOS)
                    px = bx + (box_sz - rgb.width) // 2
                    py = box_y + (box_sz - rgb.height) // 2
                    sheet.paste(rgb, (px, py))
            else:
                draw.rectangle([bx, box_y, bx + box_sz, box_y + box_sz], fill=(253, 241, 237), outline=(224, 150, 140))
                draw.text((bx + 68, box_y + box_sz // 2 - 8), miss_txt, fill=(163, 59, 34), font=font_hdr)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG")
    return out_path


def merge_manifest(out_dir: Path) -> Path:
    in_4x_dir = out_dir / "inputs_4x"
    metas = []
    for p in sorted(in_4x_dir.glob("*_meta.json")):
        metas.append(json.loads(p.read_text(encoding="utf-8")))
    m_path = in_4x_dir / "manifest_4x.json"
    m_path.write_text(json.dumps(metas, ensure_ascii=False, indent=2), encoding="utf-8")
    return m_path


def main() -> None:
    ap = argparse.ArgumentParser(description="4x Lanczos upscale + N-cavity topological purification.")
    ap.add_argument("--inputs", nargs="*", default=[], help="Input PNG file(s) or glob patterns.")
    ap.add_argument("--out-dir", required=True, help="Isolated output working directory.")
    ap.add_argument("--scale", type=int, default=4, help="Upscale factor (default: 4).")
    ap.add_argument("--pad", type=int, default=16, help="White padding in 1x px (default: 16).")
    ap.add_argument("--min-cavity-px", type=int, default=64, help="Min 4x pixel area for major cavities.")
    ap.add_argument("--color-merge-dist", type=float, default=18.0, help="RGB distance to merge identical cavities.")
    ap.add_argument("--t-dark", type=int, default=None, help="Optional fixed luminance threshold.")
    ap.add_argument("--force-flat", action="store_true", help="Purify even if gradient_warning is triggered.")
    ap.add_argument("--merge-manifest", action="store_true", help="Merge all *_meta.json in out-dir into manifest_4x.json.")
    ap.add_argument("--contact-sheet", default=None, help="Optional PNG path for a 2-column side-by-side QC contact sheet.")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    paths: list[Path] = []
    for pat in args.inputs:
        matched = glob.glob(pat)
        if matched:
            paths.extend(Path(m) for m in sorted(matched))
        else:
            p = Path(pat)
            if p.exists():
                paths.append(p)
            else:
                raise FileNotFoundError(f"Input not found: {pat}")

    results = []
    for p in paths:
        res = process_one(
            p, out_dir, args.scale, args.pad, args.min_cavity_px,
            args.color_merge_dist, args.force_flat, args.t_dark
        )
        results.append(res)
        print(
            f"[{res['status']:22s}] {res['stem']:34s} | cavities={res['cavity_count']} "
            f"| grad_warn={res['gradient_warning']} ({res['gradient_stats']}) | T={res['t_dark']}"
        )

    if args.contact_sheet and results:
        cs = build_contact_sheet(results, Path(args.contact_sheet))
        print(f"Contact sheet: {cs}")

    if args.merge_manifest or len(paths) > 1:
        mp = merge_manifest(out_dir)
        print(f"Merged manifest: {mp}")


if __name__ == "__main__":
    main()
