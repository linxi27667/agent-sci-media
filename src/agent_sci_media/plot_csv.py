"""Direct data-to-publication-SVG plot compiler (`plot-csv` / `render_csv_plot`).

Compiles raw experiment `.csv`, `.tsv`, or `.json` files directly into crisp,
colorblind-safe (Okabe-Ito / IEEE / Nature / mono-print), zero-CDN standalone
`.svg`, `.html`, and 300/600 DPI `.png` figures — zero matplotlib dependency!

Supported publication chart kinds:
  - `line`: multi-series line plots with translucent confidence bands and/or error bars
  - `bar`: grouped bar charts with error bars and statistical significance brackets
  - `scatter`: scatter plots with automatic Pareto optimal frontier highlighting
  - `heatmap`: confusion / correlation matrix heatmaps with WCAG contrast-adaptive labels
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from agent_sci_media.backends import find_browser_executable, probe_rasterizers
from agent_sci_media.diagram.engineering_templates import nice_axis_bounds
from agent_sci_media.diagram.render import (
    _rasterize_with_browser_cli,
    _rasterize_with_cairosvg,
    _rasterize_with_playwright,
    _stamp_png_dpi,
    _wrap_html,
)
from agent_sci_media.diagram.svg_primitives import (
    build_accessible_svg,
    check_svg_geometry,
    sanitize_slug,
    xml_esc,
)
from agent_sci_media.diagram.themes import (
    FONT_MONO,
    FONT_SANS,
    Skin,
    contains_cjk,
    contrast_ratio,
    estimate_text_width,
    get_skin,
    snap4,
    validate_skin_contrast,
)

SUPPORTED_PLOT_KINDS: tuple[str, ...] = ("line", "bar", "scatter", "heatmap")
SUPPORTED_PALETTES: tuple[str, ...] = ("okabe-ito", "ieee", "nature", "mono-print")
SUPPORTED_COLORMAPS: tuple[str, ...] = ("teal", "viridis", "diverging", "grayscale")
SUPPORTED_PARETO_MODES: tuple[str, ...] = ("none", "max-y,min-x", "max-y,max-x", "min-y,min-x", "min-y,max-x")

# Okabe-Ito (2008) & academic colorblind-safe series palettes
PLOT_PALETTES_LIGHT: dict[str, tuple[str, ...]] = {
    "okabe-ito": ("#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#332288", "#56B4E9", "#4B5563"),
    "ieee": ("#0B4F6C", "#B84A27", "#1E7F5C", "#5B4B8A", "#A6761D", "#3D5A80", "#8C3B5E", "#475569"),
    "nature": ("#3C5488", "#E64B35", "#00A087", "#F39B7F", "#4DBBD5", "#8491B4", "#91D1C2", "#7E6148"),
    "mono-print": ("#18181B", "#52525B", "#71717A", "#3F3F46", "#27272A", "#63636B", "#1F2937", "#4B5563"),
}
PLOT_PALETTES_DARK: dict[str, tuple[str, ...]] = {
    "okabe-ito": ("#56B4E9", "#F08A59", "#4FD1A5", "#E598C4", "#F4B942", "#9FA8DA", "#7CD4FD", "#CBD5E1"),
    "ieee": ("#5BB5D8", "#F08A59", "#4FD1A5", "#B39DDB", "#EAB354", "#8EA8C3", "#E08DAC", "#CBD5E1"),
    "nature": ("#86A8E7", "#F27D6B", "#4DD2B8", "#F7B79F", "#7ED6EA", "#B4C0DC", "#A6DFD2", "#C4A78E"),
    "mono-print": ("#F4F4F5", "#D4D4D8", "#A1A1AA", "#E4E4E7", "#B4B4BC", "#CBD5E1", "#94A3B8", "#E2E8F0"),
}

_LINE_DASHES: tuple[str, ...] = ("", "6,3", "2.5,2.5", "8,3,2,3", "10,4", "4,2,2,2")
_MARKER_SHAPES: tuple[str, ...] = ("circle", "square", "triangle", "diamond")


def get_plot_palette(palette: str, skin: Skin) -> tuple[str, ...]:
    key = palette.strip().lower()
    if key not in PLOT_PALETTES_LIGHT:
        raise ValueError(f"Unknown palette '{palette}'. Choose from {SUPPORTED_PALETTES}.")
    if skin.name == "mono-print":
        return PLOT_PALETTES_LIGHT["mono-print"]
    return PLOT_PALETTES_DARK[key] if skin.polarity == "dark" else PLOT_PALETTES_LIGHT[key]


def _fmt_num(val: float, *, decimals: int | None = None) -> str:
    if decimals is not None:
        return f"{val:.{decimals}f}"
    if abs(val) < 1e-11:
        return "0"
    if abs(val - round(val)) < 1e-6 and abs(val) < 1e6:
        return str(int(round(val)))
    if abs(val) >= 1000 or (0 < abs(val) < 0.01):
        return f"{val:.2g}"
    return f"{val:.2f}".rstrip("0").rstrip(".")


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else None
    s = str(val).strip().rstrip("%")
    if not s or s.lower() in ("nan", "none", "null", "na", "-"):
        return None
    try:
        out = float(s)
        return out if math.isfinite(out) else None
    except ValueError:
        return None


def _render_marker(shape: str, cx: float, cy: float, r: float, fill: str, stroke: str) -> str:
    if shape == "square":
        return (
            f'<rect x="{cx - r:.1f}" y="{cy - r:.1f}" width="{2 * r:.1f}" height="{2 * r:.1f}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'
        )
    if shape == "triangle":
        pts = f"{cx:.1f},{cy - r * 1.15:.1f} {cx + r * 1.05:.1f},{cy + r * 0.85:.1f} {cx - r * 1.05:.1f},{cy + r * 0.85:.1f}"
        return f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'
    if shape == "diamond":
        pts = f"{cx:.1f},{cy - r * 1.15:.1f} {cx + r * 1.15:.1f},{cy:.1f} {cx:.1f},{cy + r * 1.15:.1f} {cx - r * 1.15:.1f},{cy:.1f}"
        return f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'
    return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'


def _interpolate_rgb(stops: list[tuple[float, tuple[int, int, int]]], t: float) -> str:
    t = max(0.0, min(1.0, float(t)))
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t0 <= t <= t1:
            u = (t - t0) / max(1e-9, t1 - t0)
            r = int(round(c0[0] + (c1[0] - c0[0]) * u))
            g = int(round(c0[1] + (c1[1] - c0[1]) * u))
            b = int(round(c0[2] + (c1[2] - c0[2]) * u))
            return f"#{r:02x}{g:02x}{b:02x}"
    c = stops[-1][1]
    return f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"


def _colormap_hex(cmap: str, t: float) -> str:
    key = cmap.strip().lower()
    if key == "viridis":
        stops = [
            (0.0, (68, 1, 84)),
            (0.25, (59, 82, 139)),
            (0.50, (33, 145, 140)),
            (0.75, (94, 201, 98)),
            (1.0, (253, 231, 37)),
        ]
    elif key == "diverging":
        # Colorblind-safe Blue -> Off-White -> Vermilion
        stops = [
            (0.0, (0, 114, 178)),
            (0.25, (107, 174, 214)),
            (0.50, (248, 250, 252)),
            (0.75, (239, 154, 102)),
            (1.0, (213, 94, 0)),
        ]
    elif key == "grayscale":
        stops = [(0.0, (248, 248, 248)), (0.5, (148, 152, 160)), (1.0, (24, 24, 27))]
    else:  # teal (default sequential)
        stops = [
            (0.0, (242, 248, 247)),
            (0.35, (153, 216, 208)),
            (0.70, (44, 148, 140)),
            (1.0, (12, 74, 78)),
        ]
    return _interpolate_rgb(stops, t)


def load_tabular_data(data_path: str | Path) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    """Load CSV, TSV, or JSON tabular/matrix data into `(columns, rows, meta)`."""
    path = Path(data_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Data file not found: {path}")
    ext = path.suffix.lower()
    raw = path.read_text(encoding="utf-8-sig")

    if ext == ".json":
        obj = json.loads(raw)
        return _normalize_inline_data(obj, default_title=path.stem)

    # CSV / TSV
    sample = raw[:4096]
    delimiter = "\t" if ext == ".tsv" or (sample.count("\t") > sample.count(",")) else ","
    reader = csv.DictReader(raw.splitlines(), delimiter=delimiter)
    cols = [c.strip() for c in (reader.fieldnames or []) if c is not None and c.strip()]
    if not cols:
        raise ValueError(f"No header columns found in '{path}'.")
    rows: list[dict[str, Any]] = []
    for r in reader:
        cleaned = {k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k is not None}
        if any(str(v or "").strip() for v in cleaned.values()):
            rows.append(cleaned)
    if not rows:
        raise ValueError(f"No data rows found in '{path}'.")
    return cols, rows, {"default_title": path.stem}


def _normalize_inline_data(obj: Any, *, default_title: str = "Experiment Plot") -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    meta: dict[str, Any] = {"default_title": default_title}
    if isinstance(obj, dict):
        # Matrix shorthand: {"rows": [...], "cols": [...], "values": [[...]]}
        if "values" in obj and isinstance(obj["values"], list) and obj["values"] and isinstance(obj["values"][0], list):
            row_labels = [str(x) for x in obj.get("rows", [f"R{i+1}" for i in range(len(obj["values"]))])]
            col_labels = [str(x) for x in obj.get("cols", [f"C{j+1}" for j in range(len(obj["values"][0]))])]
            rows_out: list[dict[str, Any]] = []
            for r_lbl, vals in zip(row_labels, obj["values"], strict=True):
                row_d: dict[str, Any] = {"row": r_lbl}
                for c_lbl, v in zip(col_labels, vals, strict=True):
                    row_d[c_lbl] = v
                rows_out.append(row_d)
            for k in ("title", "subtitle", "x_label", "y_label", "kind", "significance", "pareto"):
                if k in obj:
                    meta[k] = obj[k]
            return ["row", *col_labels], rows_out, meta

        raw_rows = obj.get("rows") or obj.get("data")
        if not isinstance(raw_rows, list) or not raw_rows:
            raise ValueError("JSON data object must contain a non-empty 'rows' or 'data' list, or 'values' matrix.")
        for k in ("title", "subtitle", "x_label", "y_label", "kind", "significance", "pareto", "ref_y", "ref_label"):
            if k in obj:
                meta[k] = obj[k]
        obj = raw_rows

    if not isinstance(obj, list) or not obj or not isinstance(obj[0], dict):
        raise ValueError("Tabular JSON data must be a non-empty list of row objects.")
    cols: list[str] = []
    for row in obj:
        for k in row:
            ks = str(k).strip()
            if ks not in cols:
                cols.append(ks)
    return cols, [{str(k).strip(): v for k, v in r.items()} for r in obj], meta


def _parse_sig_specs(raw_sigs: list[str | dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Parse significance annotation specs ('Group:SeriesA:SeriesB:***' or dict)."""
    parsed: list[dict[str, Any]] = []
    for item in raw_sigs or []:
        if isinstance(item, dict):
            pair = item.get("pair")
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                parsed.append(
                    {
                        "group": str(item.get("group", "")),
                        "a": str(pair[0]),
                        "b": str(pair[1]),
                        "label": str(item.get("label", "*")),
                    }
                )
        elif isinstance(item, str) and item.strip():
            parts = [p.strip() for p in item.split(":")]
            if len(parts) == 4:
                parsed.append({"group": parts[0], "a": parts[1], "b": parts[2], "label": parts[3]})
            elif len(parts) == 3:
                parsed.append({"group": "", "a": parts[0], "b": parts[1], "label": parts[2]})
    return parsed


