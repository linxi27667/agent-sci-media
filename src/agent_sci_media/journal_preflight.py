"""Journal & thesis figure compliance preflight engine (strictly read-only).

Audits PNG, JPG/JPEG, SVG, and PDF figures inside a target directory against
four built-in publication presets:
  - ``ieee_trans``            (IEEE Transactions two-column: 88.9 mm / 181.6 mm)
  - ``nature_single_double``  (Nature Portfolio: 89 mm / 120-136 mm / 183 mm)
  - ``springer_lncs``         (Springer LNCS: 122 mm text width)
  - ``cn_thesis_bachelor``    (Chinese Thesis / GB/T 7713 A4 body: 150 mm / 72 mm)

Checks physical width (mm), effective DPI (>=300), color mode & alpha safety,
approximate colorblind red-green conflict risk, excessive whitespace margins,
anisotropic/distorted resolution hints, SVG embedded-raster/CDN hygiene, and
PDF MediaBox/CropBox dimensions + embedded image DPI — then renders a Zero-CDN
offline HTML reviewer-grade compliance checklist.
"""

from __future__ import annotations

import base64
import html
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from agent_sci_media.diagram.themes import FONT_MONO, FONT_SANS, FONT_TITLE, contains_cjk, get_skin
from agent_sci_media.enhance import compute_sharpness_metrics

PREFLIGHT_RASTER_EXTS = {".png", ".jpg", ".jpeg"}
PREFLIGHT_VECTOR_EXTS = {".svg", ".pdf"}
PREFLIGHT_ALL_EXTS = PREFLIGHT_RASTER_EXTS | PREFLIGHT_VECTOR_EXTS


@dataclass(frozen=True)
class JournalPreset:
    """Publication layout & imaging compliance specification."""

    name: str
    title: str
    single_col_mm: float
    double_col_mm: float
    mid_col_mm: float | None
    max_height_mm: float
    min_dpi: int
    line_art_recommended_dpi: int
    allowed_color_modes: tuple[str, ...]
    allow_alpha: bool
    max_margin_ratio: float
    max_aspect_ratio: float
    colorblind_strict: bool
    notes: str

    def column_slots_mm(self) -> list[tuple[str, float]]:
        slots: list[tuple[str, float]] = [("single", self.single_col_mm)]
        if self.mid_col_mm is not None:
            slots.append(("1.5-col", self.mid_col_mm))
        if abs(self.double_col_mm - self.single_col_mm) > 1.0:
            slots.append(("double", self.double_col_mm))
        return slots

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


JOURNAL_PREFLIGHT_PRESETS: dict[str, JournalPreset] = {
    "ieee_trans": JournalPreset(
        name="ieee_trans",
        title="IEEE Transactions (Two-Column Print)",
        single_col_mm=88.9,
        double_col_mm=181.6,
        mid_col_mm=None,
        max_height_mm=235.0,
        min_dpi=300,
        line_art_recommended_dpi=600,
        allowed_color_modes=("RGB", "CMYK", "L"),
        allow_alpha=False,
        max_margin_ratio=0.18,
        max_aspect_ratio=3.8,
        colorblind_strict=True,
        notes="IEEE Transactions requires >=300 DPI for halftones/photos (>=600 DPI recommended for line art), 88.9 mm single or 181.6 mm double column width, and flattened opaque backgrounds.",
    ),
    "nature_single_double": JournalPreset(
        name="nature_single_double",
        title="Nature Portfolio (Single / 1.5 / Double Column)",
        single_col_mm=89.0,
        double_col_mm=183.0,
        mid_col_mm=136.0,
        max_height_mm=247.0,
        min_dpi=300,
        line_art_recommended_dpi=600,
        allowed_color_modes=("RGB", "L"),
        allow_alpha=False,
        max_margin_ratio=0.16,
        max_aspect_ratio=3.5,
        colorblind_strict=True,
        notes="Nature Portfolio specifies 89 mm (single), 120-136 mm (1.5-col), or 183 mm (double) widths, RGB color space, >=300 DPI, and colorblind-safe palettes (avoid red-green pairings).",
    ),
    "springer_lncs": JournalPreset(
        name="springer_lncs",
        title="Springer LNCS (Single-Column Proceedings)",
        single_col_mm=122.0,
        double_col_mm=122.0,
        mid_col_mm=None,
        max_height_mm=193.0,
        min_dpi=300,
        line_art_recommended_dpi=600,
        allowed_color_modes=("RGB", "L", "CMYK"),
        allow_alpha=False,
        max_margin_ratio=0.20,
        max_aspect_ratio=3.2,
        colorblind_strict=True,
        notes="Springer LNCS body text width is 122 mm (max height 193 mm); figures must remain legible in grayscale print with >=300 DPI.",
    ),
    "cn_thesis_bachelor": JournalPreset(
        name="cn_thesis_bachelor",
        title="Chinese University Thesis (GB/T 7713 A4 Body)",
        single_col_mm=72.0,
        double_col_mm=150.0,
        mid_col_mm=110.0,
        max_height_mm=220.0,
        min_dpi=300,
        line_art_recommended_dpi=300,
        allowed_color_modes=("RGB", "L", "CMYK"),
        allow_alpha=False,
        max_margin_ratio=0.20,
        max_aspect_ratio=4.0,
        colorblind_strict=False,
        notes="A4 thesis body width 150 mm (half-width subfigure 72 mm), >=300 DPI print clarity, tight margins, and lossless PNG/SVG for diagrams.",
    ),
}


def list_preflight_presets() -> list[dict[str, Any]]:
    return [p.to_dict() for p in JOURNAL_PREFLIGHT_PRESETS.values()]


def get_preflight_preset(name: str) -> JournalPreset:
    key = name.strip().lower()
    if key not in JOURNAL_PREFLIGHT_PRESETS:
        available = ", ".join(sorted(JOURNAL_PREFLIGHT_PRESETS))
        raise ValueError(f"Unknown preflight preset '{name}'. Available: {available}")
    return JOURNAL_PREFLIGHT_PRESETS[key]


