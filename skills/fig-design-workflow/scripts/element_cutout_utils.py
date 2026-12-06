"""Reusable cutout and overview-collage utilities for Mode B sprite-sheet extraction.

Usage (imported by vision-a's per-figure segmentation script):
    from element_cutout_utils import (
        load_rgb,
        flood_bg_mask,
        polygon_mask,
        save_cutout,
        build_overview_grid,
    )
"""

from __future__ import annotations

import math
import os
from collections import deque
from typing import Callable, Iterable, Sequence

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage


def load_rgb(image_path: str) -> np.ndarray:
    """Load an image as an HxWx3 uint8 RGB numpy array."""
    return np.array(Image.open(image_path).convert("RGB"))


def flood_bg_mask(
    patch: np.ndarray,
    is_bg_fn: Callable[[np.ndarray], np.ndarray],
    seeds: Iterable[tuple[int, int]] | None = None,
    keep_largest_component: bool = True,
) -> np.ndarray:
    """Return a boolean foreground mask by flood-filling background from border or seeds."""
    h, w, _ = patch.shape
    bg_cand = is_bg_fn(patch)
    visited = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()

    if seeds is None:
        for x in range(w):
            for y in (0, h - 1):
                if bg_cand[y, x] and not visited[y, x]:
                    visited[y, x] = True
                    q.append((y, x))
        for y in range(h):
            for x in (0, w - 1):
                if bg_cand[y, x] and not visited[y, x]:
                    visited[y, x] = True
                    q.append((y, x))
    else:
        for sx, sy in seeds:
            if 0 <= sy < h and 0 <= sx < w and bg_cand[sy, sx] and not visited[sy, sx]:
                visited[sy, sx] = True
                q.append((sy, sx))

    while q:
        y, x = q.popleft()
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and bg_cand[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))

    fg = ~visited
    if keep_largest_component:
        labeled, n = ndimage.label(fg)
        if n > 1:
            sizes = ndimage.sum(fg, labeled, range(1, n + 1))
            fg = labeled == (int(np.argmax(sizes)) + 1)
    return fg


def polygon_mask(h: int, w: int, pts: Sequence[tuple[int, int]]) -> np.ndarray:
    """Rasterize a polygon [(x, y), ...] into an HxW boolean mask."""
    img = Image.new("L", (w, h), 0)
    ImageDraw.Draw(img).polygon(list(pts), fill=255)
    return np.array(img) > 0


def save_cutout(
    im: np.ndarray,
    box: tuple[int, int, int, int],
    fg_mask: np.ndarray,
    out_path: str,
    pad: int = 8,
    bg_rgb: tuple[int, int, int] = (255, 255, 255),
) -> dict:
    """Crop box (x0, y0, x1, y1), composite onto solid background, tight-crop + pad, and save."""
    x0, y0, x1, y1 = box
    patch = im[y0:y1, x0:x1].copy()
    canvas = np.full_like(patch, bg_rgb, dtype=np.uint8)
    canvas[fg_mask] = patch[fg_mask]

    ys, xs = np.where(fg_mask)
    if len(ys) == 0:
        raise ValueError(f"Empty foreground mask for {out_path}")
    cy0, cy1 = int(ys.min()), int(ys.max()) + 1
    cx0, cx1 = int(xs.min()), int(xs.max()) + 1
    tight = canvas[cy0:cy1, cx0:cx1]

    th, tw, _ = tight.shape
    padded = np.full((th + 2 * pad, tw + 2 * pad, 3), bg_rgb, dtype=np.uint8)
    padded[pad : pad + th, pad : pad + tw] = tight

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    Image.fromarray(padded).save(out_path)
    return {
        "file": os.path.basename(out_path),
        "path": os.path.abspath(out_path),
        "tight_w": tw,
        "tight_h": th,
        "out_w": tw + 2 * pad,
        "out_h": th + 2 * pad,
        "source_box": [x0, y0, x1, y1],
    }


def build_overview_grid(
    items: Sequence[tuple[str, str]],
    out_path: str,
    cols: int = 5,
    cell_size: int = 220,
    label_h: int = 34,
    margin: int = 16,
) -> str:
    """Build a numbered grid collage from [(label, png_path), ...] for visual verification."""
    n = len(items)
    if n == 0:
        raise ValueError("items must not be empty")
    rows = math.ceil(n / cols)
    w = cols * cell_size + (cols + 1) * margin
    h = rows * (cell_size + label_h) + (rows + 1) * margin
    sheet = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)

    for idx, (label, path) in enumerate(items):
        r, c = divmod(idx, cols)
        x0 = margin + c * (cell_size + margin)
        y0 = margin + r * (cell_size + label_h + margin)
        draw.rectangle([x0, y0, x0 + cell_size, y0 + cell_size], outline=(220, 224, 230), width=1)

        tile = Image.open(path).convert("RGB")
        tile.thumbnail((cell_size - 16, cell_size - 16), Image.Resampling.LANCZOS)
        ox = x0 + (cell_size - tile.width) // 2
        oy = y0 + (cell_size - tile.height) // 2
        sheet.paste(tile, (ox, oy))
        draw.text((x0 + 4, y0 + cell_size + 6), f"{idx + 1:02d}. {label}", fill=(40, 45, 55))

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    sheet.save(out_path)
    return os.path.abspath(out_path)