def _extract_wide_or_tidy_series(
    cols: list[str],
    rows: list[dict[str, Any]],
    *,
    x_col: str | None = None,
    y_col: str | None = None,
    series_col: str | None = None,
    err_col: str | None = None,
    ci_low_col: str | None = None,
    ci_high_col: str | None = None,
    y_cols: list[str] | None = None,
) -> tuple[str, list[Any], list[dict[str, Any]]]:
    """Extract normalized series list from either tidy or wide tabular data."""
    x_name = x_col if (x_col and x_col in cols) else cols[0]

    # Tidy / long mode
    if series_col and series_col in cols:
        y_name = y_col if (y_col and y_col in cols) else next(
            (c for c in cols if c not in (x_name, series_col, err_col, ci_low_col, ci_high_col)), cols[-1]
        )
        x_vals: list[Any] = []
        series_map: dict[str, dict[Any, dict[str, float | None]]] = {}
        for r in rows:
            xv = r.get(x_name)
            if xv not in x_vals:
                x_vals.append(xv)
            sname = str(r.get(series_col, "Series"))
            yv = _to_float(r.get(y_name))
            ev = _to_float(r.get(err_col)) if err_col else None
            lo = _to_float(r.get(ci_low_col)) if ci_low_col else None
            hi = _to_float(r.get(ci_high_col)) if ci_high_col else None
            series_map.setdefault(sname, {})[xv] = {"y": yv, "err": ev, "lo": lo, "hi": hi}
        series_list: list[dict[str, Any]] = []
        for sname, pts in series_map.items():
            ys, errs, los, his = [], [], [], []
            for xv in x_vals:
                cell = pts.get(xv, {"y": None, "err": None, "lo": None, "hi": None})
                ys.append(cell["y"])
                errs.append(cell["err"])
                los.append(cell["lo"])
                his.append(cell["hi"])
            series_list.append({"name": sname, "values": ys, "err": errs, "ci_low": los, "ci_high": his})
        return x_name, x_vals, series_list

    # Wide mode: detect *_err / *_std / *_se / *_lo / *_hi companion columns automatically
    err_suffixes = ("_err", "_std", "_se", "_sem", "_ci")
    lo_suffixes = ("_lo", "_low", "_ci_low", "_min")
    hi_suffixes = ("_hi", "_high", "_ci_high", "_max")
    meta_cols = {x_name, "sig", "significance", "note", "label"}

    companion_cols: set[str] = set()
    base_to_err: dict[str, str] = {}
    base_to_lo: dict[str, str] = {}
    base_to_hi: dict[str, str] = {}

    col_set = set(cols)
    for c in cols:
        low = c.lower()
        for suf in err_suffixes:
            if low.endswith(suf):
                base = c[: -len(suf)]
                if base in col_set:
                    base_to_err[base] = c
                    companion_cols.add(c)
        for suf in lo_suffixes:
            if low.endswith(suf):
                base = c[: -len(suf)]
                if base in col_set:
                    base_to_lo[base] = c
                    companion_cols.add(c)
        for suf in hi_suffixes:
            if low.endswith(suf):
                base = c[: -len(suf)]
                if base in col_set:
                    base_to_hi[base] = c
                    companion_cols.add(c)

    if y_cols:
        value_cols = [c for c in y_cols if c in col_set]
    else:
        value_cols = [
            c for c in cols
            if c not in meta_cols and c not in companion_cols
            and any(_to_float(r.get(c)) is not None for r in rows)
        ]
    if not value_cols:
        raise ValueError("No numeric series columns found to plot.")

    x_vals = [r.get(x_name) for r in rows]
    series_list = []
    for c in value_cols:
        ec = base_to_err.get(c) or (err_col if (err_col and len(value_cols) == 1) else None)
        lc = base_to_lo.get(c) or (ci_low_col if (ci_low_col and len(value_cols) == 1) else None)
        hc = base_to_hi.get(c) or (ci_high_col if (ci_high_col and len(value_cols) == 1) else None)
        series_list.append(
            {
                "name": c,
                "values": [_to_float(r.get(c)) for r in rows],
                "err": [_to_float(r.get(ec)) if ec else None for r in rows],
                "ci_low": [_to_float(r.get(lc)) if lc else None for r in rows],
                "ci_high": [_to_float(r.get(hc)) if hc else None for r in rows],
            }
        )
    return x_name, x_vals, series_list


def _compute_pareto_indices(points: list[tuple[float, float]], mode: str) -> list[int]:
    """Return indices of Pareto-optimal points ordered by ascending x."""
    if mode == "none" or not points:
        return []
    want_max_y = mode.startswith("max-y")
    want_max_x = mode.endswith("max-x")
    frontier: list[int] = []
    for i, (xi, yi) in enumerate(points):
        dominated = False
        for j, (xj, yj) in enumerate(points):
            if i == j:
                continue
            better_x = (xj >= xi) if want_max_x else (xj <= xi)
            better_y = (yj >= yi) if want_max_y else (yj <= yi)
            strict_x = (xj > xi) if want_max_x else (xj < xi)
            strict_y = (yj > yi) if want_max_y else (yj < yi)
            if better_x and better_y and (strict_x or strict_y):
                dominated = True
                break
        if not dominated:
            frontier.append(i)
    frontier.sort(key=lambda idx: (points[idx][0], points[idx][1]))
    return frontier