@dataclass
class PreflightFinding:
    relative_path: str
    asset_type: str  # "png" | "jpg" | "svg" | "pdf"
    is_vector: bool
    file_size_bytes: int
    pixel_width: int | None
    pixel_height: int | None
    physical_width_mm: float | None
    physical_height_mm: float | None
    matched_column: str
    target_width_mm: float
    metadata_dpi: tuple[float, float] | None
    effective_dpi: float | None
    color_mode: str
    has_alpha: bool
    whitespace_margin_ratio: float | None
    whitespace_edges_pct: dict[str, float] | None
    colorblind_safe: bool
    red_green_conflict_score: float
    aspect_ratio: float | None
    severity: str  # "pass" | "warn" | "fail"
    issues: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _bump_severity(cur: str, new: str) -> str:
    order = {"pass": 0, "warn": 1, "fail": 2}
    return new if order[new] > order[cur] else cur


def _choose_column_slot(
    preset: JournalPreset,
    column_mode: str,
    *,
    intrinsic_width_mm: float | None,
    aspect_ratio: float | None,
) -> tuple[str, float]:
    mode = column_mode.strip().lower()
    if mode == "single":
        return "single", preset.single_col_mm
    if mode == "double":
        return "double", preset.double_col_mm

    # Auto-match closest physical slot (or infer by aspect ratio if no intrinsic physical width)
    slots = preset.column_slots_mm()
    if len(slots) == 1:
        return slots[0]
    if intrinsic_width_mm is not None and intrinsic_width_mm > 5.0:
        best = min(slots, key=lambda s: abs(s[1] - intrinsic_width_mm))
        return best
    if aspect_ratio is not None and aspect_ratio >= 1.75:
        return slots[-1]  # wide figure -> double column
    if preset.name == "cn_thesis_bachelor":
        return ("double", preset.double_col_mm)
    return slots[0]


# ─── Raster Helpers: Whitespace Margins & Colorblind Approximation ─────────


