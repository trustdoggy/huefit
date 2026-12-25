"""Colour intelligence for HueFit.

Pure-python + numpy/Pillow colour science:
  * sRGB <-> CIELAB (D65)
  * CIEDE2000 colour difference
  * k-means dominant-colour extraction from garment photos
  * skin / hair sampling from a portrait photo -> seasonal colour profile (estimate)
  * garment palette-match scoring against a season palette
"""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np
from PIL import Image

from .seasons import SEASON_BY_ID, SEASONS

# --------------------------------------------------------------------------
# Colour space conversions
# --------------------------------------------------------------------------

_D65 = np.array([0.95047, 1.0, 1.08883])


def _srgb_to_linear(c: np.ndarray) -> np.ndarray:
    c = np.asarray(c, dtype=np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def rgb_to_lab(rgb: Iterable[float]) -> np.ndarray:
    """sRGB (0-255) -> CIELAB array shape (3,)."""
    lin = _srgb_to_linear(np.asarray(list(rgb), dtype=np.float64))
    # sRGB -> XYZ (D65)
    m = np.array(
        [
            [0.4124564, 0.3575761, 0.1804375],
            [0.2126729, 0.7151522, 0.0721750],
            [0.0193339, 0.1191920, 0.9503041],
        ]
    )
    xyz = m @ lin / _D65
    eps = 216 / 24389
    kap = 24389 / 27
    f = np.where(xyz > eps, np.cbrt(xyz), (kap * xyz + 16) / 116)
    L = 116 * f[1] - 16
    a = 500 * (f[0] - f[1])
    b = 200 * (f[1] - f[2])
    return np.array([L, a, b])


def lab_to_rgb(lab: Iterable[float]) -> tuple[int, int, int]:
    """CIELAB -> sRGB (0-255) clipped and rounded."""
    L, a, b = np.asarray(list(lab), dtype=np.float64)
    fy = (L + 16) / 116
    fx = fy + a / 500
    fz = fy - b / 200
    eps = 216 / 24389
    kap = 24389 / 27

    def inv(f):
        f3 = f**3
        return np.where(f3 > eps, f3, (116 * f - 16) / kap)

    xyz = np.array([inv(fx), inv(fy), inv(fz)]) * _D65
    m = np.array(
        [
            [3.2404542, -1.5371385, -0.4985314],
            [-0.9692660, 1.8760108, 0.0415560],
            [0.0556434, -0.2040259, 1.0572252],
        ]
    )
    lin = m @ xyz
    lin = np.clip(lin, 0, 1)
    srgb = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
    return tuple(int(round(float(v) * 255)) for v in srgb)


def rgb_to_hex(rgb: Iterable[float]) -> str:
    r, g, b = [int(max(0, min(255, round(float(v))))) for v in rgb]
    return f"#{r:02X}{g:02X}{b:02X}"


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.strip().lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def hex_to_lab(value: str) -> np.ndarray:
    return rgb_to_lab(hex_to_rgb(value))


def ciede2000(lab1: Iterable[float], lab2: Iterable[float]) -> float:
    """CIEDE2000 colour difference (Sharma et al. 2005 formulation)."""
    L1, a1, b1 = [float(x) for x in lab1]
    L2, a2, b2 = [float(x) for x in lab2]

    C1 = math.hypot(a1, b1)
    C2 = math.hypot(a2, b2)
    Cbar = (C1 + C2) / 2.0

    G = 0.5 * (1 - math.sqrt(Cbar**7 / (Cbar**7 + 25**7)))
    a1p = (1 + G) * a1
    a2p = (1 + G) * a2
    C1p = math.hypot(a1p, b1)
    C2p = math.hypot(a2p, b2)

    def hp(b, ap):
        if b == 0 and ap == 0:
            return 0.0
        h = math.degrees(math.atan2(b, ap))
        return h + 360 if h < 0 else h

    h1p = hp(b1, a1p)
    h2p = hp(b2, a2p)

    dLp = L2 - L1
    dCp = C2p - C1p
    if C1p * C2p == 0:
        dhp = 0.0
    elif abs(h2p - h1p) <= 180:
        dhp = h2p - h1p
    elif h2p - h1p > 180:
        dhp = h2p - h1p - 360
    else:
        dhp = h2p - h1p + 360
    dHp = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp / 2.0))

    Lbarp = (L1 + L2) / 2.0
    Cbarp = (C1p + C2p) / 2.0
    if C1p * C2p == 0:
        hbarp = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hbarp = (h1p + h2p) / 2.0
    elif h1p + h2p < 360:
        hbarp = (h1p + h2p + 360) / 2.0
    else:
        hbarp = (h1p + h2p - 360) / 2.0

    T = (
        1
        - 0.17 * math.cos(math.radians(hbarp - 30))
        + 0.24 * math.cos(math.radians(2 * hbarp))
        + 0.32 * math.cos(math.radians(3 * hbarp + 6))
        - 0.20 * math.cos(math.radians(4 * hbarp - 63))
    )
    dtheta = 30 * math.exp(-(((hbarp - 275) / 25) ** 2))
    Rc = 2 * math.sqrt(Cbarp**7 / (Cbarp**7 + 25**7))
    Sl = 1 + (0.015 * (Lbarp - 50) ** 2) / math.sqrt(20 + (Lbarp - 50) ** 2)
    Sc = 1 + 0.045 * Cbarp
    Sh = 1 + 0.015 * Cbarp * T
    Rt = -math.sin(math.radians(2 * dtheta)) * Rc

    return math.sqrt(
        (dLp / Sl) ** 2
        + (dCp / Sc) ** 2
        + (dHp / Sh) ** 2
        + Rt * (dCp / Sc) * (dHp / Sh)
    )