def _render_plot_header(title: str, subtitle: str, skin: Skin, *, pad_l: float, top_y: float = 34.0) -> tuple[str, float]:
    parts: list[str] = []
    t_fs = 16.0 if contains_cjk(title) else 15.5
    parts.append(
        f'<text x="{pad_l:.1f}" y="{top_y:.1f}" fill="{skin.ink}" font-size="{t_fs:.1f}" '
        f'font-weight="700" font-family="{xml_esc(FONT_SANS)}">{xml_esc(title)}</text>'
    )
    y_next = top_y + 20.0
    if subtitle:
        s_fs = 12.0 if contains_cjk(subtitle) else 11.0
        parts.append(
            f'<text x="{pad_l:.1f}" y="{y_next:.1f}" fill="{skin.muted}" font-size="{s_fs:.1f}" '
            f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(subtitle)}</text>'
        )
        y_next += 18.0
    return "\n".join(parts), y_next


def _render_legend_strip(
    items: list[tuple[str, str, str, str]],  # (label, color, kind, extra_shape_or_dash)
    skin: Skin,
    *,
    x0: float,
    max_x: float,
    y0: float,
) -> tuple[str, float]:
    """Render a wrapped horizontal legend above or below the plot."""
    if not items:
        return "", y0
    parts: list[str] = []
    x = x0
    y = y0
    row_h = 22.0
    for label, color, kind, extra in items:
        is_cjk = contains_cjk(label)
        fs = 12.0 if is_cjk else 10.5
        tw = estimate_text_width(label, fs, is_mono=False)
        item_w = 28.0 + tw + 18.0
        if x > x0 and x + item_w > max_x:
            x = x0
            y += row_h
        if kind == "line":
            dash = f' stroke-dasharray="{extra}"' if extra else ""
            parts.append(
                f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + 20:.1f}" y2="{y:.1f}" '
                f'stroke="{color}" stroke-width="2.2"{dash}/>'
            )
            parts.append(_render_marker("circle", x + 10.0, y, 3.2, color, skin.surface))
        elif kind == "bar":
            parts.append(
                f'<rect x="{x + 2:.1f}" y="{y - 6:.1f}" width="16" height="12" rx="2" '
                f'fill="{color}" fill-opacity="0.82" stroke="{color}" stroke-width="1"/>'
            )
        else:  # scatter marker
            parts.append(_render_marker(extra or "circle", x + 10.0, y, 4.5, color, skin.surface))
        parts.append(
            f'<text x="{x + 26:.1f}" y="{y + 4:.1f}" fill="{skin.ink}" font-size="{fs:.1f}" '
            f'font-family="{xml_esc(FONT_SANS)}" font-weight="500">{xml_esc(label)}</text>'
        )
        x += item_w
    return "\n".join(parts), y + row_h