def _analyze_whitespace_margins(arr_rgb: np.ndarray) -> tuple[float, dict[str, float]]:
    """Measure blank border margins surrounding ink/content relative to outer canvas background."""
    h, w = arr_rgb.shape[:2]
    if h < 16 or w < 16:
        return 0.0, {"top": 0.0, "bottom": 0.0, "left": 0.0, "right": 0.0}

    step = max(1, max(h, w) // 400)
    sub = arr_rgb[::step, ::step].astype(np.float32)
    sh, sw = sub.shape[:2]
    border = np.concatenate([sub[0, :, :], sub[-1, :, :], sub[:, 0, :], sub[:, -1, :]], axis=0)
    bg = np.median(border, axis=0)
    # Only measure blank margins when border is fairly uniform (typical white/cream/dark canvas)
    border_std = float(np.mean(np.std(border, axis=0)))
    if border_std > 28.0:
        return 0.0, {"top": 0.0, "bottom": 0.0, "left": 0.0, "right": 0.0}

    dist = np.max(np.abs(sub - bg[None, None, :]), axis=2)
    content = dist > 18.0
    if not np.any(content):
        return 1.0, {"top": 50.0, "bottom": 50.0, "left": 50.0, "right": 50.0}

    ys, xs = np.where(content)
    top_r = float(ys.min()) / sh
    bot_r = float(sh - 1 - ys.max()) / sh
    left_r = float(xs.min()) / sw
    right_r = float(sw - 1 - xs.max()) / sw
    max_edge = max(top_r, bot_r, left_r, right_r)
    area_content = float((ys.max() - ys.min() + 1) * (xs.max() - xs.min() + 1)) / float(sh * sw)
    wasted_area = max(0.0, 1.0 - area_content)
    # Combine worst single-side margin and overall empty surround conservatively
    margin_ratio = round(max(max_edge, wasted_area * 0.5), 4)
    edges = {
        "top": round(top_r * 100.0, 1),
        "bottom": round(bot_r * 100.0, 1),
        "left": round(left_r * 100.0, 1),
        "right": round(right_r * 100.0, 1),
    }
    return margin_ratio, edges


def _analyze_red_green_colorblind_risk(arr_rgb: np.ndarray) -> tuple[bool, float, str | None]:
    """Approximate deuteranopia/protanopia red-green conflict score in [0..1]."""
    h, w = arr_rgb.shape[:2]
    step = max(1, max(h, w) // 320)
    sub = arr_rgb[::step, ::step].astype(np.float64)
    border = np.concatenate([sub[0, :, :], sub[-1, :, :], sub[:, 0, :], sub[:, -1, :]], axis=0)
    bg = np.median(border, axis=0)
    fg_mask = np.linalg.norm(sub - bg[None, None, :], axis=2) > 30.0
    fg = sub[fg_mask]
    if len(fg) < 24:
        return True, 0.0, None

    r, g, b = fg[:, 0], fg[:, 1], fg[:, 2]
    red_mask = (r >= 155.0) & ((r - g) >= 52.0) & ((r - b) >= 48.0)
    green_mask = (g >= 120.0) & ((g - r) >= 38.0) & ((g - b) >= 32.0)
    n_red = int(np.sum(red_mask))
    n_green = int(np.sum(green_mask))
    if n_red < 10 or n_green < 10:
        return True, 0.0, None

    red_frac = n_red / float(len(fg))
    green_frac = n_green / float(len(fg))
    # Approximate Vienot deuteranopia projection to check luminance/chromatic collapse between red & green clusters
    red_mean = np.mean(fg[red_mask], axis=0)
    green_mean = np.mean(fg[green_mask], axis=0)
    deut_mat = np.array([
        [0.625, 0.375, 0.0],
        [0.700, 0.300, 0.0],
        [0.0, 0.300, 0.700],
    ])
    orig_dist = float(np.linalg.norm(red_mean - green_mean))
    sim_dist = float(np.linalg.norm((deut_mat @ red_mean) - (deut_mat @ green_mean)))
    collapse_ratio = 1.0 - min(1.0, sim_dist / max(1.0, orig_dist))

    co_share = min(red_frac, green_frac)
    score = round(min(1.0, (co_share / 0.04) * (0.5 + 0.5 * collapse_ratio)), 3)
    if red_frac >= 0.01 and green_frac >= 0.01 and collapse_ratio >= 0.35:
        note = (
            f"Red-green colorblind conflict risk (red={red_frac * 100:.1f}%, green={green_frac * 100:.1f}% of ink; "
            f"deuteranopia separability drops {collapse_ratio * 100:.0f}%). Replace with Okabe-Ito or blue/orange palette."
        )
        return False, score, note
    return True, score, None


def _audit_raster_asset(
    path: Path,
    rel: str,
    preset: JournalPreset,
    column_mode: str,
) -> PreflightFinding:
    ext = path.suffix.lower().lstrip(".")
    asset_type = "jpg" if ext in ("jpg", "jpeg") else "png"
    with Image.open(path) as im:
        w, h = im.size
        mode = im.mode
        has_alpha = mode in ("RGBA", "LA") or (mode == "P" and "transparency" in im.info)
        raw_dpi = im.info.get("dpi")
        meta_dpi: tuple[float, float] | None = None
        if isinstance(raw_dpi, tuple) and len(raw_dpi) >= 2:
            try:
                dx, dy = float(raw_dpi[0]), float(raw_dpi[1])
                if dx > 0 and dy > 0:
                    meta_dpi = (round(dx, 2), round(dy, 2))
            except (TypeError, ValueError):
                meta_dpi = None
        metrics = compute_sharpness_metrics(im, has_alpha=has_alpha)
        rgb_arr = np.asarray(im.convert("RGB"))

    aspect = w / max(1, h)
    intrinsic_w_mm = round((w / meta_dpi[0]) * 25.4, 2) if meta_dpi else None
    matched_col, target_w_mm = _choose_column_slot(
        preset,
        column_mode,
        intrinsic_width_mm=intrinsic_w_mm,
        aspect_ratio=aspect,
    )
    # Cap physical width if tall portrait hits preset max height
    phys_w_mm = min(target_w_mm, preset.max_height_mm * aspect)
    phys_h_mm = phys_w_mm / max(1e-6, aspect)
    eff_dpi = round((w / max(phys_w_mm, 1.0)) * 25.4, 1)

    margin_ratio, margin_edges = _analyze_whitespace_margins(rgb_arr)
    cb_safe, rg_score, cb_note = (
        _analyze_red_green_colorblind_risk(rgb_arr)
        if metrics.kind_guess != "photo"
        else (True, 0.0, None)
    )

    severity = "pass"
    issues: list[str] = []
    recs: list[str] = []

    # 1. Effective DPI check
    if eff_dpi < preset.min_dpi * 0.85:
        issues.append("LOW_EFFECTIVE_DPI")
        recs.append(
            f"Effective {eff_dpi:.1f} DPI at {phys_w_mm:.1f} mm ({matched_col}) is well below {preset.min_dpi} DPI; "
            "re-export vector SVG/PDF or upscale with `agent-sci-media enhance`."
        )
        severity = _bump_severity(severity, "fail")
    elif eff_dpi < preset.min_dpi:
        issues.append("LOW_EFFECTIVE_DPI")
        recs.append(
            f"Effective {eff_dpi:.1f} DPI at {phys_w_mm:.1f} mm is slightly below {preset.min_dpi} DPI; target >= {int(math.ceil(phys_w_mm * preset.min_dpi / 25.4))} px width."
        )
        severity = _bump_severity(severity, "warn")
    elif metrics.kind_guess == "diagram_or_ui" and eff_dpi < preset.line_art_recommended_dpi:
        issues.append("LINE_ART_BELOW_600_DPI")
        recs.append(
            f"Line-art/diagram is {eff_dpi:.1f} DPI; {preset.name} recommends >={preset.line_art_recommended_dpi} DPI or vector SVG/PDF for crisp text."
        )
        severity = _bump_severity(severity, "warn")

    # 2. Metadata DPI & anisotropic DPI distortion
    if meta_dpi is None:
        issues.append("MISSING_DPI_METADATA")
        recs.append(f"Stamp {preset.min_dpi} DPI metadata so Word/LaTeX computes physical size reliably.")
        severity = _bump_severity(severity, "warn")
    else:
        ratio_xy = max(meta_dpi[0], meta_dpi[1]) / max(1e-6, min(meta_dpi[0], meta_dpi[1]))
        if ratio_xy > 1.03:
            issues.append("ANISOTROPIC_DPI_DISTORTION")
            recs.append(
                f"X/Y DPI mismatch ({meta_dpi[0]:.0f}x{meta_dpi[1]:.0f} DPI) will stretch figure aspect ratio in print; normalize to equal X/Y DPI."
            )
            severity = _bump_severity(severity, "fail")

    # 3. Color mode & alpha channel
    if has_alpha and not preset.allow_alpha:
        issues.append("ALPHA_CHANNEL_FOR_PRINT")
        recs.append("Flatten RGBA/LA transparency onto solid white background before journal submission.")
        severity = _bump_severity(severity, "warn")
    base_mode = "RGB" if mode == "RGBA" else ("L" if mode == "LA" else mode)
    if base_mode not in preset.allowed_color_modes:
        issues.append("UNSUPPORTED_COLOR_MODE")
        recs.append(
            f"Color mode '{mode}' is outside {preset.name} preferred modes ({', '.join(preset.allowed_color_modes)}); convert to RGB or L."
        )
        severity = _bump_severity(severity, "warn")

    # 4. Colorblind red-green conflict check
    if not cb_safe and cb_note:
        issues.append("COLORBLIND_RED_GREEN_CONFLICT")
        recs.append(cb_note)
        severity = _bump_severity(severity, "warn")

    # 5. Excessive whitespace margins
    if margin_ratio > preset.max_margin_ratio:
        issues.append("EXCESSIVE_WHITESPACE_MARGIN")
        recs.append(
            f"Blank border margin ratio {margin_ratio * 100:.1f}% exceeds {preset.max_margin_ratio * 100:.0f}% threshold "
            f"(L:{margin_edges['left']}% R:{margin_edges['right']}% T:{margin_edges['top']}% B:{margin_edges['bottom']}%); crop tightly before insertion."
        )
        severity = _bump_severity(severity, "warn")

    # 6. Aspect ratio / resolution distortion / lossy JPEG diagram
    if aspect > preset.max_aspect_ratio or aspect < (1.0 / preset.max_aspect_ratio):
        issues.append("EXTREME_ASPECT_RATIO")
        recs.append(f"Extreme aspect ratio ({aspect:.2f}:1) causes tiny unreadable labels when fit to {phys_w_mm:.1f} mm column.")
        severity = _bump_severity(severity, "warn")
    if asset_type == "jpg" and metrics.kind_guess == "diagram_or_ui":
        issues.append("LOSSY_JPEG_DIAGRAM")
        recs.append("Diagram stored as lossy JPEG introduces ringing around text; export lossless PNG or SVG.")
        severity = _bump_severity(severity, "warn")
    if metrics.kind_guess == "photo" and metrics.laplacian_var < 60.0:
        issues.append("RESOLUTION_BLUR_RISK")
        recs.append(f"Low Laplacian sharpness ({metrics.laplacian_var:.1f}); inspect for blur or naive upscaling.")
        severity = _bump_severity(severity, "warn")
    elif metrics.kind_guess == "diagram_or_ui" and metrics.edge_sharpness_p95 < 55.0:
        issues.append("RESOLUTION_BLUR_RISK")
        recs.append(f"Soft diagram strokes (edge p95={metrics.edge_sharpness_p95:.1f}); redraw as vector SVG or sharpen.")
        severity = _bump_severity(severity, "warn")

    return PreflightFinding(
        relative_path=rel,
        asset_type=asset_type,
        is_vector=False,
        file_size_bytes=path.stat().st_size,
        pixel_width=w,
        pixel_height=h,
        physical_width_mm=round(phys_w_mm, 2),
        physical_height_mm=round(phys_h_mm, 2),
        matched_column=matched_col,
        target_width_mm=target_w_mm,
        metadata_dpi=meta_dpi,
        effective_dpi=eff_dpi,
        color_mode=mode,
        has_alpha=has_alpha,
        whitespace_margin_ratio=margin_ratio,
        whitespace_edges_pct=margin_edges,
        colorblind_safe=cb_safe,
        red_green_conflict_score=rg_score,
        aspect_ratio=round(aspect, 3),
        severity=severity,
        issues=issues,
        recommendations=recs,
        details={
            "kind_guess": metrics.kind_guess,
            "laplacian_var": metrics.laplacian_var,
            "edge_sharpness_p95": metrics.edge_sharpness_p95,
            "intrinsic_width_mm": intrinsic_w_mm,
        },
    )


# ─── SVG Preflight Parser ──────────────────────────────────────────────────

_LEN_UNIT_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(mm|cm|in|pt|pc|px|)?\s*$", re.IGNORECASE)
_HEX_COLOR_RE = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")


def _svg_len_to_mm(raw: str | None) -> float | None:
    if not raw:
        return None
    m = _LEN_UNIT_RE.match(raw)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "px").lower()
    if unit == "mm":
        return val
    if unit == "cm":
        return val * 10.0
    if unit == "in":
        return val * 25.4
    if unit == "pt":
        return val * 25.4 / 72.0
    if unit == "pc":
        return val * 25.4 / 6.0
    return val * 25.4 / 96.0


def _hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _audit_svg_asset(
    path: Path,
    rel: str,
    preset: JournalPreset,
    column_mode: str,
) -> PreflightFinding:
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    severity = "pass"
    issues: list[str] = []
    recs: list[str] = []

    w_mm: float | None = None
    h_mm: float | None = None
    vb_w: float | None = None
    vb_h: float | None = None
    embedded_images = 0
    xml_ok = True

    try:
        root = ET.fromstring(raw_text)
        w_mm = _svg_len_to_mm(root.attrib.get("width"))
        h_mm = _svg_len_to_mm(root.attrib.get("height"))
        vb = root.attrib.get("viewBox", "").replace(",", " ").split()
        if len(vb) == 4:
            vb_w, vb_h = float(vb[2]), float(vb[3])
            if w_mm is None:
                w_mm = vb_w * 25.4 / 96.0
            if h_mm is None:
                h_mm = vb_h * 25.4 / 96.0
        else:
            issues.append("SVG_MISSING_VIEWBOX")
            recs.append("Add an explicit viewBox attribute so SVG scales crisply inside LaTeX/Word.")
            severity = _bump_severity(severity, "warn")

        for el in root.iter():
            tag = el.tag.split("}", 1)[-1].lower()
            if tag == "image":
                embedded_images += 1
    except ET.ParseError as exc:
        xml_ok = False
        issues.append("SVG_INVALID_XML")
        recs.append(f"SVG XML parse failure: {exc}")
        severity = _bump_severity(severity, "fail")

    aspect = (w_mm / h_mm) if (w_mm and h_mm and h_mm > 0) else None
    matched_col, target_w_mm = _choose_column_slot(
        preset,
        column_mode,
        intrinsic_width_mm=w_mm,
        aspect_ratio=aspect,
    )

    if embedded_images > 0:
        issues.append("SVG_EMBEDDED_RASTER")
        recs.append(f"SVG embeds {embedded_images} <image> raster element(s); verify embedded DPI or replace with pure vector paths.")
        severity = _bump_severity(severity, "warn")

    lowered = raw_text.lower()
    if any(tok in lowered for tok in ("fonts.googleapis.com", "http://cdn", "https://cdn", "unpkg.com", "jsdelivr.net")):
        issues.append("SVG_EXTERNAL_CDN_DEPENDENCY")
        recs.append("Remove external CDN/web-font links so SVG renders identically offline in publisher RIP engines.")
        severity = _bump_severity(severity, "fail")

    # Colorblind red-green check across declared hex colors
    has_red = False
    has_green = False
    for m in _HEX_COLOR_RE.finditer(raw_text):
        r, g, b = _hex_to_rgb(m.group(1))
        if r >= 165 and (r - g) >= 58 and (r - b) >= 55:
            has_red = True
        if g >= 130 and (g - r) >= 42 and (g - b) >= 35:
            has_green = True
    cb_safe = not (has_red and has_green)
    rg_score = 0.75 if not cb_safe else 0.0
    if not cb_safe:
        issues.append("COLORBLIND_RED_GREEN_CONFLICT")
        recs.append("SVG uses both saturated red and green fills/strokes; switch to Okabe-Ito or IEEE colorblind-safe skin.")
        severity = _bump_severity(severity, "warn")

    if w_mm is not None and w_mm > preset.double_col_mm * 1.45:
        issues.append("SVG_OVERSIZED_CANVAS")
        recs.append(
            f"SVG physical width ({w_mm:.1f} mm) is >1.45x max column width ({preset.double_col_mm:.1f} mm); "
            "shrinking heavily may drop printed label sizes below 6-7 pt."
        )
        severity = _bump_severity(severity, "warn")

    return PreflightFinding(
        relative_path=rel,
        asset_type="svg",
        is_vector=True,
        file_size_bytes=path.stat().st_size,
        pixel_width=int(round(vb_w)) if vb_w else None,
        pixel_height=int(round(vb_h)) if vb_h else None,
        physical_width_mm=round(w_mm, 2) if w_mm is not None else None,
        physical_height_mm=round(h_mm, 2) if h_mm is not None else None,
        matched_column=matched_col,
        target_width_mm=target_w_mm,
        metadata_dpi=None,
        effective_dpi=None,
        color_mode="VECTOR_RGB",
        has_alpha=False,
        whitespace_margin_ratio=None,
        whitespace_edges_pct=None,
        colorblind_safe=cb_safe,
        red_green_conflict_score=rg_score,
        aspect_ratio=round(aspect, 3) if aspect else None,
        severity=severity,
        issues=issues,
        recommendations=recs,
        details={"xml_valid": xml_ok, "embedded_images": embedded_images},
    )


# ─── Pure-Python PDF Preflight Parser ──────────────────────────────────────

_PDF_BOX_RE = re.compile(
    rb"/(?:CropBox|MediaBox)\s*\[\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*\]"
)
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page\b(?!s)")
_PDF_IMG_OBJ_RE = re.compile(rb"<<(?:(?!/Subtype\s*/Image).){0,400}/Subtype\s*/Image.{0,400}>>", re.DOTALL)


def _audit_pdf_asset(
    path: Path,
    rel: str,
    preset: JournalPreset,
    column_mode: str,
) -> PreflightFinding:
    raw = path.read_bytes()
    severity = "pass"
    issues: list[str] = []
    recs: list[str] = []

    if not raw.startswith(b"%PDF-"):
        issues.append("INVALID_PDF_HEADER")
        recs.append("File does not start with a valid %PDF- header.")
        return PreflightFinding(
            relative_path=rel,
            asset_type="pdf",
            is_vector=True,
            file_size_bytes=len(raw),
            pixel_width=None,
            pixel_height=None,
            physical_width_mm=None,
            physical_height_mm=None,
            matched_column="single",
            target_width_mm=preset.single_col_mm,
            metadata_dpi=None,
            effective_dpi=None,
            color_mode="UNKNOWN",
            has_alpha=False,
            whitespace_margin_ratio=None,
            whitespace_edges_pct=None,
            colorblind_safe=True,
            red_green_conflict_score=0.0,
            aspect_ratio=None,
            severity="fail",
            issues=issues,
            recommendations=recs,
            details={},
        )

    w_mm: float | None = None
    h_mm: float | None = None
    m_box = _PDF_BOX_RE.search(raw)
    if m_box:
        x0, y0, x1, y1 = (float(m_box.group(i)) for i in range(1, 5))
        w_mm = round(abs(x1 - x0) * 25.4 / 72.0, 2)
        h_mm = round(abs(y1 - y0) * 25.4 / 72.0, 2)
    else:
        issues.append("PDF_NO_MEDIABOX")
        recs.append("Could not detect /MediaBox or /CropBox dimensions in PDF header.")
        severity = _bump_severity(severity, "warn")

    page_count = max(1, len(_PDF_PAGE_RE.findall(raw)))
    if page_count > 1:
        issues.append("PDF_MULTI_PAGE_FIGURE")
        recs.append(f"PDF contains {page_count} pages; crop/split to a single page per figure.")
        severity = _bump_severity(severity, "warn")

    aspect = (w_mm / h_mm) if (w_mm and h_mm and h_mm > 0) else None
    matched_col, target_w_mm = _choose_column_slot(
        preset,
        column_mode,
        intrinsic_width_mm=w_mm,
        aspect_ratio=aspect,
    )

    if w_mm is not None and w_mm > preset.double_col_mm * 1.15:
        issues.append("PDF_WIDTH_EXCEEDS_COLUMN")
        recs.append(
            f"PDF physical width ({w_mm:.1f} mm) exceeds {preset.name} max width ({preset.double_col_mm:.1f} mm); export at exact column width."
        )
        severity = _bump_severity(severity, "warn")
    if h_mm is not None and h_mm > preset.max_height_mm:
        issues.append("PDF_HEIGHT_EXCEEDS_PAGE")
        recs.append(f"PDF height ({h_mm:.1f} mm) exceeds max printable height ({preset.max_height_mm:.1f} mm).")
        severity = _bump_severity(severity, "warn")

    # Inspect embedded raster images inside PDF
    embedded_imgs: list[dict[str, Any]] = []
    min_emb_dpi: float | None = None
    color_mode = "VECTOR_PDF"
    for m_img in _PDF_IMG_OBJ_RE.finditer(raw):
        block = m_img.group(0)
        mw = re.search(rb"/Width\s+(\d+)", block)
        mh = re.search(rb"/Height\s+(\d+)", block)
        mc = re.search(rb"/ColorSpace\s*/([A-Za-z0-9]+)", block)
        if mw and mh:
            iw, ih = int(mw.group(1)), int(mh.group(1))
            cs = mc.group(1).decode("ascii", errors="ignore") if mc else "Unknown"
            if cs == "DeviceCMYK":
                color_mode = "CMYK"
            elif cs == "DeviceRGB":
                color_mode = "RGB"
            elif cs == "DeviceGray":
                color_mode = "L"
            ref_w_mm = w_mm or target_w_mm
            est_dpi = round((iw / max(ref_w_mm, 1.0)) * 25.4, 1)
            if min_emb_dpi is None or est_dpi < min_emb_dpi:
                min_emb_dpi = est_dpi
            embedded_imgs.append({"width": iw, "height": ih, "color_space": cs, "est_dpi": est_dpi})

    if min_emb_dpi is not None and min_emb_dpi < preset.min_dpi:
        issues.append("PDF_LOW_EMBEDDED_RASTER_DPI")
        recs.append(
            f"Embedded bitmap inside PDF is ~{min_emb_dpi:.1f} DPI (< {preset.min_dpi} DPI); replace with high-res PNG or true vector."
        )
        severity = _bump_severity(severity, "fail" if min_emb_dpi < preset.min_dpi * 0.8 else "warn")

    return PreflightFinding(
        relative_path=rel,
        asset_type="pdf",
        is_vector=len(embedded_imgs) == 0,
        file_size_bytes=len(raw),
        pixel_width=embedded_imgs[0]["width"] if embedded_imgs else None,
        pixel_height=embedded_imgs[0]["height"] if embedded_imgs else None,
        physical_width_mm=w_mm,
        physical_height_mm=h_mm,
        matched_column=matched_col,
        target_width_mm=target_w_mm,
        metadata_dpi=None,
        effective_dpi=min_emb_dpi,
        color_mode=color_mode,
        has_alpha=False,
        whitespace_margin_ratio=None,
        whitespace_edges_pct=None,
        colorblind_safe=True,
        red_green_conflict_score=0.0,
        aspect_ratio=round(aspect, 3) if aspect else None,
        severity=severity,
        issues=issues,
        recommendations=recs,
        details={"page_count": page_count, "embedded_raster_count": len(embedded_imgs), "embedded_rasters": embedded_imgs},
    )


# ─── Public Preflight Orchestrator ─────────────────────────────────────────


def preflight_directory(
    target_dir: str | Path,
    *,
    preset: str = "ieee_trans",
    column: str = "auto",
    recursive: bool = True,
) -> dict[str, Any]:
    """Audit all PNG/JPG/SVG/PDF figures in target_dir against a journal/thesis preset (read-only)."""
    root = Path(target_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Preflight target directory not found: {root}")
    preset_obj = get_preflight_preset(preset)
    col_mode = column.strip().lower()
    if col_mode not in ("auto", "single", "double"):
        raise ValueError(f"Invalid column mode '{column}'. Choose auto, single, or double.")

    iterator = root.rglob("*") if recursive else root.iterdir()
    files = sorted(p for p in iterator if p.is_file() and p.suffix.lower() in PREFLIGHT_ALL_EXTS)

    findings: list[PreflightFinding] = []
    for p in files:
        rel = str(p.relative_to(root)).replace("\\", "/")
        ext = p.suffix.lower()
        if ext in PREFLIGHT_RASTER_EXTS:
            findings.append(_audit_raster_asset(p, rel, preset_obj, col_mode))
        elif ext == ".svg":
            findings.append(_audit_svg_asset(p, rel, preset_obj, col_mode))
        elif ext == ".pdf":
            findings.append(_audit_pdf_asset(p, rel, preset_obj, col_mode))

    counts_by_type: dict[str, int] = {"png": 0, "jpg": 0, "svg": 0, "pdf": 0}
    for f in findings:
        counts_by_type[f.asset_type] = counts_by_type.get(f.asset_type, 0) + 1

    pass_cnt = sum(1 for f in findings if f.severity == "pass")
    warn_cnt = sum(1 for f in findings if f.severity == "warn")
    fail_cnt = sum(1 for f in findings if f.severity == "fail")
    total = len(findings)
    if total == 0:
        compliance_score = 100
    else:
        raw_score = 100.0 * (pass_cnt + 0.65 * warn_cnt) / total
        compliance_score = max(0, min(100, int(round(raw_score))))

    return {
        "directory": str(root),
        "read_only": True,
        "preset": preset_obj.to_dict(),
        "column_mode": col_mode,
        "summary": {
            "total": total,
            "pass": pass_cnt,
            "warn": warn_cnt,
            "fail": fail_cnt,
            "by_type": counts_by_type,
            "colorblind_warnings": sum(1 for f in findings if not f.colorblind_safe),
            "whitespace_warnings": sum(1 for f in findings if "EXCESSIVE_WHITESPACE_MARGIN" in f.issues),
            "compliance_score": compliance_score,
            "submission_ready": fail_cnt == 0,
        },
        "findings": [f.to_dict() for f in findings],
    }


def render_preflight_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    p = report["preset"]
    lines = [
        f"# Journal Figure Compliance Preflight ({p['name']})",
        "",
        f"- **Standard**: {p['title']} (single `{p['single_col_mm']} mm` / double `{p['double_col_mm']} mm`, min `{p['min_dpi']} DPI`)",
        f"- **Directory (read-only)**: `{report['directory']}`",
        f"- **Compliance Score**: `{s['compliance_score']}/100` — `{s['pass']}` pass · `{s['warn']}` warn · `{s['fail']}` fail (total `{s['total']}`: PNG {s['by_type']['png']}, JPG {s['by_type']['jpg']}, SVG {s['by_type']['svg']}, PDF {s['by_type']['pdf']})",
        "",
        "| Figure | Type | Physical (mm) | Slot | Eff DPI | Mode | Margin | CB Safe | Status | Issues |",
        "| :--- | :--- | ---: | :--- | ---: | :--- | ---: | :---: | :--- | :--- |",
    ]
    for f in report["findings"]:
        phys = f"{f['physical_width_mm']:.1f}×{f['physical_height_mm']:.1f}" if f["physical_width_mm"] and f["physical_height_mm"] else "—"
        edpi = f"{f['effective_dpi']:.0f}" if f["effective_dpi"] is not None else "vector"
        marg = f"{f['whitespace_margin_ratio'] * 100:.1f}%" if f["whitespace_margin_ratio"] is not None else "—"
        cb = "OK" if f["colorblind_safe"] else "RISK"
        iss = ", ".join(f["issues"]) if f["issues"] else "—"
        lines.append(
            f"| `{f['relative_path']}` | {f['asset_type'].upper()} | {phys} | {f['matched_column']} ({f['target_width_mm']:.1f}mm) | "
            f"{edpi} | {f['color_mode']} | {marg} | {cb} | **{f['severity'].upper()}** | {iss} |"
        )
    return "\n".join(lines) + "\n"


def _make_raster_thumb_b64(img_path: Path, max_dim: int = 240) -> str | None:
    try:
        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((max_dim, max_dim))
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=82)
            return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


def render_preflight_html(report: dict[str, Any], *, title: str | None = None) -> str:
    """Render a Zero-CDN offline reviewer-grade HTML compliance preflight checklist."""
    skin = get_skin("academic")
    p = report["preset"]
    s = report["summary"]
    root = Path(report["directory"])
    doc_title = title or f"Journal Figure Preflight Checklist — {p['title']}"

    cards: list[str] = []
    for f in report["findings"]:
        sev = f["severity"]
        rel = f["relative_path"]
        atype = f["asset_type"]
        abs_p = root / rel

        preview_html = f'<div class="vec-badge">{atype.upper()} VECTOR</div>'
        if not f["is_vector"] and abs_p.is_file():
            b64 = _make_raster_thumb_b64(abs_p)
            if b64:
                preview_html = f'<img src="data:image/jpeg;base64,{b64}" alt="{html.escape(rel)}" class="thumb"/>'

        phys_txt = (
            f"{f['physical_width_mm']:.1f} × {f['physical_height_mm']:.1f} mm"
            if f["physical_width_mm"] and f["physical_height_mm"]
            else "N/A"
        )
        dpi_txt = f"{f['effective_dpi']:.0f} DPI" if f["effective_dpi"] is not None else "Vector (∞)"
        margin_txt = (
            f"{f['whitespace_margin_ratio'] * 100:.1f}%"
            if f["whitespace_margin_ratio"] is not None
            else "N/A"
        )
        cb_txt = "Safe" if f["colorblind_safe"] else f"Red-Green Risk ({f['red_green_conflict_score']:.2f})"
        issues_html = (
            "".join(f'<span class="issue-chip">{html.escape(code)}</span>' for code in f["issues"])
            if f["issues"]
            else '<span class="ok-chip">ALL CHECKS PASSED</span>'
        )
        recs_html = (
            "<ul class='recs'>" + "".join(f"<li>{html.escape(r)}</li>" for r in f["recommendations"]) + "</ul>"
            if f["recommendations"]
            else ""
        )

        # Width utilization bar vs matched slot
        pct = 100.0
        if f["physical_width_mm"] and f["target_width_mm"]:
            pct = min(140.0, (f["physical_width_mm"] / f["target_width_mm"]) * 100.0)
        bar_w = min(100.0, pct)

        cards.append(
            f"""<article class="card sev-{sev}" data-sev="{sev}" data-kind="{'vector' if f['is_vector'] else 'raster'}">
  <div class="card-media">{preview_html}</div>
  <div class="card-body">
    <div class="card-top">
      <div>
        <div class="fname"><code>{html.escape(rel)}</code></div>
        <div class="meta-line">{atype.upper()} · {f['color_mode']} · {f['file_size_bytes'] / 1024:.1f} KB · Slot: {html.escape(f['matched_column'])} ({f['target_width_mm']:.1f} mm)</div>
      </div>
      <span class="sev-pill sev-{sev}">{sev.upper()}</span>
    </div>
    <div class="metrics-grid">
      <div><span>Physical</span><strong>{phys_txt}</strong></div>
      <div><span>Effective DPI</span><strong>{dpi_txt}</strong></div>
      <div><span>Blank Margin</span><strong>{margin_txt}</strong></div>
      <div><span>Colorblind</span><strong>{cb_txt}</strong></div>
    </div>
    <div class="slot-bar" title="Physical width vs target slot">
      <div class="slot-fill" style="width:{bar_w:.1f}%"></div>
    </div>
    <div class="issues-row">{issues_html}</div>
    {recs_html}
  </div>
</article>"""
        )

    if not cards:
        cards.append('<div class="empty">No PNG, JPG, SVG, or PDF figures were found in this directory.</div>')

    status_label = "SUBMISSION READY" if s["submission_ready"] else "REVISIONS REQUIRED"
    status_cls = "pass" if s["submission_ready"] else "fail"
    lang = "zh-CN" if contains_cjk(doc_title) else "en"

    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(doc_title)}</title>