# --------------------------------------------------------------------------
# Dominant colours
# --------------------------------------------------------------------------


def _kmeans_lab(points: np.ndarray, k: int, iters: int = 14, seed: int = 7) -> tuple[np.ndarray, np.ndarray]:
    """Deterministic k-means++ in Lab space. Returns (centers (k,3), counts (k,))."""
    rng = np.random.default_rng(seed)
    n = len(points)
    if n == 0:
        return np.zeros((0, 3)), np.zeros((0,), dtype=int)
    k = min(k, n)
    # k-means++ init
    centers = [points[rng.integers(0, n)]]
    for _ in range(1, k):
        d = np.min(
            np.stack([np.sum((points - c) ** 2, axis=1) for c in centers], axis=0), axis=0
        )
        total = d.sum()
        if total <= 0:
            centers.append(points[rng.integers(0, n)])
        else:
            probs = d / total
            centers.append(points[rng.choice(n, p=probs)])
    centers = np.array(centers, dtype=np.float64)
    labels = np.zeros(n, dtype=int)
    for _ in range(iters):
        dists = np.stack(
            [np.sum((points - c) ** 2, axis=1) for c in centers], axis=0
        )
        labels = np.argmin(dists, axis=0)
        new_centers = centers.copy()
        for j in range(k):
            mask = labels == j
            if np.any(mask):
                new_centers[j] = points[mask].mean(axis=0)
        if np.allclose(new_centers, centers, atol=1e-3):
            centers = new_centers
            break
        centers = new_centers
    counts = np.array([int(np.sum(labels == j)) for j in range(k)])
    return centers, counts


def _image_pixels(img: Image.Image, size: int = 96) -> np.ndarray:
    """Downsample and return array (N,3) of sRGB floats."""
    im = img.convert("RGB")
    im.thumbnail((size, size))
    arr = np.asarray(im, dtype=np.float64).reshape(-1, 3)
    return arr