def _render_line_svg(
    *,
    slug: str,
    title: str,
    subtitle: str,
    x_label: str,
    y_label: str,
    x_vals: list[Any],
    series: list[dict[str, Any]],
    palette: tuple[str, ...],
    skin: Skin,
    width: int,
    height: int,
    error_style: str = "band",
    ref_y: float | None = None,
    ref_label: str = "",
) -> tuple[str, dict[str, Any]]:
    pad_l, pad_r, pad_b = 78.0, 38.0, 64.0
    header_xml, y_after_hdr = _render_plot_header(title, subtitle, skin, pad_l=pad_l)
    legend_items = [
        (s["name"], palette[i % len(palette)], "line", _LINE_DASHES[i % len(_LINE_DASHES)])
        for i, s in enumerate(series)
    ]
    legend_xml, y_after_leg = _render_legend_strip(
        legend_items, skin, x0=pad_l, max_x=width - pad_r, y0=y_after_hdr + 8.0
    )
    pad_t = y_after_leg + 10.0
    plot_w = max(240.0, width - pad_l - pad_r)
    plot_h = max(180.0, height - pad_t - pad_b)

    # Numeric vs categorical X
    x_nums = [_to_float(v) for v in x_vals]
    numeric_x = all(v is not None for v in x_nums) and len(x_nums) >= 2
    if numeric_x:
        xf = [float(v) for v in x_nums if v is not None]
        x_lo, x_hi, _, x_ticks = nice_axis_bounds(min(xf), max(xf), force_zero=False, target_ticks=6)
        x_map = lambda idx: pad_l + ((xf[idx] - x_lo) / max(1e-9, x_hi - x_lo)) * plot_w  # noqa: E731
    else:
        n_x = max(1, len(x_vals))
        x_ticks = []
        x_map = lambda idx: pad_l + (idx / max(1, n_x - 1)) * plot_w if n_x > 1 else pad_l + plot_w / 2.0  # noqa: E731

    # Gather Y range including error / CI bounds
    all_y: list[float] = []
    for s in series:
        for yv, ev, lo, hi in zip(s["values"], s["err"], s["ci_low"], s["ci_high"], strict=True):
            if yv is None:
                continue
            all_y.append(yv)
            if ev is not None:
                all_y.extend([yv - ev, yv + ev])
            if lo is not None:
                all_y.append(lo)
            if hi is not None:
                all_y.append(hi)
    if ref_y is not None:
        all_y.append(ref_y)
    if not all_y:
        raise ValueError("No valid Y numeric values found for line plot.")
    y_lo, y_hi, _, y_ticks = nice_axis_bounds(min(all_y), max(all_y), force_zero=False, target_ticks=5)
    y_map = lambda val: pad_t + plot_h - ((val - y_lo) / max(1e-9, y_hi - y_lo)) * plot_h  # noqa: E731

    parts = [header_xml, legend_xml]
    # Plot background surface
    parts.append(
        f'<rect x="{pad_l:.1f}" y="{pad_t:.1f}" width="{plot_w:.1f}" height="{plot_h:.1f}" '
        f'fill="{skin.surface}" stroke="{skin.rule}" stroke-width="1"/>'
    )

    # Horizontal gridlines & Y ticks
    for tv in y_ticks:
        ty = y_map(tv)
        parts.append(
            f'<line x1="{pad_l:.1f}" y1="{ty:.1f}" x2="{pad_l + plot_w:.1f}" y2="{ty:.1f}" '
            f'stroke="{skin.rule}" stroke-width="0.9" stroke-dasharray="3,4"/>'
        )
        parts.append(
            f'<text x="{pad_l - 10:.1f}" y="{ty + 3.5:.1f}" fill="{skin.muted}" font-size="10.5" '
            f'font-family="{xml_esc(FONT_MONO)}" text-anchor="end">{xml_esc(_fmt_num(tv))}</text>'
        )

    # X ticks
    if numeric_x:
        for tv in x_ticks:
            tx = pad_l + ((tv - x_lo) / max(1e-9, x_hi - x_lo)) * plot_w
            parts.append(
                f'<line x1="{tx:.1f}" y1="{pad_t + plot_h:.1f}" x2="{tx:.1f}" y2="{pad_t + plot_h + 5:.1f}" '
                f'stroke="{skin.ink}" stroke-width="1"/>'
            )
            parts.append(
                f'<text x="{tx:.1f}" y="{pad_t + plot_h + 20:.1f}" fill="{skin.muted}" font-size="10.5" '
                f'font-family="{xml_esc(FONT_MONO)}" text-anchor="middle">{xml_esc(_fmt_num(tv))}</text>'
            )
    else:
        step = max(1, math.ceil(len(x_vals) / 10))
        for idx, raw_xv in enumerate(x_vals):
            if idx % step != 0 and idx != len(x_vals) - 1:
                continue
            tx = x_map(idx)
            lbl = str(raw_xv)
            fs_x = 12.0 if contains_cjk(lbl) else 10.5
            parts.append(
                f'<line x1="{tx:.1f}" y1="{pad_t + plot_h:.1f}" x2="{tx:.1f}" y2="{pad_t + plot_h + 5:.1f}" '
                f'stroke="{skin.ink}" stroke-width="1"/>'
            )
            parts.append(
                f'<text x="{tx:.1f}" y="{pad_t + plot_h + 20:.1f}" fill="{skin.muted}" font-size="{fs_x:.1f}" '
                f'font-family="{xml_esc(FONT_SANS if contains_cjk(lbl) else FONT_MONO)}" text-anchor="middle">{xml_esc(lbl)}</text>'
            )

    # Axes spines (bottom & left)
    parts.append(
        f'<line x1="{pad_l:.1f}" y1="{pad_t + plot_h:.1f}" x2="{pad_l + plot_w:.1f}" y2="{pad_t + plot_h:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.3"/>'
    )
    parts.append(
        f'<line x1="{pad_l:.1f}" y1="{pad_t:.1f}" x2="{pad_l:.1f}" y2="{pad_t + plot_h:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.3"/>'
    )

    # Optional horizontal reference line
    if ref_y is not None:
        ry = y_map(ref_y)
        parts.append(
            f'<line x1="{pad_l:.1f}" y1="{ry:.1f}" x2="{pad_l + plot_w:.1f}" y2="{ry:.1f}" '
            f'stroke="{skin.accent}" stroke-width="1.3" stroke-dasharray="6,3"/>'
        )
        lbl = ref_label or f"Ref = {_fmt_num(ref_y)}"
        parts.append(
            f'<text x="{pad_l + plot_w - 6:.1f}" y="{ry - 6:.1f}" fill="{skin.accent}" font-size="10.5" '
            f'font-family="{xml_esc(FONT_MONO)}" font-weight="600" text-anchor="end">{xml_esc(lbl)}</text>'
        )

    # Confidence bands first (under lines), then lines (via <path> so 0 diagonal <line>!) + error bars + markers
    point_count = 0
    for s_idx, s in enumerate(series):
        col = palette[s_idx % len(palette)]
        dash = _LINE_DASHES[s_idx % len(_LINE_DASHES)]
        shape = _MARKER_SHAPES[s_idx % len(_MARKER_SHAPES)]

        pts: list[tuple[float, float, float | None, float | None]] = []
        for idx, (yv, ev, lo, hi) in enumerate(zip(s["values"], s["err"], s["ci_low"], s["ci_high"], strict=True)):
            if yv is None:
                continue
            px = x_map(idx)
            py = y_map(yv)
            y_lo_val = lo if lo is not None else (yv - ev if ev is not None else None)
            y_hi_val = hi if hi is not None else (yv + ev if ev is not None else None)
            pts.append((px, py, y_map(y_lo_val) if y_lo_val is not None else None, y_map(y_hi_val) if y_hi_val is not None else None))
        point_count += len(pts)
        if not pts:
            continue

        # Translucent confidence band
        if error_style in ("band", "both") and any(p[2] is not None and p[3] is not None for p in pts):
            upper = [(p[0], p[3] if p[3] is not None else p[1]) for p in pts]
            lower = [(p[0], p[2] if p[2] is not None else p[1]) for p in reversed(pts)]
            poly_d = " ".join(
                [f"M {upper[0][0]:.1f} {upper[0][1]:.1f}"]
                + [f"L {x:.1f} {y:.1f}" for x, y in upper[1:]]
                + [f"L {x:.1f} {y:.1f}" for x, y in lower]
                + ["Z"]
            )
            parts.append(f'<path d="{poly_d}" fill="{col}" fill-opacity="0.16" stroke="none"/>')

        # Error bars
        if error_style in ("bars", "both"):
            for px, _py, plo, phi in pts:
                if plo is None or phi is None:
                    continue
                parts.append(
                    f'<line x1="{px:.1f}" y1="{phi:.1f}" x2="{px:.1f}" y2="{plo:.1f}" '
                    f'stroke="{col}" stroke-width="1.2" stroke-opacity="0.85"/>'
                )
                parts.append(
                    f'<line x1="{px - 4:.1f}" y1="{phi:.1f}" x2="{px + 4:.1f}" y2="{phi:.1f}" stroke="{col}" stroke-width="1.2"/>'
                )
                parts.append(
                    f'<line x1="{px - 4:.1f}" y1="{plo:.1f}" x2="{px + 4:.1f}" y2="{plo:.1f}" stroke="{col}" stroke-width="1.2"/>'
                )

        # Series polyline as <path> (zero diagonal <line>)
        if len(pts) >= 2:
            d_path = " ".join(
                [f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"] + [f"L {p[0]:.1f} {p[1]:.1f}" for p in pts[1:]]
            )
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            parts.append(
                f'<path d="{d_path}" fill="none" stroke="{col}" stroke-width="2.3" '
                f'stroke-linejoin="round" stroke-linecap="round"{dash_attr}/>'
            )

        # Markers (decimate if > 40 dense points to stay crisp)
        m_step = max(1, len(pts) // 25)
        for p_i, (px, py, _, _) in enumerate(pts):
            if p_i % m_step == 0 or p_i == len(pts) - 1:
                parts.append(_render_marker(shape, px, py, 3.8, col, skin.surface))

    # Axis titles
    if x_label:
        x_fs = 12.0 if contains_cjk(x_label) else 11.5
        parts.append(
            f'<text x="{pad_l + plot_w / 2:.1f}" y="{height - 14:.1f}" fill="{skin.ink}" '
            f'font-size="{x_fs:.1f}" font-weight="600" font-family="{xml_esc(FONT_SANS)}" '
            f'text-anchor="middle">{xml_esc(x_label)}</text>'
        )
    if y_label:
        y_fs = 12.0 if contains_cjk(y_label) else 11.5
        yc = pad_t + plot_h / 2.0
        parts.append(
            f'<text x="20" y="{yc:.1f}" fill="{skin.ink}" font-size="{y_fs:.1f}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS)}" text-anchor="middle" '
            f'transform="rotate(-90 20 {yc:.1f})">{xml_esc(y_label)}</text>'
        )

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=f"Multi-series publication line chart: {title} ({len(series)} series, {point_count} points).",
        width=width,
        height=height,
        skin=skin,
        body_xml="\n".join(parts),
        diagram_type="plot_csv_line",
    )
    return svg, {"series_count": len(series), "point_count": point_count}


def _render_bar_svg(
    *,
    slug: str,
    title: str,
    subtitle: str,
    x_label: str,
    y_label: str,
    groups: list[Any],
    series: list[dict[str, Any]],
    palette: tuple[str, ...],
    skin: Skin,
    width: int,
    height: int,
    significance: list[dict[str, Any]] | None = None,
    show_values: bool = True,
    ref_y: float | None = None,
    ref_label: str = "",
) -> tuple[str, dict[str, Any]]:
    pad_l, pad_r, pad_b = 78.0, 38.0, 66.0
    header_xml, y_after_hdr = _render_plot_header(title, subtitle, skin, pad_l=pad_l)
    legend_items = [(s["name"], palette[i % len(palette)], "bar", "") for i, s in enumerate(series)]
    legend_xml, y_after_leg = _render_legend_strip(
        legend_items, skin, x0=pad_l, max_x=width - pad_r, y0=y_after_hdr + 8.0
    )
    sig_headroom = 28.0 if significance else 8.0
    pad_t = y_after_leg + sig_headroom
    plot_w = max(240.0, width - pad_l - pad_r)
    plot_h = max(180.0, height - pad_t - pad_b)

    all_y: list[float] = [0.0]
    for s in series:
        for yv, ev in zip(s["values"], s["err"], strict=True):
            if yv is not None:
                all_y.append(yv)
                if ev is not None:
                    all_y.extend([yv - ev, yv + ev])
    if ref_y is not None:
        all_y.append(ref_y)
    # Give extra top headroom for value labels / significance brackets
    y_max_raw = max(all_y)
    headroom_mult = 1.24 if significance else 1.12
    y_lo, y_hi, _, y_ticks = nice_axis_bounds(
        min(all_y), y_max_raw * headroom_mult if y_max_raw > 0 else y_max_raw, force_zero=True, target_ticks=5
    )
    y_map = lambda val: pad_t + plot_h - ((val - y_lo) / max(1e-9, y_hi - y_lo)) * plot_h  # noqa: E731
    y_zero = y_map(0.0)

    parts = [header_xml, legend_xml]
    parts.append(
        f'<rect x="{pad_l:.1f}" y="{pad_t:.1f}" width="{plot_w:.1f}" height="{plot_h:.1f}" '
        f'fill="{skin.surface}" stroke="{skin.rule}" stroke-width="1"/>'
    )
    for tv in y_ticks:
        ty = y_map(tv)
        parts.append(
            f'<line x1="{pad_l:.1f}" y1="{ty:.1f}" x2="{pad_l + plot_w:.1f}" y2="{ty:.1f}" '
            f'stroke="{skin.rule}" stroke-width="0.9" stroke-dasharray="3,4"/>'
        )
        parts.append(
            f'<text x="{pad_l - 10:.1f}" y="{ty + 3.5:.1f}" fill="{skin.muted}" font-size="10.5" '
            f'font-family="{xml_esc(FONT_MONO)}" text-anchor="end">{xml_esc(_fmt_num(tv))}</text>'
        )

    n_groups = max(1, len(groups))
    n_series = max(1, len(series))
    group_w = plot_w / n_groups
    inner_w = group_w * 0.72
    bar_gap = 4.0 if n_series > 1 else 0.0
    bar_w = max(8.0, (inner_w - bar_gap * (n_series - 1)) / n_series)

    # Track bar centers & top y per (group_name, series_name) for significance brackets
    bar_anchors: dict[tuple[str, str], tuple[float, float]] = {}
    point_count = 0

    for g_idx, g_val in enumerate(groups):
        g_lbl = str(g_val)
        gx0 = pad_l + g_idx * group_w + (group_w - (bar_w * n_series + bar_gap * (n_series - 1))) / 2.0
        for s_idx, s in enumerate(series):
            yv = s["values"][g_idx] if g_idx < len(s["values"]) else None
            ev = s["err"][g_idx] if g_idx < len(s["err"]) else None
            if yv is None:
                continue
            point_count += 1
            col = palette[s_idx % len(palette)]
            bx = gx0 + s_idx * (bar_w + bar_gap)
            by_val = y_map(yv)
            rect_y = min(by_val, y_zero)
            rect_h = max(1.0, abs(y_zero - by_val))
            parts.append(
                f'<rect x="{bx:.1f}" y="{rect_y:.1f}" width="{bar_w:.1f}" height="{rect_h:.1f}" rx="2" '
                f'fill="{col}" fill-opacity="0.86" stroke="{col}" stroke-width="1"/>'
            )
            top_y = rect_y
            cx = bx + bar_w / 2.0
            if ev is not None and ev > 0:
                ey_hi = y_map(yv + ev)
                ey_lo = y_map(yv - ev)
                parts.append(
                    f'<line x1="{cx:.1f}" y1="{ey_hi:.1f}" x2="{cx:.1f}" y2="{ey_lo:.1f}" '
                    f'stroke="{skin.ink}" stroke-width="1.2"/>'
                )
                cap = min(5.0, bar_w * 0.28)
                parts.append(
                    f'<line x1="{cx - cap:.1f}" y1="{ey_hi:.1f}" x2="{cx + cap:.1f}" y2="{ey_hi:.1f}" '
                    f'stroke="{skin.ink}" stroke-width="1.2"/>'
                )
                parts.append(
                    f'<line x1="{cx - cap:.1f}" y1="{ey_lo:.1f}" x2="{cx + cap:.1f}" y2="{ey_lo:.1f}" '
                    f'stroke="{skin.ink}" stroke-width="1.2"/>'
                )
                top_y = min(top_y, ey_hi)
            if show_values and bar_w >= 18.0:
                parts.append(
                    f'<text x="{cx:.1f}" y="{top_y - 5:.1f}" fill="{skin.ink}" font-size="9.5" '
                    f'font-family="{xml_esc(FONT_MONO)}" font-weight="600" text-anchor="middle">'
                    f'{xml_esc(_fmt_num(yv))}</text>'
                )
                top_y -= 14.0
            bar_anchors[(g_lbl, s["name"])] = (cx, top_y)

        # Group label under X axis
        gcx = pad_l + (g_idx + 0.5) * group_w
        g_fs = 12.0 if contains_cjk(g_lbl) else 10.5
        parts.append(
            f'<text x="{gcx:.1f}" y="{pad_t + plot_h + 20:.1f}" fill="{skin.ink}" font-size="{g_fs:.1f}" '
            f'font-family="{xml_esc(FONT_SANS)}" font-weight="500" text-anchor="middle">{xml_esc(g_lbl)}</text>'
        )

    # Statistical significance brackets (100% orthogonal <path>)
    sig_count = 0
    group_stack: dict[str, int] = {}
    for sig in significance or []:
        g_key = sig["group"] or (str(groups[0]) if groups else "")
        a_pos = bar_anchors.get((g_key, sig["a"]))
        b_pos = bar_anchors.get((g_key, sig["b"]))
        if not a_pos or not b_pos:
            continue
        x1, y1 = a_pos
        x2, y2 = b_pos
        if x1 > x2:
            x1, x2 = x2, x1
        tier = group_stack.get(g_key, 0)
        group_stack[g_key] = tier + 1
        y_top = max(pad_t + 12.0, min(y1, y2) - 10.0 - tier * 20.0)
        y_leg = y_top + 6.0
        parts.append(
            f'<path d="M {x1:.1f} {y_leg:.1f} L {x1:.1f} {y_top:.1f} L {x2:.1f} {y_top:.1f} L {x2:.1f} {y_leg:.1f}" '
            f'fill="none" stroke="{skin.ink}" stroke-width="1.2"/>'
        )
        parts.append(
            f'<text x="{(x1 + x2) / 2:.1f}" y="{y_top - 4:.1f}" fill="{skin.accent}" font-size="11.5" '
            f'font-family="{xml_esc(FONT_MONO)}" font-weight="700" text-anchor="middle">{xml_esc(sig["label"])}</text>'
        )
        sig_count += 1

    # Spines & reference line
    parts.append(
        f'<line x1="{pad_l:.1f}" y1="{y_zero:.1f}" x2="{pad_l + plot_w:.1f}" y2="{y_zero:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.3"/>'
    )
    parts.append(
        f'<line x1="{pad_l:.1f}" y1="{pad_t:.1f}" x2="{pad_l:.1f}" y2="{pad_t + plot_h:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.3"/>'
    )
    if ref_y is not None:
        ry = y_map(ref_y)
        parts.append(
            f'<line x1="{pad_l:.1f}" y1="{ry:.1f}" x2="{pad_l + plot_w:.1f}" y2="{ry:.1f}" '
            f'stroke="{skin.accent}" stroke-width="1.3" stroke-dasharray="6,3"/>'
        )
        lbl = ref_label or f"Ref = {_fmt_num(ref_y)}"
        parts.append(
            f'<text x="{pad_l + plot_w - 6:.1f}" y="{ry - 6:.1f}" fill="{skin.accent}" font-size="10.5" '
            f'font-family="{xml_esc(FONT_MONO)}" font-weight="600" text-anchor="end">{xml_esc(lbl)}</text>'
        )

    if x_label:
        x_fs = 12.0 if contains_cjk(x_label) else 11.5
        parts.append(
            f'<text x="{pad_l + plot_w / 2:.1f}" y="{height - 14:.1f}" fill="{skin.ink}" font-size="{x_fs:.1f}" '
            f'font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">{xml_esc(x_label)}</text>'
        )
    if y_label:
        y_fs = 12.0 if contains_cjk(y_label) else 11.5
        yc = pad_t + plot_h / 2.0
        parts.append(
            f'<text x="20" y="{yc:.1f}" fill="{skin.ink}" font-size="{y_fs:.1f}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS)}" text-anchor="middle" '
            f'transform="rotate(-90 20 {yc:.1f})">{xml_esc(y_label)}</text>'
        )

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=f"Grouped bar chart: {title} ({len(groups)} groups, {len(series)} series).",
        width=width,
        height=height,
        skin=skin,
        body_xml="\n".join(parts),
        diagram_type="plot_csv_bar",
    )
    return svg, {"series_count": len(series), "point_count": point_count, "significance_count": sig_count}