<style>
:root {{
  --paper: {skin.paper}; --paper2: {skin.paper_2}; --surface: {skin.surface};
  --ink: {skin.ink}; --muted: {skin.muted}; --rule: {skin.rule};
  --accent: {skin.accent}; --accent-tint: {skin.accent_tint};
  --ok: #0E6B47; --ok-bg: #EAF5EF; --warn: #9A5B00; --warn-bg: #FEF6E6; --fail: #B42318; --fail-bg: #FEF2F2;
  --sans: {FONT_SANS}; --serif: {FONT_TITLE}; --mono: {FONT_MONO};
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--paper); color: var(--ink); font-family: var(--sans); font-size: 13.5px; line-height: 1.5; }}
.wrap {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 48px; }}
header {{ border-bottom: 2px solid var(--ink); padding-bottom: 16px; margin-bottom: 18px; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 14px; align-items: flex-end; }}
.eyebrow {{ font-family: var(--mono); font-size: 11px; letter-spacing: 0.12em; text-transform: uppercase; color: var(--accent); font-weight: 700; }}
h1 {{ font-family: var(--serif); margin: 4px 0 6px; font-size: 24px; line-height: 1.2; }}
.preset-note {{ color: var(--muted); font-size: 12.5px; max-width: 78ch; }}
.verdict {{ font-family: var(--mono); font-size: 12px; font-weight: 700; padding: 7px 14px; border-radius: 6px; border: 1px solid currentColor; }}
.verdict.pass {{ color: var(--ok); background: var(--ok-bg); }}
.verdict.fail {{ color: var(--fail); background: var(--fail-bg); }}
.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin-bottom: 16px; }}
.kpi {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 6px; padding: 11px 13px; }}
.kpi .k {{ font-family: var(--mono); font-size: 10.5px; color: var(--muted); text-transform: uppercase; }}
.kpi .v {{ font-family: var(--mono); font-size: 20px; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }}
.kpi .h {{ font-size: 11.5px; color: var(--muted); }}
.toolbar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }}
.fbtn {{ border: 1px solid var(--rule); background: var(--surface); color: var(--ink); border-radius: 5px; padding: 5px 11px; font-family: var(--mono); font-size: 11.5px; cursor: pointer; }}
.fbtn.active {{ background: var(--accent-tint); border-color: var(--accent); color: var(--accent); font-weight: 700; }}
.cards {{ display: flex; flex-direction: column; gap: 12px; }}
.card {{ display: grid; grid-template-columns: 168px 1fr; gap: 14px; background: var(--surface); border: 1px solid var(--rule); border-radius: 7px; padding: 12px; }}
.card.hidden {{ display: none; }}
.card-media {{ background: var(--paper2); border: 1px solid var(--rule); border-radius: 5px; display: flex; align-items: center; justify-content: center; min-height: 116px; overflow: hidden; padding: 6px; }}
.thumb {{ max-width: 100%; max-height: 132px; object-fit: contain; }}
.vec-badge {{ font-family: var(--mono); font-size: 11px; font-weight: 700; color: var(--accent); border: 1px dashed var(--accent); padding: 10px 12px; border-radius: 4px; text-align: center; }}
.card-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }}
.fname {{ font-size: 14px; font-weight: 600; }}
.meta-line {{ font-family: var(--mono); font-size: 11.5px; color: var(--muted); margin-top: 2px; }}
.sev-pill {{ font-family: var(--mono); font-size: 11px; font-weight: 700; padding: 2px 9px; border-radius: 4px; }}
.sev-pill.sev-pass {{ background: var(--ok-bg); color: var(--ok); }}
.sev-pill.sev-warn {{ background: var(--warn-bg); color: var(--warn); }}
.sev-pill.sev-fail {{ background: var(--fail-bg); color: var(--fail); }}
.metrics-grid {{ display: grid; grid-template-columns: repeat(4, minmax(110px, 1fr)); gap: 8px; margin: 10px 0 8px; }}
.metrics-grid span {{ display: block; font-family: var(--mono); font-size: 10px; text-transform: uppercase; color: var(--muted); }}
.metrics-grid strong {{ font-family: var(--mono); font-size: 12.5px; font-variant-numeric: tabular-nums; }}
.slot-bar {{ height: 5px; background: var(--paper2); border-radius: 3px; overflow: hidden; margin-bottom: 8px; }}
.slot-fill {{ height: 100%; background: var(--accent); }}
.issues-row {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.issue-chip {{ font-family: var(--mono); font-size: 10.5px; background: var(--warn-bg); color: var(--warn); border: 1px solid #F5D08A; border-radius: 4px; padding: 1px 7px; }}
.ok-chip {{ font-family: var(--mono); font-size: 10.5px; background: var(--ok-bg); color: var(--ok); border-radius: 4px; padding: 1px 7px; font-weight: 700; }}
.recs {{ margin: 8px 0 0 18px; padding: 0; font-size: 12px; color: var(--ink); }}
.recs li {{ margin-bottom: 3px; }}
.empty {{ background: var(--surface); border: 1px solid var(--rule); padding: 24px; text-align: center; color: var(--muted); border-radius: 6px; }}
@media (max-width: 720px) {{ .card {{ grid-template-columns: 1fr; }} .metrics-grid {{ grid-template-columns: repeat(2, 1fr); }} }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div class="eyebrow">agent-sci-media · Reviewer-Grade Journal Preflight Report (Zero-CDN)</div>
      <h1>{html.escape(doc_title)}</h1>
      <div class="preset-note">{html.escape(p['notes'])}</div>
    </div>
    <div class="verdict {status_cls}">{status_label} · {s['compliance_score']}/100</div>
  </header>

  <section class="kpis">
    <div class="kpi"><div class="k">Preset Spec</div><div class="v">{html.escape(p['name'])}</div><div class="h">{p['single_col_mm']} / {p['double_col_mm']} mm · &ge;{p['min_dpi']} DPI</div></div>
    <div class="kpi"><div class="k">Total Figures</div><div class="v">{s['total']}</div><div class="h">PNG {s['by_type']['png']} · JPG {s['by_type']['jpg']} · SVG {s['by_type']['svg']} · PDF {s['by_type']['pdf']}</div></div>
    <div class="kpi"><div class="k">Pass / Warn / Fail</div><div class="v">{s['pass']} / {s['warn']} / {s['fail']}</div><div class="h">Read-only source audit</div></div>
    <div class="kpi"><div class="k">Accessibility &amp; Crop</div><div class="v">{s['colorblind_warnings']} / {s['whitespace_warnings']}</div><div class="h">Colorblind risks / Margin warnings</div></div>
  </section>

  <div class="toolbar">
    <button class="fbtn active" data-f="all">All ({s['total']})</button>
    <button class="fbtn" data-f="fail">Fail ({s['fail']})</button>
    <button class="fbtn" data-f="warn">Warn ({s['warn']})</button>
    <button class="fbtn" data-f="pass">Pass ({s['pass']})</button>
    <button class="fbtn" data-f="raster">Raster Only</button>
    <button class="fbtn" data-f="vector">Vector Only</button>
  </div>

  <main class="cards">
    {"".join(cards)}
  </main>
</div>
<script>
(function() {{
  var btns = document.querySelectorAll(".fbtn");
  var cards = document.querySelectorAll(".card[data-sev]");
  for (var i = 0; i < btns.length; i++) {{
    btns[i].addEventListener("click", function() {{
      var f = this.getAttribute("data-f");
      for (var b = 0; b < btns.length; b++) btns[b].classList.toggle("active", btns[b] === this);
      for (var c = 0; c < cards.length; c++) {{
        var sev = cards[c].getAttribute("data-sev");
        var kind = cards[c].getAttribute("data-kind");
        var show = f === "all" || sev === f || kind === f;
        cards[c].classList.toggle("hidden", !show);
      }}
    }});
  }}
}})();
</script>
</body>
</html>
"""


def write_preflight_reports(
    report: dict[str, Any],
    *,
    out_json: str | Path | None = None,
    out_md: str | Path | None = None,
    out_html: str | Path | None = None,
    title: str | None = None,
) -> dict[str, str]:
    """Write JSON/Markdown/HTML preflight outputs, strictly refusing writes inside the audited directory."""
    root = Path(report["directory"]).resolve()
    written: dict[str, str] = {}
    for key, target in (("json", out_json), ("markdown", out_md), ("html", out_html)):
        if target is None:
            continue
        dst = Path(target).resolve()
        if dst == root or root in dst.parents:
            raise ValueError(
                f"Refusing to write {key} preflight report inside audited read-only directory '{root}'."
            )
        if key == "json":
            content = json.dumps(report, ensure_ascii=False, indent=2)
        elif key == "markdown":
            content = render_preflight_markdown(report)
        else:
            content = render_preflight_html(report, title=title)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8", newline="\n")
        written[key] = str(dst)
    return written