def _srgb_array_to_lab(arr: np.ndarray) -> np.ndarray:
    arr = np.asarray(arr, dtype=np.float64)
    lin = _srgb_to_linear(arr)
    m = np.array(
        [
            [0.4124564, 0.3575761, 0.1804375],
            [0.2126729, 0.7151522, 0.0721750],
            [0.0193339, 0.1191920, 0.9503041],
        ]
    )
    xyz = (lin @ m.T) / _D65
    eps = 216 / 24389
    kap = 24389 / 27
    f = np.where(xyz > eps, np.cbrt(xyz), (kap * xyz + 16) / 116)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def _background_lab(img: Image.Image) -> np.ndarray:
    """Median Lab of the image border, used to drop studio-background pixels."""
    arr = np.asarray(img.convert("RGB"), dtype=np.float64)
    h, w, _ = arr.shape
    b = max(2, min(h, w) // 40)
    border = np.concatenate(
        [
            arr[:b, :, :].reshape(-1, 3),
            arr[-b:, :, :].reshape(-1, 3),
            arr[:, :b, :].reshape(-1, 3),
            arr[:, -b:, :].reshape(-1, 3),
        ]
    )
    med = np.median(border, axis=0)
    return rgb_to_lab(med)


def dominant_colors(
    img: Image.Image, k: int = 3, background_delta_e: float = 9.0, sample: int = 4000
) -> list[dict]:
    """Extract the garment's dominant colours, ignoring the studio background.

    Returns a list of dicts: {"hex", "rgb", "lab": [L,a,b], "share"} sorted by share.
    """
    arr = _image_pixels(img, size=140)
    fg_lab = _background_lab(img)

    # Subsample deterministically for speed
    if len(arr) > sample:
        idx = np.linspace(0, len(arr) - 1, sample).astype(int)
        arr = arr[idx]
    labs = _srgb_array_to_lab(arr)

    # Drop background-like pixels (close to border colour)
    d = np.array([ciede2000(l, fg_lab) for l in labs])
    mask = d > background_delta_e
    kept = labs[mask]
    kept_rgb = arr[mask]
    if len(kept) < 30:  # fallback: use everything
        kept = labs
        kept_rgb = arr
    # Light de-noising: drop near-pure-white noise pixels
    centers, counts = _kmeans_lab(kept, k=k, seed=11)

    # Attach the mean original RGB per cluster so the hex matches the source
    dists = np.stack([np.sum((kept - c) ** 2, axis=1) for c in centers], axis=0)
    labels = np.argmin(dists, axis=0)
    out = []
    total = counts.sum() or 1
    for j in range(len(centers)):
        m = labels == j
        if not np.any(m):
            continue
        mean_rgb = kept_rgb[m].mean(axis=0)
        out.append(
            {
                "hex": rgb_to_hex(mean_rgb),
                "rgb": [int(round(v)) for v in mean_rgb],
                "lab": [round(float(x), 2) for x in centers[j]],
                "share": round(float(counts[j]) / total, 3),
            }
        )
    out.sort(key=lambda c: -c["share"])
    return out


# --------------------------------------------------------------------------
# Seasonal profile from a portrait photo (estimate)
# --------------------------------------------------------------------------


def _skin_mask_lab(labs: np.ndarray) -> np.ndarray:
    """Skin-like pixels in CIELAB: warm hue (25-80 deg), moderate chroma, mid lightness."""
    L, a, b = labs[..., 0], labs[..., 1], labs[..., 2]
    C = np.sqrt(a * a + b * b)
    hue = np.degrees(np.arctan2(b, a))
    return (L >= 25) & (L <= 85) & (a >= 4) & (a <= 30) & (b >= 6) & (b <= 34) & (C >= 8) & (C <= 46) & (hue >= 25) & (hue <= 80)


def _season_from_traits(undertone: str, depth: str, contrast: str) -> str:
    if undertone == "warm":
        if depth == "light":
            return "light-spring"
        if depth == "deep":
            return "deep-autumn"
        return "soft-autumn" if contrast == "low" else "warm-autumn"
    if undertone == "cool":
        if depth == "light":
            return "light-summer"
        if depth == "deep":
            return "deep-winter" if contrast == "high" else "cool-winter"
        if contrast == "low":
            return "soft-summer"
        if contrast == "high":
            return "clear-winter"
        return "cool-summer"
    # neutral
    if depth == "light":
        return "light-spring"
    if depth == "deep":
        return "deep-autumn"
    return "soft-summer" if contrast == "low" else "soft-autumn"


def analyse_portrait(img: Image.Image) -> dict:
    """Estimate a seasonal colour profile from a portrait photo.

    Heuristics (clearly surfaced as an estimate in the UI):
      * skin: median Lab of YCbCr skin pixels in the upper 55% of the photo
      * undertone: skin Lab hue angle (warm >= 56 deg, cool <= 47 deg, else neutral)
      * depth: skin lightness (light >= 62, deep < 48)
      * contrast: |skin L - hair L| with hair sampled from dark pixels in the top 45%
    """
    im = img.convert("RGB")
    im.thumbnail((360, 360))
    arr = np.asarray(im, dtype=np.float64)
    h, w, _ = arr.shape

    # Face region: upper-centre of a portrait (works for full-length and close-ups).
    boxes = [
        (0.22, 0.78, 0.02, 0.36),
        (0.10, 0.90, 0.00, 0.55),
        (0.00, 1.00, 0.00, 0.70),
    ]
    skin_med = None
    skin_count = 0
    region_px = 1
    for (x0, x1, y0, y1) in boxes:
        region = arr[int(h * y0) : int(h * y1), int(w * x0) : int(w * x1), :].reshape(-1, 3)
        region_px = max(1, len(region))
        labs = _srgb_array_to_lab(region)
        m = _skin_mask_lab(labs)
        cnt = int(m.sum())
        if cnt >= 60:
            skin_med = np.median(labs[m], axis=0)
            skin_count = cnt
            break
    found_skin = skin_med is not None
    if skin_med is None:
        # No clear skin: fall back to the overall photo so the user still gets a starting point.
        skin_med = np.median(_srgb_array_to_lab(arr.reshape(-1, 3)), axis=0)
        skin_count = 0

    L, a, b = [float(x) for x in skin_med]
    hue_deg = math.degrees(math.atan2(b, a)) if (a or b) else 0.0

    if hue_deg >= 56:
        undertone = "warm"
    elif hue_deg <= 47:
        undertone = "cool"
    else:
        undertone = "neutral"

    if L >= 62:
        depth = "light"
    elif L < 48:
        depth = "deep"
    else:
        depth = "medium"

    # Hair: dark, low-chroma pixels in the upper part of the photo, outside skin.
    top_region = arr[: int(h * 0.22), :, :].reshape(-1, 3)
    top_labs = _srgb_array_to_lab(top_region)
    hair_mask = (top_labs[:, 0] < 55) & (np.sqrt(top_labs[:, 1] ** 2 + top_labs[:, 2] ** 2) < 18)
    hair_L = None
    if int(hair_mask.sum()) >= 40:
        hair_L = float(np.median(top_labs[hair_mask][:, 0]))
        dl = abs(L - hair_L)
        contrast = "high" if dl >= 38 else ("low" if dl <= 22 else "medium")
    else:
        contrast = "medium"

    season_id = _season_from_traits(undertone, depth, contrast)
    season = SEASON_BY_ID[season_id]

    if not found_skin:
        confidence = "low"
    elif skin_count >= 800:
        confidence = "high"
    elif skin_count >= 250:
        confidence = "medium"
    else:
        confidence = "low"

    skin_rgb = lab_to_rgb(skin_med)
    return {
        "season": season_id,
        "seasonName": season["name"],
        "confidence": confidence,
        "undertone": undertone,
        "depth": depth,
        "contrast": contrast,
        "skinHex": rgb_to_hex(skin_rgb),
        "skinLab": [round(L, 1), round(a, 1), round(b, 1)],
        "skinHue": round(hue_deg, 1),
        "hairLuminance": round(hair_L, 1) if hair_L is not None else None,
        "skinCoverage": round(skin_count / region_px, 3),
    }


# --------------------------------------------------------------------------
# Garment scoring against a season palette
# --------------------------------------------------------------------------

_MATCH_SIGMA = 16.0  # ΔE00 distance at which the match score falls to ~37 %


def score_palette(colors: list[dict], season_id: str) -> dict:
    """Score a set of dominant colours (from dominant_colors) against a season."""
    season = SEASON_BY_ID.get(season_id) or SEASONS[0]
    anchors = [(n, hx, hex_to_lab(hx)) for n, hx in season["anchors"]]

    total_w = 0.0
    acc = 0.0
    nearest_list = []
    for c in colors:
        lab = c["lab"]
        best = None
        for name, hx, alab in anchors:
            d = ciede2000(lab, alab)
            if best is None or d < best[0]:
                best = (d, name, hx)
        de, aname, ahx = best  # type: ignore[misc]
        s = 100.0 * math.exp(-((de / _MATCH_SIGMA) ** 2))
        w = float(c.get("share", 1.0))
        acc += s * w
        total_w += w
        nearest_list.append(
            {
                "garmentHex": c["hex"],
                "share": c.get("share", 0),
                "anchor": aname,
                "anchorHex": ahx,
                "deltaE": round(de, 1),
                "score": round(s),
            }
        )
    score = round(acc / total_w) if total_w else 0
    # focus on the most dominant garment colour for the headline anchor
    nearest_list.sort(key=lambda x: -x["share"])
    top = nearest_list[0] if nearest_list else None
    if score >= 75:
        label = "In your palette"
    elif score >= 52:
        label = "Nearly there"
    else:
        label = "Off-palette"
    return {
        "score": score,
        "label": label,
        "anchor": top["anchor"] if top else None,
        "anchorHex": top["anchorHex"] if top else None,
        "deltaE": top["deltaE"] if top else None,
        "details": nearest_list,
    }