def _render_scatter_svg(
    *,
    slug: str,
    title: str,
    subtitle: str,
    x_label: str,
    y_label: str,
    cols: list[str],
    rows: list[dict[str, Any]],
    x_col: str | None,
    y_col: str | None,
    series_col: str | None,
    label_col: str | None,
    pareto: str,
    palette: tuple[str, ...],
    skin: Skin,
    width: int,
    height: int,
) -> tuple[str, dict[str, Any]]:
    if pareto not in SUPPORTED_PARETO_MODES:
        raise ValueError(f"Unknown pareto mode '{pareto}'. Expected one of {SUPPORTED_PARETO_MODES}.")

    # Auto-detect x, y, group, label columns
    numeric_cols = [c for c in cols if any(_to_float(r.get(c)) is not None for r in rows)]
    if len(numeric_cols) < 2 and not (x_col and y_col):
        raise ValueError("Scatter plot requires at least two numeric columns (x and y).")
    xn = x_col if (x_col and x_col in cols) else numeric_cols[0]
    yn = y_col if (y_col and y_col in cols) else next(c for c in numeric_cols if c != xn)
    gn = series_col if (series_col and series_col in cols) else next(
        (c for c in ("group", "series", "family", "category", "method") if c in cols and c not in (xn, yn)), None
    )
    ln = label_col if (label_col and label_col in cols) else next(
        (c for c in ("label", "name", "model", "id") if c in cols and c not in (xn, yn, gn)), None
    )

    records: list[dict[str, Any]] = []
    group_order: list[str] = []
    for r in rows:
        xv = _to_float(r.get(xn))
        yv = _to_float(r.get(yn))
        if xv is None or yv is None:
            continue
        grp = str(r.get(gn, "Points")) if gn else "Points"
        if grp not in group_order:
            group_order.append(grp)
        lbl = str(r.get(ln, "")).strip() if ln else ""
        records.append({"x": xv, "y": yv, "group": grp, "label": lbl})
    if not records:
        raise ValueError("No valid (x, y) numeric pairs found for scatter plot.")

    pareto_idx = _compute_pareto_indices([(r["x"], r["y"]) for r in records], pareto)
    pareto_set = set(pareto_idx)

    pad_l, pad_r, pad_b = 78.0, 44.0, 64.0
    header_xml, y_after_hdr = _render_plot_header(title, subtitle, skin, pad_l=pad_l)
    legend_items = [
        (g, palette[i % len(palette)], "scatter", _MARKER_SHAPES[i % len(_MARKER_SHAPES)])
        for i, g in enumerate(group_order)
    ]
    if pareto_idx:
        legend_items.append((f"Pareto frontier ({pareto})", skin.accent, "line", "5,3"))
    legend_xml, y_after_leg = _render_legend_strip(
        legend_items, skin, x0=pad_l, max_x=width - pad_r, y0=y_after_hdr + 8.0
    )
    pad_t = y_after_leg + 12.0
    plot_w = max(240.0, width - pad_l - pad_r)
    plot_h = max(180.0, height - pad_t - pad_b)

    xs = [r["x"] for r in records]
    ys = [r["y"] for r in records]
    x_span = max(xs) - min(xs) or 1.0
    y_span = max(ys) - min(ys) or 1.0
    x_lo, x_hi, _, x_ticks = nice_axis_bounds(min(xs) - x_span * 0.06, max(xs) + x_span * 0.08, force_zero=False, target_ticks=6)
    y_lo, y_hi, _, y_ticks = nice_axis_bounds(min(ys) - y_span * 0.08, max(ys) + y_span * 0.10, force_zero=False, target_ticks=5)

    x_map = lambda v: pad_l + ((v - x_lo) / max(1e-9, x_hi - x_lo)) * plot_w  # noqa: E731
    y_map = lambda v: pad_t + plot_h - ((v - y_lo) / max(1e-9, y_hi - y_lo)) * plot_h  # noqa: E731

    parts = [header_xml, legend_xml]
    parts.append(
        f'<rect x="{pad_l:.1f}" y="{pad_t:.1f}" width="{plot_w:.1f}" height="{plot_h:.1f}" '
        f'fill="{skin.surface}" stroke="{skin.rule}" stroke-width="1"/>'
    )

    for tv in y_ticks:
        ty = y_map(tv)
        parts.append(
            f'<line x1="{pad_l:.1f}" y1="{ty:.1f}" x2="{pad_l + plot_w:.1f}" y2="{ty:.1f}" '
            f'stroke="{skin.rule}" stroke-width="0.9" stroke-dasharray="3,4"/>'
        )
        parts.append(
            f'<text x="{pad_l - 10:.1f}" y="{ty + 3.5:.1f}" fill="{skin.muted}" font-size="10.5" '
            f'font-family="{xml_esc(FONT_MONO)}" text-anchor="end">{xml_esc(_fmt_num(tv))}</text>'
        )
    for tv in x_ticks:
        tx = x_map(tv)
        parts.append(
            f'<line x1="{tx:.1f}" y1="{pad_t:.1f}" x2="{tx:.1f}" y2="{pad_t + plot_h:.1f}" '
            f'stroke="{skin.rule}" stroke-width="0.8" stroke-dasharray="3,4"/>'
        )
        parts.append(
            f'<text x="{tx:.1f}" y="{pad_t + plot_h + 20:.1f}" fill="{skin.muted}" font-size="10.5" '
            f'font-family="{xml_esc(FONT_MONO)}" text-anchor="middle">{xml_esc(_fmt_num(tv))}</text>'
        )

    parts.append(
        f'<line x1="{pad_l:.1f}" y1="{pad_t + plot_h:.1f}" x2="{pad_l + plot_w:.1f}" y2="{pad_t + plot_h:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.3"/>'
    )
    parts.append(
        f'<line x1="{pad_l:.1f}" y1="{pad_t:.1f}" x2="{pad_l:.1f}" y2="{pad_t + plot_h:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.3"/>'
    )

    # Pareto frontier dashed path
    if len(pareto_idx) >= 2:
        p_pts = [(x_map(records[i]["x"]), y_map(records[i]["y"])) for i in pareto_idx]
        d_path = " ".join(
            [f"M {p_pts[0][0]:.1f} {p_pts[0][1]:.1f}"] + [f"L {x:.1f} {y:.1f}" for x, y in p_pts[1:]]
        )
        parts.append(
            f'<path d="{d_path}" fill="none" stroke="{skin.accent}" stroke-width="2.0" '
            f'stroke-dasharray="5,3" stroke-linejoin="round"/>'
        )

    # Points + collision-nudged labels
    placed_boxes: list[tuple[float, float, float, float]] = []
    for idx, rec in enumerate(records):
        g_idx = group_order.index(rec["group"])
        col = palette[g_idx % len(palette)]
        shape = _MARKER_SHAPES[g_idx % len(_MARKER_SHAPES)]
        px, py = x_map(rec["x"]), y_map(rec["y"])
        is_p = idx in pareto_set
        if is_p:
            parts.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="9.5" fill="{skin.accent}" fill-opacity="0.16" '
                f'stroke="{skin.accent}" stroke-width="1.4"/>'
            )
        parts.append(_render_marker(shape, px, py, 5.2 if is_p else 4.4, col, skin.surface))

        if rec["label"]:
            lbl = rec["label"]
            l_fs = 12.0 if contains_cjk(lbl) else 10.0
            lw = estimate_text_width(lbl, l_fs, is_mono=not contains_cjk(lbl)) + 6.0
            lh = 15.0
            # Try candidate offsets (top-right, top-left, bottom-right, bottom-left)
            candidates = [
                (px + 9.0, py - 9.0, "start"),
                (px - 9.0 - lw, py - 9.0, "start"),
                (px + 9.0, py + 15.0, "start"),
                (px - 9.0 - lw, py + 15.0, "start"),
            ]
            chosen_x, chosen_y = candidates[0][0], candidates[0][1]
            for cx_l, cy_l, _ in candidates:
                clamped_x = max(pad_l + 4.0, min(pad_l + plot_w - lw - 4.0, cx_l))
                clamped_y = max(pad_t + lh + 2.0, min(pad_t + plot_h - 4.0, cy_l))
                box = (clamped_x, clamped_y - lh, clamped_x + lw, clamped_y)
                if not any(
                    box[0] < ob[2] and box[2] > ob[0] and box[1] < ob[3] and box[3] > ob[1]
                    for ob in placed_boxes
                ):
                    chosen_x, chosen_y = clamped_x, clamped_y
                    placed_boxes.append(box)
                    break
            else:
                chosen_x = max(pad_l + 4.0, min(pad_l + plot_w - lw - 4.0, candidates[0][0]))
                chosen_y = max(pad_t + lh + 2.0, min(pad_t + plot_h - 4.0, candidates[0][1]))
                placed_boxes.append((chosen_x, chosen_y - lh, chosen_x + lw, chosen_y))

            parts.append(
                f'<text x="{chosen_x:.1f}" y="{chosen_y:.1f}" fill="{skin.accent if is_p else skin.ink}" '
                f'font-size="{l_fs:.1f}" font-weight="{"700" if is_p else "500"}" '
                f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(lbl)}</text>'
            )

    eff_xl = x_label or xn
    eff_yl = y_label or yn
    parts.append(
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{height - 14:.1f}" fill="{skin.ink}" '
        f'font-size="{12.0 if contains_cjk(eff_xl) else 11.5:.1f}" font-weight="600" '
        f'font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">{xml_esc(eff_xl)}</text>'
    )
    yc = pad_t + plot_h / 2.0
    parts.append(
        f'<text x="20" y="{yc:.1f}" fill="{skin.ink}" font-size="{12.0 if contains_cjk(eff_yl) else 11.5:.1f}" '
        f'font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="middle" '
        f'transform="rotate(-90 20 {yc:.1f})">{xml_esc(eff_yl)}</text>'
    )

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=f"Scatter plot with Pareto frontier ({pareto}): {title} ({len(records)} points, {len(pareto_idx)} Pareto-optimal).",
        width=width,
        height=height,
        skin=skin,
        body_xml="\n".join(parts),
        diagram_type="plot_csv_scatter",
    )
    return svg, {
        "series_count": len(group_order),
        "point_count": len(records),
        "pareto_count": len(pareto_idx),
        "pareto_points": [records[i] for i in pareto_idx],
    }


def _render_heatmap_svg(
    *,
    slug: str,
    title: str,
    subtitle: str,
    x_label: str,
    y_label: str,
    cols: list[str],
    rows: list[dict[str, Any]],
    colormap: str,
    normalize_rows: bool,
    skin: Skin,
    width: int,
    height: int,
) -> tuple[str, dict[str, Any]]:
    # Detect tidy (row, col, value) vs wide matrix (first col = row labels, remaining = numeric cols)
    lower_cols = [c.lower() for c in cols]
    is_tidy = len(cols) == 3 and lower_cols[0] in ("row", "y", "true", "actual", "from") and lower_cols[1] in ("col", "x", "pred", "predicted", "to")
    if is_tidy:
        r_col, c_col, v_col = cols[0], cols[1], cols[2]
        row_labels: list[str] = []
        col_labels: list[str] = []
        val_lookup: dict[tuple[str, str], float] = {}
        for r in rows:
            rl = str(r.get(r_col, ""))
            cl = str(r.get(c_col, ""))
            fv = _to_float(r.get(v_col))
            if rl not in row_labels:
                row_labels.append(rl)
            if cl not in col_labels:
                col_labels.append(cl)
            if fv is not None:
                val_lookup[(rl, cl)] = fv
        matrix = np.zeros((len(row_labels), len(col_labels)), dtype=np.float64)
        for ri, rl in enumerate(row_labels):
            for ci, cl in enumerate(col_labels):
                matrix[ri, ci] = val_lookup.get((rl, cl), 0.0)
    else:
        row_col = cols[0]
        col_labels = [c for c in cols[1:] if any(_to_float(r.get(c)) is not None for r in rows)]
        if not col_labels:
            raise ValueError("Heatmap requires a row-label column followed by numeric matrix columns.")
        row_labels = [str(r.get(row_col, f"R{i+1}")) for i, r in enumerate(rows)]
        matrix = np.zeros((len(row_labels), len(col_labels)), dtype=np.float64)
        for ri, r in enumerate(rows):
            for ci, cl in enumerate(col_labels):
                fv = _to_float(r.get(cl))
                matrix[ri, ci] = fv if fv is not None else 0.0

    disp_matrix = matrix.copy()
    if normalize_rows:
        row_sums = disp_matrix.sum(axis=1, keepdims=True)
        row_sums = np.where(row_sums == 0, 1.0, row_sums)
        disp_matrix = (disp_matrix / row_sums) * 100.0

    vmin = float(np.min(disp_matrix))
    vmax = float(np.max(disp_matrix))
    eff_cmap = colormap
    if eff_cmap == "auto":
        eff_cmap = "diverging" if (vmin < 0.0 and vmax > 0.0) else "teal"
    if eff_cmap == "diverging" and vmin < 0.0 < vmax:
        bound = max(abs(vmin), abs(vmax))
        vmin, vmax = -bound, bound

    max_row_lbl_w = max((estimate_text_width(rl, 12.0 if contains_cjk(rl) else 10.5) for rl in row_labels), default=40.0)
    pad_l = snap4(max(86.0, max_row_lbl_w + 36.0))
    pad_r = 96.0  # room for colorbar
    pad_b = 76.0
    header_xml, y_after_hdr = _render_plot_header(title, subtitle, skin, pad_l=pad_l)
    pad_t = y_after_hdr + 14.0

    n_r, n_c = disp_matrix.shape
    grid_w = max(220.0, width - pad_l - pad_r)
    grid_h = max(180.0, height - pad_t - pad_b)
    cell_w = grid_w / max(1, n_c)
    cell_h = grid_h / max(1, n_r)

    parts = [header_xml]
    for ri in range(n_r):
        for ci in range(n_c):
            val = float(disp_matrix[ri, ci])
            t = (val - vmin) / max(1e-9, vmax - vmin)
            bg = _colormap_hex(eff_cmap, t)
            # Choose high-contrast text color via WCAG luminance
            fg = "#FFFFFF" if contrast_ratio("#FFFFFF", bg) >= contrast_ratio("#111827", bg) else "#111827"
            cx = pad_l + ci * cell_w
            cy = pad_t + ri * cell_h
            parts.append(
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell_w:.1f}" height="{cell_h:.1f}" '
                f'fill="{bg}" stroke="{skin.paper}" stroke-width="1.2"/>'
            )
            val_txt = f"{val:.1f}%" if normalize_rows else _fmt_num(val)
            fs = min(13.0, max(9.0, min(cell_w * 0.24, cell_h * 0.34)))
            parts.append(
                f'<text x="{cx + cell_w / 2:.1f}" y="{cy + cell_h / 2 + fs * 0.35:.1f}" fill="{fg}" '
                f'font-size="{fs:.1f}" font-family="{xml_esc(FONT_MONO)}" font-weight="600" '
                f'text-anchor="middle">{xml_esc(val_txt)}</text>'
            )

    # Row labels (left) & Column labels (bottom)
    for ri, rl in enumerate(row_labels):
        ry = pad_t + (ri + 0.5) * cell_h
        r_fs = 12.0 if contains_cjk(rl) else 10.5
        parts.append(
            f'<text x="{pad_l - 10:.1f}" y="{ry + r_fs * 0.35:.1f}" fill="{skin.ink}" font-size="{r_fs:.1f}" '
            f'font-family="{xml_esc(FONT_SANS)}" font-weight="500" text-anchor="end">{xml_esc(rl)}</text>'
        )
    for ci, cl in enumerate(col_labels):
        cx = pad_l + (ci + 0.5) * cell_w
        c_fs = 12.0 if contains_cjk(cl) else 10.5
        parts.append(
            f'<text x="{cx:.1f}" y="{pad_t + grid_h + 20:.1f}" fill="{skin.ink}" font-size="{c_fs:.1f}" '
            f'font-family="{xml_esc(FONT_SANS)}" font-weight="500" text-anchor="middle">{xml_esc(cl)}</text>'
        )

    # Vertical colorbar on right (24 discrete crisp swatches — zero gradient ID collisions!)
    cb_x = pad_l + grid_w + 22.0
    cb_w = 16.0
    n_steps = 24
    step_h = grid_h / n_steps
    for k in range(n_steps):
        u = 1.0 - (k + 0.5) / n_steps
        c_hex = _colormap_hex(eff_cmap, u)
        parts.append(
            f'<rect x="{cb_x:.1f}" y="{pad_t + k * step_h:.1f}" width="{cb_w:.1f}" height="{step_h + 0.6:.1f}" '
            f'fill="{c_hex}" stroke="none"/>'
        )
    parts.append(
        f'<rect x="{cb_x:.1f}" y="{pad_t:.1f}" width="{cb_w:.1f}" height="{grid_h:.1f}" '
        f'fill="none" stroke="{skin.ink}" stroke-width="1"/>'
    )
    for frac, label_v in ((0.0, vmax), (0.5, (vmin + vmax) / 2.0), (1.0, vmin)):
        ty = pad_t + frac * grid_h
        lbl_s = f"{label_v:.0f}%" if normalize_rows else _fmt_num(label_v)
        parts.append(
            f'<text x="{cb_x + cb_w + 7:.1f}" y="{ty + 3.5:.1f}" fill="{skin.muted}" font-size="10" '
            f'font-family="{xml_esc(FONT_MONO)}">{xml_esc(lbl_s)}</text>'
        )

    if x_label:
        parts.append(
            f'<text x="{pad_l + grid_w / 2:.1f}" y="{height - 14:.1f}" fill="{skin.ink}" '
            f'font-size="{12.0 if contains_cjk(x_label) else 11.5:.1f}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">{xml_esc(x_label)}</text>'
        )
    if y_label:
        yc = pad_t + grid_h / 2.0
        parts.append(
            f'<text x="20" y="{yc:.1f}" fill="{skin.ink}" font-size="{12.0 if contains_cjk(y_label) else 11.5:.1f}" '
            f'font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="middle" '
            f'transform="rotate(-90 20 {yc:.1f})">{xml_esc(y_label)}</text>'
        )

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=f"Publication heatmap: {title} ({n_r}x{n_c} matrix, colormap={eff_cmap}).",
        width=width,
        height=height,
        skin=skin,
        body_xml="\n".join(parts),
        diagram_type="plot_csv_heatmap",
    )
    return svg, {"rows": n_r, "cols": n_c, "point_count": n_r * n_c, "colormap": eff_cmap}


def render_csv_plot(
    *,
    out_dir: str | Path,
    data_path: str | Path | None = None,
    data: Any | None = None,
    kind: str = "line",
    title: str | None = None,
    subtitle: str = "",
    slug: str | None = None,
    x_col: str | None = None,
    y_col: str | None = None,
    y_cols: list[str] | None = None,
    series_col: str | None = None,
    err_col: str | None = None,
    ci_low_col: str | None = None,
    ci_high_col: str | None = None,
    label_col: str | None = None,
    x_label: str = "",
    y_label: str = "",
    palette: str = "okabe-ito",
    skin_name: str = "academic",
    error_style: str = "band",
    significance: list[str | dict[str, Any]] | None = None,
    pareto: str = "max-y,min-x",
    colormap: str = "auto",
    normalize_rows: bool = False,
    show_values: bool = True,
    ref_y: float | None = None,
    ref_label: str = "",
    width: int = 880,
    height: int = 520,
    dpi: int = 300,
    export_png: bool = True,
    font_source: str = "system",
    rasterizer: str = "auto",
) -> dict[str, Any]:
    """Compile tabular `.csv`/`.tsv`/`.json` data into standalone SVG + HTML + optional 300-DPI PNG."""
    if data_path is not None:
        cols, rows, meta = load_tabular_data(data_path)
    elif data is not None:
        cols, rows, meta = _normalize_inline_data(data)
    else:
        raise ValueError("Provide either 'data_path' or inline 'data'.")

    eff_kind = str(kind or meta.get("kind") or "line").strip().lower()
    if eff_kind not in SUPPORTED_PLOT_KINDS:
        raise ValueError(f"Unsupported plot kind '{eff_kind}'. Choose from {SUPPORTED_PLOT_KINDS}.")

    skin = get_skin(skin_name)
    pal_colors = get_plot_palette(palette, skin)
    contrast_report = validate_skin_contrast(skin)

    eff_title = str(title or meta.get("title") or meta.get("default_title") or f"Scientific {eff_kind.title()} Plot")
    eff_sub = str(subtitle or meta.get("subtitle") or "")
    eff_slug = sanitize_slug(str(slug or eff_title))
    eff_xl = str(x_label or meta.get("x_label") or "")
    eff_yl = str(y_label or meta.get("y_label") or "")
    eff_ref_y = ref_y if ref_y is not None else _to_float(meta.get("ref_y"))
    eff_ref_lbl = str(ref_label or meta.get("ref_label") or "")

    warnings: list[str] = []
    if eff_kind == "line":
        x_name, x_vals, series = _extract_wide_or_tidy_series(
            cols, rows, x_col=x_col, y_col=y_col, series_col=series_col,
            err_col=err_col, ci_low_col=ci_low_col, ci_high_col=ci_high_col, y_cols=y_cols,
        )
        svg_text, stats = _render_line_svg(
            slug=eff_slug, title=eff_title, subtitle=eff_sub,
            x_label=eff_xl or x_name, y_label=eff_yl or "Value",
            x_vals=x_vals, series=series, palette=pal_colors, skin=skin,
            width=width, height=height, error_style=error_style,
            ref_y=eff_ref_y, ref_label=eff_ref_lbl,
        )
    elif eff_kind == "bar":
        x_name, x_vals, series = _extract_wide_or_tidy_series(
            cols, rows, x_col=x_col, y_col=y_col, series_col=series_col,
            err_col=err_col, ci_low_col=ci_low_col, ci_high_col=ci_high_col, y_cols=y_cols,
        )
        sigs = _parse_sig_specs(significance if significance is not None else meta.get("significance"))
        svg_text, stats = _render_bar_svg(
            slug=eff_slug, title=eff_title, subtitle=eff_sub,
            x_label=eff_xl or x_name, y_label=eff_yl or "Score",
            groups=x_vals, series=series, palette=pal_colors, skin=skin,
            width=width, height=height, significance=sigs, show_values=show_values,
            ref_y=eff_ref_y, ref_label=eff_ref_lbl,
        )
    elif eff_kind == "scatter":
        eff_pareto = str(pareto or meta.get("pareto") or "max-y,min-x")
        svg_text, stats = _render_scatter_svg(
            slug=eff_slug, title=eff_title, subtitle=eff_sub,
            x_label=eff_xl, y_label=eff_yl, cols=cols, rows=rows,
            x_col=x_col, y_col=y_col, series_col=series_col, label_col=label_col,
            pareto=eff_pareto, palette=pal_colors, skin=skin, width=width, height=height,
        )
    else:  # heatmap
        svg_text, stats = _render_heatmap_svg(
            slug=eff_slug, title=eff_title, subtitle=eff_sub,
            x_label=eff_xl, y_label=eff_yl, cols=cols, rows=rows,
            colormap=colormap, normalize_rows=normalize_rows, skin=skin,
            width=width, height=height,
        )

    geom = check_svg_geometry(svg_text)
    if not geom["passed"]:
        warnings.append(f"SVG geometry check issues: {'; '.join(geom['issues'])}")

    vb_w = int(round(geom["viewbox"][0])) or width
    vb_h = int(round(geom["viewbox"][1])) or height
    out_root = Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    html_path = out_root / f"{eff_slug}.html"
    svg_path = out_root / f"{eff_slug}.svg"
    png_path = out_root / f"{eff_slug}.png"

    html_doc = _wrap_html(
        svg_text, title=eff_title, template=f"plot-csv:{eff_kind}",
        skin=skin, view_w=vb_w, font_source=font_source,
    )
    html_path.write_text(html_doc, encoding="utf-8")
    svg_path.write_text(svg_text, encoding="utf-8")

    raw_scale = max(1.0, float(dpi) / 96.0)
    scale = min(4.0, raw_scale) if vb_w <= 1400 else min(3.0, raw_scale)
    rasterizer_used: str | None = None
    png_size: tuple[int, int] | None = None
    actual_png: str | None = None

    if export_png:
        probe = probe_rasterizers()
        attempts = list(probe["available"]) if rasterizer == "auto" else [rasterizer]
        errors: list[str] = []
        for cand in attempts:
            try:
                if cand == "playwright":
                    _rasterize_with_playwright(html_path, png_path, width=vb_w, height=vb_h, scale=scale)
                    rasterizer_used = "playwright"
                elif cand in ("edge", "chrome", "chromium", "env_browser"):
                    found = find_browser_executable()
                    if found is None:
                        raise RuntimeError("Browser executable not found.")
                    _rasterize_with_browser_cli(
                        found[1], svg_text, png_path, width=vb_w, height=vb_h, scale=scale, paper=skin.paper
                    )
                    rasterizer_used = f"{found[0]}_headless"
                elif cand == "cairosvg":
                    _rasterize_with_cairosvg(svg_text, png_path, scale=scale)
                    rasterizer_used = "cairosvg"
                else:
                    raise ValueError(f"Unknown rasterizer '{cand}'.")
                png_size = _stamp_png_dpi(png_path, dpi)
                actual_png = str(png_path)
                break
            except Exception as exc:
                errors.append(f"{cand}: {exc}")
        if actual_png is None:
            warnings.append(
                "PNG rasterization skipped or failed (HTML and SVG delivered cleanly). "
                + ("; ".join(errors) if errors else "No rasterizer detected.")
            )

    return {
        "slug": eff_slug,
        "kind": eff_kind,
        "palette": palette,
        "skin": skin.name,
        "contrast": contrast_report,
        "html_path": str(html_path),
        "svg_path": str(svg_path),
        "png_path": actual_png,
        "png_dpi": dpi if actual_png else None,
        "png_size": list(png_size) if png_size else None,
        "rasterizer_used": rasterizer_used,
        "geometry_check": geom,
        "stats": stats,
        "warnings": warnings,
    }
