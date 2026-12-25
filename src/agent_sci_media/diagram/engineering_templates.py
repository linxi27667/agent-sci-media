"""Four engineering & embedded-systems publication vector diagram templates.

Templates:
- timing_wave: Multi-channel digital protocol timing / waveform diagram (SPI/I2C/UART/RS485/PWM).
- hardware_topology: Power tree, isolation barriers, and MCU peripheral/bus topology diagram.
- metric_chart: Vector grouped-bar and multi-series line chart with error bars & best-value callouts.
- roadmap: Phase-grouped Gantt chart and proportional milestone timeline roadmap.

Follows the diagram-design (MIT) editorial grammar:
- 4px structural grid on designed constants, zero drop shadows, WCAG >=4.5:1 text tokens.
- Zero diagonal <line> elements (all ramps/curves/diamonds use <path>/<polyline>/<polygon>).
- Accessible <svg role="img" aria-labelledby="..."> with first-child <title>, <desc>, slug-prefixed <defs>.
- Full CJK width budgeting with >=12px Han floor and zero external network dependencies.
"""

from __future__ import annotations

import math
from typing import Any

from agent_sci_media.diagram.svg_primitives import (
    Rect,
    build_accessible_svg,
    fan_positions,
    orthogonal_path_d,
    render_connector,
    render_node_box,
    sanitize_slug,
    wrap_lines,
    xml_esc,
)
from agent_sci_media.diagram.themes import (
    FONT_MONO,
    FONT_SANS,
    Skin,
    contains_cjk,
    estimate_text_width,
    get_series_palette,
    snap4,
)

ENGINEERING_TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "timing_wave": {
        "name": "timing_wave",
        "title": "Protocol Timing / Waveform Diagram",
        "description": "Multi-channel digital timing diagram for SPI/I2C/UART/RS485/PWM with logic levels, clock edges, sampling markers, bus data blocks, and interval brackets.",
        "required_keys": ["title", "signals"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "slots",
            "unit",
            "tick_labels",
            "tick_step",
            "edges",
            "annotations",
            "legend",
            "footnote",
        ],
    },
    "hardware_topology": {
        "name": "hardware_topology",
        "title": "Hardware Bus / Power-Tree Topology Diagram",
        "description": "Left-to-right grouped hardware domain diagram (input protection -> DC-DC/LDO -> MCU -> peripherals/buses) with voltage/power rail labels, isolation barriers, and rail budget bar.",
        "required_keys": ["title", "domains"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "barriers",
            "connections",
            "rail_summary",
            "legend",
            "footnote",
        ],
    },
    "metric_chart": {
        "name": "metric_chart",
        "title": "Experimental Metric Chart (Bar / Line)",
        "description": "Publication-grade vector grouped-bar or multi-series line comparison chart with error bars, subtle gridlines, axis units, optional reference line, and best-value callouts.",
        "required_keys": ["title", "categories", "series"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "chart_type",
            "x_label",
            "y_label",
            "y_min",
            "y_max",
            "show_values",
            "show_best",
            "best_direction",
            "reference_line",
            "legend",
            "footnote",
        ],
    },
    "roadmap": {
        "name": "roadmap",
        "title": "Technical Roadmap / Gantt & Milestones",
        "description": "Research roadmap supporting phase-grouped Gantt charts (progress bars, checkpoint marker, milestone track, optional dependencies) and proportional milestone timelines.",
        "required_keys": ["title"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "mode",
            "timeline_unit",
            "total_units",
            "tick_labels",
            "phases",
            "milestones",
            "dependencies",
            "today",
            "legend",
            "footnote",
        ],
    },
}

_LINE_DASH_PATTERNS: tuple[str, ...] = ("", "6,3", "2.5,2.5", "8,3,2,3", "10,4")
_MARKER_SHAPES: tuple[str, ...] = ("circle", "square", "diamond", "triangle_up", "triangle_down")


# ---------------------------------------------------------------------------
# Shared layout & math helpers
# ---------------------------------------------------------------------------


def _render_header(
    view_w: int,
    title: str,
    subtitle: str,
    skin: Skin,
    *,
    eyebrow: str,
) -> str:
    parts: list[str] = []
    ey_cjk = contains_cjk(eyebrow)
    ey_fs = 12.0 if ey_cjk else 9.5
    ey_ff = FONT_SANS if ey_cjk else FONT_MONO
    ey_disp = eyebrow if ey_cjk else eyebrow.upper()
    ey_ls = "" if ey_cjk else ' letter-spacing="1.2"'
    parts.append(
        f'<text x="36" y="24" fill="{skin.muted}" font-size="{ey_fs:.1f}" '
        f'font-family="{xml_esc(ey_ff)}" font-weight="500"{ey_ls}>{xml_esc(ey_disp)}</text>'
    )
    parts.append(
        f'<text x="36" y="48" fill="{skin.ink}" font-size="20" font-weight="600" '
        f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(title)}</text>'
    )
    if subtitle:
        parts.append(
            f'<text x="36" y="68" fill="{skin.muted}" font-size="12" font-weight="400" '
            f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(subtitle)}</text>'
        )
    return "\n".join(parts)


def _format_num(val: float) -> str:
    if not math.isfinite(val):
        return "NaN"
    if abs(val) < 1e-12:
        return "0"
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    if abs(val) >= 100:
        return f"{val:.1f}".rstrip("0").rstrip(".")
    if abs(val) >= 1:
        return f"{val:.2f}".rstrip("0").rstrip(".")
    return f"{val:.3f}".rstrip("0").rstrip(".")


def _nice_step(span: float, target_ticks: int = 5) -> float:
    if span <= 0 or not math.isfinite(span):
        return 1.0
    rough = span / max(1, target_ticks)
    mag = 10.0 ** math.floor(math.log10(rough))
    norm = rough / mag
    if norm <= 1.0:
        nice = 1.0
    elif norm <= 2.0:
        nice = 2.0
    elif norm <= 2.5:
        nice = 2.5
    elif norm <= 5.0:
        nice = 5.0
    else:
        nice = 10.0
    return nice * mag


def nice_axis_bounds(
    lo: float,
    hi: float,
    *,
    force_zero: bool = True,
    target_ticks: int = 5,
) -> tuple[float, float, float, list[float]]:
    """Compute honest rounded axis limits and evenly spaced tick marks."""
    if lo == 0.0 and hi == 0.0:
        ticks = [0.0, 0.25, 0.5, 0.75, 1.0]
        return 0.0, 1.0, 0.25, ticks
    if lo > hi:
        lo, hi = hi, lo
    if force_zero:
        if lo >= 0.0:
            lo = 0.0
        elif hi <= 0.0:
            hi = 0.0
    span = hi - lo
    if span <= 1e-12:
        pad = max(1.0, abs(hi) * 0.2)
        lo = 0.0 if (force_zero and hi >= 0) else lo - pad
        hi = hi + pad
        span = hi - lo
    step = _nice_step(span, target_ticks=target_ticks)
    nice_lo = math.floor(lo / step + 1e-9) * step
    nice_hi = math.ceil(hi / step - 1e-9) * step
    if nice_hi <= nice_lo:
        nice_hi = nice_lo + step
    # Prevent floating drift on tick generation
    count = int(round((nice_hi - nice_lo) / step))
    count = max(1, min(12, count))
    ticks = [round(nice_lo + i * step, 10) for i in range(count + 1)]
    return nice_lo, ticks[-1], step, ticks


def _assign_lanes(intervals: list[tuple[float, float]], *, gap: float = 8.0) -> list[int]:
    """Greedy interval-packing lane assignment to prevent horizontal label overlaps."""
    indexed = sorted(enumerate(intervals), key=lambda item: (item[1][0], item[1][1]))
    lane_ends: list[float] = []
    result = [0] * len(intervals)
    for orig_idx, (start, end) in indexed:
        placed = False
        for lane_idx, last_end in enumerate(lane_ends):
            if start >= last_end + gap:
                lane_ends[lane_idx] = end
                result[orig_idx] = lane_idx
                placed = True
                break
        if not placed:
            lane_ends.append(end)
            result[orig_idx] = len(lane_ends) - 1
    return result


def _layout_legend_items(
    view_w: int,
    items: list[tuple[str, str, str]],
    *,
    margin_x: int = 36,
    label_start_offset: float = 76.0,
) -> list[list[tuple[str, str, str, float]]]:
    """Break legend items into rows that fit cleanly within view_w - margin_x."""
    if not items:
        return []
    max_x = float(view_w - margin_x)
    x0 = float(margin_x) + label_start_offset
    rows: list[list[tuple[str, str, str, float]]] = [[]]
    x = x0
    for kind, color, label in items:
        is_cjk = contains_cjk(label)
        fs = 12.0 if is_cjk else 10.0
        swatch_w = 24.0 if kind in ("box", "focal", "bar", "diamond", "dot") else 32.0
        lw = estimate_text_width(label, fs, is_mono=not is_cjk)
        item_w = swatch_w + lw + 26.0
        if rows[-1] and x + swatch_w + lw > max_x:
            rows.append([])
            x = x0
        rows[-1].append((kind, color, label, x))
        x += item_w
    return rows


def _render_wrapped_legend(
    view_w: int,
    legend_y: float,
    items: list[tuple[str, str, str]],
    skin: Skin,
    *,
    margin_x: int = 36,
    dash_map: dict[int, str] | None = None,
    marker_map: dict[int, str] | None = None,
) -> tuple[str, float]:
    """Render a wrapped horizontal legend bar and return (svg_xml, bottom_y)."""
    if not items:
        return "", legend_y
    rows = _layout_legend_items(view_w, items, margin_x=margin_x)
    row_pitch = 24.0
    parts = [
        f'<line x1="{margin_x}" y1="{legend_y:.1f}" x2="{view_w - margin_x}" y2="{legend_y:.1f}" '
        f'stroke="{skin.rule}" stroke-width="1"/>',
        f'<text x="{margin_x}" y="{legend_y + 24:.1f}" fill="{skin.muted}" font-size="9" '
        f'font-family="{xml_esc(FONT_MONO)}" font-weight="500" letter-spacing="1.4">LEGEND</text>',
    ]
    item_idx = 0
    for r_i, row in enumerate(rows):
        cy = legend_y + 21.0 + r_i * row_pitch
        for kind, color, label, x in row:
            if kind in ("box", "focal"):
                fill = skin.accent_tint if kind == "focal" else skin.surface
                parts.append(
                    f'<rect x="{x:.1f}" y="{cy - 6:.1f}" width="16" height="12" rx="2" '
                    f'fill="{fill}" stroke="{color}" stroke-width="1.2"/>'
                )
                tx = x + 24.0
            elif kind == "bar":
                parts.append(
                    f'<rect x="{x:.1f}" y="{cy - 6:.1f}" width="16" height="12" rx="2" '
                    f'fill="{color}" fill-opacity="0.26" stroke="{color}" stroke-width="1.3"/>'
                )
                tx = x + 24.0
            elif kind == "diamond":
                pts = f"{x + 7:.1f},{cy - 6:.1f} {x + 13:.1f},{cy:.1f} {x + 7:.1f},{cy + 6:.1f} {x + 1:.1f},{cy:.1f}"
                parts.append(f'<polygon points="{pts}" fill="{color}" stroke="{color}" stroke-width="1"/>')
                tx = x + 24.0
            elif kind == "dot":
                parts.append(f'<circle cx="{x + 7:.1f}" cy="{cy:.1f}" r="4.5" fill="{color}"/>')
                tx = x + 24.0
            elif kind == "dashed":
                parts.append(
                    f'<line x1="{x:.1f}" y1="{cy:.1f}" x2="{x + 22:.1f}" y2="{cy:.1f}" '
                    f'stroke="{color}" stroke-width="1.5" stroke-dasharray="4,3"/>'
                )
                tx = x + 32.0
            elif kind == "series-line":
                dash = (dash_map or {}).get(item_idx, "")
                d_attr = f' stroke-dasharray="{dash}"' if dash else ""
                parts.append(
                    f'<line x1="{x:.1f}" y1="{cy:.1f}" x2="{x + 24:.1f}" y2="{cy:.1f}" '
                    f'stroke="{color}" stroke-width="1.8"{d_attr}/>'
                )
                shape = (marker_map or {}).get(item_idx, "circle")
                parts.append(_render_marker(x + 12.0, cy, shape, color, skin.paper, size=3.8))
                tx = x + 32.0
            else:
                parts.append(
                    f'<line x1="{x:.1f}" y1="{cy:.1f}" x2="{x + 20:.1f}" y2="{cy:.1f}" '
                    f'stroke="{color}" stroke-width="1.5"/>'
                )
                parts.append(
                    f'<polygon points="{x + 20:.1f},{cy - 3:.1f} {x + 26:.1f},{cy:.1f} {x + 20:.1f},{cy + 3:.1f}" fill="{color}"/>'
                )
                tx = x + 32.0

            is_cjk = contains_cjk(label)
            fs = 12.0 if is_cjk else 10.0
            ff = FONT_SANS if is_cjk else FONT_MONO
            parts.append(
                f'<text x="{tx:.1f}" y="{cy + (4.2 if is_cjk else 3.4):.1f}" fill="{skin.soft}" '
                f'font-size="{fs:.1f}" font-family="{xml_esc(ff)}">{xml_esc(label)}</text>'
            )
            item_idx += 1
    bottom_y = legend_y + 21.0 + (len(rows) - 1) * row_pitch + 16.0
    return "\n".join(parts), bottom_y


def _render_footnote(view_w: int, y_start: float, footnote: str, skin: Skin, *, margin_x: int = 36) -> tuple[str, float]:
    if not footnote.strip():
        return "", y_start
    fs = 12.0 if contains_cjk(footnote) else 10.5
    lines = wrap_lines(footnote.strip(), view_w - margin_x * 2, fs)
    lh = fs * 1.45
    parts: list[str] = []
    y = y_start + fs
    for ln in lines:
        parts.append(
            f'<text x="{margin_x}" y="{y:.1f}" fill="{skin.muted}" font-size="{fs:.1f}" '
            f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(ln)}</text>'
        )
        y += lh
    return "\n".join(parts), y


def _render_marker(cx: float, cy: float, shape: str, color: str, paper: str, *, size: float = 4.2) -> str:
    """Render distinct point shapes so multi-series charts survive grayscale printing."""
    if shape == "square":
        return (
            f'<rect x="{cx - size:.1f}" y="{cy - size:.1f}" width="{size * 2:.1f}" height="{size * 2:.1f}" '
            f'fill="{paper}" stroke="{color}" stroke-width="1.6"/>'
        )
    if shape == "diamond":
        r = size * 1.25
        pts = f"{cx:.1f},{cy - r:.1f} {cx + r:.1f},{cy:.1f} {cx:.1f},{cy + r:.1f} {cx - r:.1f},{cy:.1f}"
        return f'<polygon points="{pts}" fill="{color}" stroke="{paper}" stroke-width="0.9"/>'
    if shape == "triangle_up":
        r = size * 1.25
        pts = f"{cx:.1f},{cy - r:.1f} {cx + r:.1f},{cy + r * 0.85:.1f} {cx - r:.1f},{cy + r * 0.85:.1f}"
        return f'<polygon points="{pts}" fill="{paper}" stroke="{color}" stroke-width="1.5"/>'
    if shape == "triangle_down":
        r = size * 1.25
        pts = f"{cx - r:.1f},{cy - r * 0.85:.1f} {cx + r:.1f},{cy - r * 0.85:.1f} {cx:.1f},{cy + r:.1f}"
        return f'<polygon points="{pts}" fill="{color}" stroke="{paper}" stroke-width="0.9"/>'
    return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{size:.1f}" fill="{color}" stroke="{paper}" stroke-width="0.9"/>'


def _hatch_pattern_def(slug: str, color: str, *, pid: str = "hatch-x", spacing: int = 8) -> str:
    """Zero-diagonal-<line> SVG diagonal hatch pattern using <path>."""
    return (
        f'<pattern id="{slug}-{pid}" width="{spacing}" height="{spacing}" patternUnits="userSpaceOnUse">'
        f'<path d="M 0 {spacing} L {spacing} 0 M {-spacing // 2} {spacing // 2} L {spacing // 2} {-spacing // 2} '
        f'M {spacing // 2} {spacing + spacing // 2} L {spacing + spacing // 2} {spacing // 2}" '
        f'stroke="{color}" stroke-width="1.0" stroke-opacity="0.32" fill="none"/>'
        f"</pattern>"
    )


def _check_focal_budget(count: int, warnings: list[str]) -> None:
    if count > 2:
        warnings.append(
            f"Design budget warning: {count} focal elements marked (recommended max is 2 for visual hierarchy)."
        )


def _fit_text_for_width(text: str, max_px: float, fs: float, *, is_mono: bool = False) -> tuple[str, bool]:
    """Return text truncated with ellipsis only if it genuinely exceeds max_px."""
    if estimate_text_width(text, fs, is_mono=is_mono) <= max_px:
        return text, False
    ell = "…"
    buf = text
    while buf and estimate_text_width(buf + ell, fs, is_mono=is_mono) > max_px:
        buf = buf[:-1]
    return (buf + ell) if buf else "", True


# ---------------------------------------------------------------------------
# Template 5: timing_wave
# ---------------------------------------------------------------------------


def _expand_wave_tokens(raw_wave: str, target_slots: int) -> list[str]:
    """Expand WaveDrom-style tokens (0/1/z/x/p/P/n/N/.) into exact length target_slots."""
    out: list[str] = []
    last = "0"
    for ch in raw_wave.strip():
        if ch in (" ", "|", "_"):
            continue
        if ch == ".":
            out.append(last)
        else:
            out.append(ch)
            last = ch
    while len(out) < target_slots:
        out.append(last)
    return out[:target_slots]


def _render_logic_waveform(
    tokens: list[str],
    x0: float,
    y_hi: float,
    y_lo: float,
    slot_w: float,
    color: str,
    *,
    slug: str,
    duty: float = 0.5,
    edge_markers: str = "none",
    marker_color: str = "",
) -> str:
    """Render logic/clock/PWM waveform with slanted transitions, Hi-Z, and unknown hatch bands."""
    y_mid = (y_hi + y_lo) / 2.0
    slant = min(4.0, slot_w * 0.08)
    duty_c = max(0.15, min(0.85, float(duty)))
    m_color = marker_color or color

    parts: list[str] = []
    main_cmds: list[str] = []
    z_cmds: list[str] = []
    edge_marks: list[tuple[float, str]] = []  # (x, "rising"|"falling")

    def level_y(state: str) -> float:
        if state == "1":
            return y_hi
        if state == "0":
            return y_lo
        return y_mid

    # Sample stream as list of (x_start, x_end, state_char) sub-intervals
    segs: list[tuple[float, float, str]] = []
    for i, tk in enumerate(tokens):
        sx = x0 + i * slot_w
        ex = sx + slot_w
        if tk in ("p", "P"):
            split = sx + slot_w * duty_c
            segs.append((sx, split, "1"))
            segs.append((split, ex, "0"))
            if tk == "P" or edge_markers in ("rising", "both"):
                edge_marks.append((sx, "rising"))
            if edge_markers == "both":
                edge_marks.append((split, "falling"))
        elif tk in ("n", "N"):
            split = sx + slot_w * duty_c
            segs.append((sx, split, "0"))
            segs.append((split, ex, "1"))
            if tk == "N" or edge_markers in ("falling", "both"):
                edge_marks.append((sx, "falling"))
            if edge_markers == "both":
                edge_marks.append((split, "rising"))
        elif tk in ("1", "h", "H"):
            segs.append((sx, ex, "1"))
        elif tk in ("0", "l", "L"):
            segs.append((sx, ex, "0"))
        elif tk in ("z", "Z"):
            segs.append((sx, ex, "z"))
        else:
            segs.append((sx, ex, "x"))

    # Merge contiguous identical states for crisp single-stroke rendering
    merged: list[tuple[float, float, str]] = []
    for sx, ex, st in segs:
        if merged and merged[-1][2] == st and abs(merged[-1][1] - sx) < 1e-6:
            merged[-1] = (merged[-1][0], ex, st)
        else:
            merged.append((sx, ex, st))

    # Draw unknown bands first (hatched envelopes)
    for sx, ex, st in merged:
        if st == "x":
            parts.append(
                f'<rect x="{sx:.1f}" y="{y_hi:.1f}" width="{max(1.0, ex - sx):.1f}" '
                f'height="{y_lo - y_hi:.1f}" fill="url(#{slug}-hatch-x)" stroke="{color}" '
                f'stroke-width="1.0" stroke-opacity="0.65"/>'
            )

    prev_st: str | None = None
    for idx, (sx, ex, st) in enumerate(merged):
        if st == "z":
            z_cmds.append(f"M {sx:.1f} {y_mid:.1f} L {ex:.1f} {y_mid:.1f}")
            prev_st = "z"
            continue
        if st == "x":
            prev_st = "x"
            continue
        yc = level_y(st)
        if prev_st in ("0", "1") and prev_st != st:
            yp = level_y(prev_st)
            s_left = max(sx - slant * 0.5, x0)
            s_right = min(sx + slant * 0.5, ex)
            main_cmds.append(f"L {s_left:.1f} {yp:.1f} L {s_right:.1f} {yc:.1f}")
            if prev_st == "0" and st == "1" and edge_markers in ("rising", "both"):
                edge_marks.append((sx, "rising"))
            elif prev_st == "1" and st == "0" and edge_markers in ("falling", "both"):
                edge_marks.append((sx, "falling"))
        else:
            if idx == 0 or prev_st in ("z", "x", None):
                main_cmds.append(f"M {sx:.1f} {yc:.1f}")
            else:
                main_cmds.append(f"L {sx:.1f} {yc:.1f}")
        end_x = ex - (slant * 0.5 if idx + 1 < len(merged) and merged[idx + 1][2] in ("0", "1") and merged[idx + 1][2] != st else 0.0)
        main_cmds.append(f"L {max(sx, end_x):.1f} {yc:.1f}")
        prev_st = st

    if z_cmds:
        parts.append(
            f'<path d="{" ".join(z_cmds)}" stroke="{color}" stroke-width="1.3" '
            f'stroke-dasharray="4,3" fill="none" stroke-opacity="0.75"/>'
        )
    if main_cmds:
        parts.append(
            f'<path d="{" ".join(main_cmds)}" stroke="{color}" stroke-width="1.75" '
            f'stroke-linejoin="round" stroke-linecap="round" fill="none"/>'
        )

    # Small crisp arrow chevrons marking active clock sampling edges
    seen_edges: set[int] = set()
    for ex_pos, kind in edge_marks:
        bucket = int(round(ex_pos))
        if bucket in seen_edges:
            continue
        seen_edges.add(bucket)
        # Skip edges outside plotted wave start unless pulse starts at slot boundary
        if kind == "rising":
            pts = f"{ex_pos:.1f},{y_mid - 4.0:.1f} {ex_pos + 3.6:.1f},{y_mid + 2.5:.1f} {ex_pos - 3.6:.1f},{y_mid + 2.5:.1f}"
        else:
            pts = f"{ex_pos:.1f},{y_mid + 4.0:.1f} {ex_pos + 3.6:.1f},{y_mid - 2.5:.1f} {ex_pos - 3.6:.1f},{y_mid - 2.5:.1f}"
        parts.append(f'<polygon points="{pts}" fill="{m_color}"/>')
    return "\n".join(parts)


def _render_timing_wave(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Protocol timing waveform diagram for {title}.")

    signals: list[dict[str, Any]] = list(spec.get("signals") or [])
    if not signals:
        raise ValueError("timing_wave spec requires a non-empty 'signals' list.")

    # Infer total slots if omitted
    explicit_slots = spec.get("slots")
    inferred = 8
    for sig in signals:
        if sig.get("wave"):
            inferred = max(inferred, len(_expand_wave_tokens(str(sig["wave"]), 0)))
        for seg in sig.get("segments") or []:
            inferred = max(inferred, int(math.ceil(float(seg.get("end", 0)))))
    slots = max(2, int(explicit_slots) if explicit_slots else inferred)

    edges: list[dict[str, Any]] = list(spec.get("edges") or [])
    annotations: list[dict[str, Any]] = list(spec.get("annotations") or [])
    unit = str(spec.get("unit") or "")

    focal_count = sum(1 for s in signals if s.get("focal")) + sum(
        1 for s in signals for seg in (s.get("segments") or []) if seg.get("focal")
    )
    _check_focal_budget(focal_count, warnings)

    # Dynamic label column width
    label_ws = [152.0]
    for sig in signals:
        nm = str(sig.get("name", ""))
        sub = str(sig.get("subtitle", ""))
        label_ws.append(estimate_text_width(nm, 13.0 if contains_cjk(nm) else 12.5) + 28.0)
        if sub:
            sc = contains_cjk(sub)
            label_ws.append(estimate_text_width(sub, 12.0 if sc else 9.5, is_mono=not sc) + 28.0)
    label_col_w = snap4(min(260.0, max(label_ws)))

    # Dynamic slot width to guarantee clean bus labels and tick readability
    slot_w = max(44.0, min(80.0, 760.0 / slots))
    for sig in signals:
        for seg in sig.get("segments") or []:
            lbl = str(seg.get("label") or "").strip()
            span = max(0.5, float(seg.get("end", 1)) - float(seg.get("start", 0)))
            if lbl and seg.get("state") not in ("z",):
                lc = contains_cjk(lbl)
                req = (estimate_text_width(lbl, 12.0 if lc else 10.5, is_mono=not lc) + 28.0) / span
                slot_w = max(slot_w, min(116.0, req))
    slot_w = float(snap4(slot_w))

    margin_l = 36
    margin_r = 40
    unit_extra = (estimate_text_width(unit, 10.0, is_mono=True) + 20.0) if unit else 0.0
    plot_x0 = float(margin_l + label_col_w + 16)
    plot_w = slots * slot_w
    plot_x1 = plot_x0 + plot_w
    view_w = snap4(max(840.0, plot_x1 + margin_r + unit_extra))

    # Measure top edge-marker label lanes
    edge_items: list[tuple[dict[str, Any], float, float, str]] = []
    for e in edges:
        lbl = str(e.get("label") or "").strip()
        ex = plot_x0 + float(e.get("slot", 0)) * slot_w
        if lbl:
            lc = contains_cjk(lbl)
            lw = estimate_text_width(lbl, 12.0 if lc else 9.5, is_mono=not lc) + 16.0
        else:
            lw = 0.0
        edge_items.append((e, ex, lw, lbl))
    edge_intervals = [(ex - lw / 2.0, ex + lw / 2.0) for _, ex, lw, lbl in edge_items if lbl]
    edge_lanes_compact = _assign_lanes(edge_intervals, gap=8.0) if edge_intervals else []
    edge_lanes: list[int] = []
    ci = 0
    for _, _, _, lbl in edge_items:
        if lbl:
            edge_lanes.append(edge_lanes_compact[ci])
            ci += 1
        else:
            edge_lanes.append(0)
    n_edge_lanes = (max(edge_lanes_compact) + 1) if edge_lanes_compact else 0

    hdr_bottom = 84 if subtitle else 64
    edge_band_h = (n_edge_lanes * 24 + 12) if n_edge_lanes else 0
    tick_y = hdr_bottom + edge_band_h + 16
    plot_y0 = tick_y + 12
    row_h = 64
    wave_pad_y = 14
    plot_h = len(signals) * row_h
    plot_y1 = plot_y0 + plot_h

    # Measure bottom annotation bracket lanes
    ann_items: list[tuple[dict[str, Any], float, float, float, str]] = []
    for a in annotations:
        sx = plot_x0 + float(a.get("start", 0)) * slot_w
        ex = plot_x0 + float(a.get("end", 0)) * slot_w
        if ex < sx:
            sx, ex = ex, sx
        lbl = str(a.get("label") or "").strip()
        lc = contains_cjk(lbl)
        lw = (estimate_text_width(lbl, 12.0 if lc else 10.0, is_mono=not lc) + 16.0) if lbl else 0.0
        ann_items.append((a, sx, ex, lw, lbl))
    ann_intervals = [(min(sx, (sx + ex) / 2.0 - lw / 2.0), max(ex, (sx + ex) / 2.0 + lw / 2.0)) for _, sx, ex, lw, _ in ann_items]
    ann_lanes = _assign_lanes(ann_intervals, gap=12.0) if ann_intervals else []
    n_ann_lanes = (max(ann_lanes) + 1) if ann_lanes else 0

    ann_top = plot_y1 + 14
    legend_y = ann_top + n_ann_lanes * 34 + (8 if n_ann_lanes else 12)

    legend_items: list[tuple[str, str, str]] = list(spec.get("legend") or [
        ("line", skin.ink, "Logic / Clock"),
        ("focal", skin.accent, "Active / Focal Bus"),
        ("box", skin.link, "Response Data"),
        ("dashed", skin.accent, "Timing Marker"),
    ])
    leg_xml, leg_bottom = _render_wrapped_legend(view_w, legend_y, legend_items, skin)
    footnote = str(spec.get("footnote") or "")
    fn_xml, fn_bottom = _render_footnote(view_w, leg_bottom + 6, footnote, skin)
    view_h = snap4(fn_bottom + 20)

    body_parts: list[str] = [_render_header(view_w, title, subtitle, skin, eyebrow="TIMING WAVEFORM")]

    # 1. Alternating subtle row backgrounds + channel dividers
    for idx in range(len(signals)):
        ry = plot_y0 + idx * row_h
        if idx % 2 == 1:
            body_parts.append(
                f'<rect x="{margin_l}" y="{ry:.1f}" width="{plot_x1 - margin_l:.1f}" '
                f'height="{row_h}" fill="{skin.paper_2}" fill-opacity="0.65"/>'
            )
        body_parts.append(
            f'<line x1="{margin_l}" y1="{ry:.1f}" x2="{plot_x1:.1f}" y2="{ry:.1f}" '
            f'stroke="{skin.rule}" stroke-width="0.9"/>'
        )
    body_parts.append(
        f'<line x1="{margin_l}" y1="{plot_y1:.1f}" x2="{plot_x1:.1f}" y2="{plot_y1:.1f}" '
        f'stroke="{skin.rule_solid}" stroke-width="1.0"/>'
    )

    # 2. Vertical slot gridlines + top ruler ticks (ticks drawn after edge lines below for zero slash-through)
    tick_labels = list(spec.get("tick_labels") or [])
    tick_step_cfg = spec.get("tick_step")
    if tick_step_cfg:
        tick_step = max(1, int(tick_step_cfg))
    else:
        tick_step = 1 if slot_w >= 32 else 2
    for s in range(slots + 1):
        gx = plot_x0 + s * slot_w
        is_major = (s % tick_step == 0) or s == slots
        body_parts.append(
            f'<line x1="{gx:.1f}" y1="{plot_y0:.1f}" x2="{gx:.1f}" y2="{plot_y1:.1f}" '
            f'stroke="{skin.rule}" stroke-width="0.9" stroke-dasharray="3,3"/>'
        )
        if is_major:
            body_parts.append(
                f'<line x1="{gx:.1f}" y1="{tick_y + 4:.1f}" x2="{gx:.1f}" y2="{plot_y0:.1f}" '
                f'stroke="{skin.rule_solid}" stroke-width="1.0"/>'
            )
    if unit:
        uc = contains_cjk(unit)
        body_parts.append(
            f'<text x="{plot_x1 + 12:.1f}" y="{tick_y:.1f}" fill="{skin.muted}" '
            f'font-size="{12.0 if uc else 9.5}" font-family="{xml_esc(FONT_SANS if uc else FONT_MONO)}" '
            f'font-weight="500">{xml_esc(unit)}</text>'
        )

    # 3. Signal left-gutter labels + waveforms / bus data blocks
    for idx, sig in enumerate(signals):
        ry = plot_y0 + idx * row_h
        cy = ry + row_h / 2.0
        y_hi = ry + wave_pad_y
        y_lo = ry + row_h - wave_pad_y
        name = str(sig.get("name", f"SIG{idx}"))
        sub = str(sig.get("subtitle", ""))
        is_focal = bool(sig.get("focal"))
        stroke_col = skin.accent if is_focal else skin.ink

        # Left label column (right-aligned 16px clear of plot_x0)
        lbl_x = plot_x0 - 16.0
        nc = contains_cjk(name)
        if sub:
            sc = contains_cjk(sub)
            body_parts.append(
                f'<text x="{lbl_x:.1f}" y="{cy - 4:.1f}" fill="{stroke_col}" '
                f'font-size="{13.0 if nc else 12.5}" font-weight="600" '
                f'font-family="{xml_esc(FONT_SANS)}" text-anchor="end">{xml_esc(name)}</text>'
            )
            body_parts.append(
                f'<text x="{lbl_x:.1f}" y="{cy + 14:.1f}" fill="{skin.soft}" '
                f'font-size="{12.0 if sc else 9.5}" '
                f'font-family="{xml_esc(FONT_SANS if sc else FONT_MONO)}" text-anchor="end">{xml_esc(sub)}</text>'
            )
        else:
            body_parts.append(
                f'<text x="{lbl_x:.1f}" y="{cy + 4.5:.1f}" fill="{stroke_col}" '
                f'font-size="{13.0 if nc else 12.5}" font-weight="600" '
                f'font-family="{xml_esc(FONT_SANS)}" text-anchor="end">{xml_esc(name)}</text>'
            )

        kind = str(sig.get("kind") or ("bus" if sig.get("segments") else "logic")).lower()
        if kind == "bus":
            segments: list[dict[str, Any]] = list(sig.get("segments") or [])
            for seg in segments:
                s0 = max(0.0, float(seg.get("start", 0)))
                s1 = min(float(slots), float(seg.get("end", s0 + 1)))
                if s1 <= s0:
                    continue
                sx = plot_x0 + s0 * slot_w
                ex = plot_x0 + s1 * slot_w
                seg_w = ex - sx
                state = str(seg.get("state") or ("focal" if seg.get("focal") else "normal")).lower()
                seg_lbl = str(seg.get("label") or "").strip()

                if state == "z":
                    body_parts.append(
                        f'<line x1="{sx:.1f}" y1="{cy:.1f}" x2="{ex:.1f}" y2="{cy:.1f}" '
                        f'stroke="{skin.muted}" stroke-width="1.3" stroke-dasharray="4,3"/>'
                    )
                    if seg_lbl and seg_w >= 34:
                        lc = contains_cjk(seg_lbl)
                        fs = 12.0 if lc else 9.0
                        lw = estimate_text_width(seg_lbl, fs, is_mono=not lc) + 8
                        if lw <= seg_w - 4:
                            body_parts.append(
                                f'<rect x="{(sx + ex - lw) / 2:.1f}" y="{cy - 9:.1f}" width="{lw:.1f}" height="18" rx="2" fill="{skin.paper}"/>'
                            )
                            body_parts.append(
                                f'<text x="{(sx + ex) / 2:.1f}" y="{cy + 4:.1f}" fill="{skin.soft}" '
                                f'font-size="{fs:.1f}" font-family="{xml_esc(FONT_SANS if lc else FONT_MONO)}" '
                                f'text-anchor="middle">{xml_esc(seg_lbl)}</text>'
                            )
                    continue

                bevel = min(6.0, seg_w * 0.22)
                pts = (
                    f"{sx:.1f},{cy:.1f} {sx + bevel:.1f},{y_hi:.1f} {ex - bevel:.1f},{y_hi:.1f} "
                    f"{ex:.1f},{cy:.1f} {ex - bevel:.1f},{y_lo:.1f} {sx + bevel:.1f},{y_lo:.1f}"
                )
                if state == "focal":
                    fill, stroke, txt_col = skin.accent_tint, skin.accent, skin.accent
                elif state == "link":
                    fill, stroke, txt_col = skin.link_tint, skin.link, skin.link
                elif state == "x":
                    fill, stroke, txt_col = f"url(#{slug}-hatch-x)", skin.muted, skin.muted
                elif state == "muted":
                    fill, stroke, txt_col = skin.paper_2, skin.rule_solid, skin.muted
                else:
                    fill, stroke, txt_col = skin.surface, skin.ink, skin.ink
                body_parts.append(
                    f'<polygon points="{pts}" fill="{skin.paper}"/>'
                    f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.3"/>'
                )
                if seg_lbl:
                    lc = contains_cjk(seg_lbl)
                    fs = 12.0 if lc else 10.5
                    ff = FONT_SANS if lc else FONT_MONO
                    avail = max(12.0, seg_w - bevel * 2 - 10.0)
                    disp, clipped = _fit_text_for_width(seg_lbl, avail, fs, is_mono=not lc)
                    if clipped:
                        warnings.append(f"Bus segment label '{seg_lbl}' truncated to fit slot width.")
                    if disp:
                        body_parts.append(
                            f'<text x="{(sx + ex) / 2:.1f}" y="{cy + 4.2:.1f}" fill="{txt_col}" '
                            f'font-size="{fs:.1f}" font-weight="600" font-family="{xml_esc(ff)}" '
                            f'text-anchor="middle">{xml_esc(disp)}</text>'
                        )
        else:
            raw_wave = str(sig.get("wave") or "0" * slots)
            tokens = _expand_wave_tokens(raw_wave, slots)
            duty = float(sig.get("duty", 0.5))
            em = str(sig.get("edge_markers") or ("rising" if kind == "clock" and "P" not in raw_wave and "N" not in raw_wave else "none"))
            m_col = skin.accent if kind == "clock" or is_focal else stroke_col
            body_parts.append(
                _render_logic_waveform(
                    tokens,
                    plot_x0,
                    y_hi,
                    y_lo,
                    slot_w,
                    stroke_col,
                    slug=slug,
                    duty=duty,
                    edge_markers=em,
                    marker_color=m_col,
                )
            )

    # 4. Vertical reference edge lines + staggered masked top capsules
    for (e, ex, lw, lbl), lane in zip(edge_items, edge_lanes, strict=True):
        role = str(e.get("role") or "accent")
        col = skin.accent if role == "accent" else (skin.link if role == "link" else skin.muted)
        if lbl:
            lc = contains_cjk(lbl)
            fs = 12.0 if lc else 9.5
            ff = FONT_SANS if lc else FONT_MONO
            bh = 20 if lc else 17
            bw = snap4(lw)
            by = hdr_bottom + (n_edge_lanes - 1 - lane) * 24
            bx = max(float(margin_l), min(float(view_w - margin_r - bw), ex - bw / 2.0))
            body_parts.append(
                f'<line x1="{ex:.1f}" y1="{by + bh:.1f}" x2="{ex:.1f}" y2="{plot_y1:.1f}" '
                f'stroke="{col}" stroke-width="1.2" stroke-dasharray="4,3"/>'
            )
            body_parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw}" height="{bh}" rx="3" '
                f'fill="{skin.paper}" stroke="{col}" stroke-width="0.9"/>'
            )
            body_parts.append(
                f'<text x="{bx + bw / 2:.1f}" y="{by + bh * 0.72:.1f}" fill="{col}" '
                f'font-size="{fs:.1f}" font-weight="500" font-family="{xml_esc(ff)}" '
                f'text-anchor="middle">{xml_esc(lbl)}</text>'
            )
        else:
            body_parts.append(
                f'<line x1="{ex:.1f}" y1="{plot_y0:.1f}" x2="{ex:.1f}" y2="{plot_y1:.1f}" '
                f'stroke="{col}" stroke-width="1.2" stroke-dasharray="4,3"/>'
            )

    # 4b. Top tick labels drawn ON TOP of vertical edge lines with opaque paper masks
    for s in range(slots + 1):
        is_major = (s % tick_step == 0) or s == slots
        if not is_major:
            continue
        gx = plot_x0 + s * slot_w
        lbl = str(tick_labels[s]) if s < len(tick_labels) else str(s)
        lc = contains_cjk(lbl)
        fs = 12.0 if lc else 9.5
        ff = FONT_SANS if lc else FONT_MONO
        tw = estimate_text_width(lbl, fs, is_mono=not lc) + 6.0
        th = 16.0 if lc else 13.0
        body_parts.append(
            f'<rect x="{gx - tw / 2:.1f}" y="{tick_y - th + 3:.1f}" width="{tw:.1f}" height="{th:.1f}" rx="2" fill="{skin.paper}"/>'
        )
        body_parts.append(
            f'<text x="{gx:.1f}" y="{tick_y:.1f}" fill="{skin.soft}" font-size="{fs:.1f}" '
            f'font-family="{xml_esc(ff)}" text-anchor="middle">{xml_esc(lbl)}</text>'
        )

    # 5. Bottom interval annotation brackets
    for (a, sx, ex, lw, lbl), lane in zip(ann_items, ann_lanes, strict=True):
        role = str(a.get("role") or "default")
        col = skin.accent if role == "accent" else (skin.link if role == "link" else skin.muted)
        marker_s = f"url(#{slug}-arrow-accent-start)" if role == "accent" else (f"url(#{slug}-arrow-link-start)" if role == "link" else f"url(#{slug}-arrow-start)")
        marker_e = f"url(#{slug}-arrow-accent)" if role == "accent" else (f"url(#{slug}-arrow-link)" if role == "link" else f"url(#{slug}-arrow)")
        by = ann_top + lane * 34 + 12
        body_parts.append(
            f'<line x1="{sx:.1f}" y1="{plot_y1 + 2:.1f}" x2="{sx:.1f}" y2="{by + 6:.1f}" '
            f'stroke="{col}" stroke-width="0.9" stroke-opacity="0.6"/>'
            f'<line x1="{ex:.1f}" y1="{plot_y1 + 2:.1f}" x2="{ex:.1f}" y2="{by + 6:.1f}" '
            f'stroke="{col}" stroke-width="0.9" stroke-opacity="0.6"/>'
        )
        if ex - sx >= 16:
            body_parts.append(
                f'<line x1="{sx + 1:.1f}" y1="{by:.1f}" x2="{ex - 1:.1f}" y2="{by:.1f}" '
                f'stroke="{col}" stroke-width="1.2" marker-start="{marker_s}" marker-end="{marker_e}"/>'
            )
        if lbl:
            lc = contains_cjk(lbl)
            fs = 12.0 if lc else 10.0
            ff = FONT_SANS if lc else FONT_MONO
            bh = 19 if lc else 16
            bw = snap4(lw)
            mid_x = (sx + ex) / 2.0
            bx = max(float(margin_l), min(float(view_w - margin_r - bw), mid_x - bw / 2.0))
            body_parts.append(
                f'<rect x="{bx:.1f}" y="{by - bh / 2:.1f}" width="{bw}" height="{bh}" rx="2" fill="{skin.paper}"/>'
            )
            body_parts.append(
                f'<text x="{bx + bw / 2:.1f}" y="{by + (4.2 if lc else 3.4):.1f}" fill="{col}" '
                f'font-size="{fs:.1f}" font-weight="500" font-family="{xml_esc(ff)}" '
                f'text-anchor="middle">{xml_esc(lbl)}</text>'
            )

    body_parts.append(leg_xml)
    if fn_xml:
        body_parts.append(fn_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        extra_defs=_hatch_pattern_def(slug, skin.muted, pid="hatch-x", spacing=8),
        diagram_type="timing_wave",
    )
    return svg, warnings


# ---------------------------------------------------------------------------
# Template 6: hardware_topology
# ---------------------------------------------------------------------------


def _render_hardware_topology(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Hardware power tree and bus topology for {title}.")

    domains: list[dict[str, Any]] = list(spec.get("domains") or [])
    if not domains:
        raise ValueError("hardware_topology spec requires a non-empty 'domains' list.")
    barriers: list[dict[str, Any]] = list(spec.get("barriers") or [])
    connections: list[dict[str, Any]] = list(spec.get("connections") or [])
    rail_summary: list[dict[str, Any]] = list(spec.get("rail_summary") or [])

    focal_count = sum(1 for d in domains for n in (d.get("nodes") or []) if n.get("focal")) + sum(
        1 for d in domains if d.get("focal")
    )
    _check_focal_budget(focal_count, warnings)

    # Map nodes to domain indices and vertical positions
    node_meta: dict[str, tuple[int, int, dict[str, Any]]] = {}
    for d_idx, dom in enumerate(domains):
        for n_idx, node in enumerate(dom.get("nodes") or []):
            nid = str(node.get("id") or node.get("name"))
            node_meta[nid] = (d_idx, n_idx, node)

    dom_id_to_idx = {str(d.get("id") or i): i for i, d in enumerate(domains)}
    barrier_after: dict[int, dict[str, Any]] = {}
    for br in barriers:
        ref = br.get("after_domain")
        if ref is None:
            continue
        if isinstance(ref, int) and 0 <= ref < len(domains) - 1:
            barrier_after[ref] = br
        elif str(ref) in dom_id_to_idx:
            idx = dom_id_to_idx[str(ref)]
            if idx < len(domains) - 1:
                barrier_after[idx] = br

    # Compute per-domain widths and per-corridor widths
    dom_pad_x = 16
    dom_ws: list[int] = []
    for dom in domains:
        cand_ws = [164.0]
        dn = str(dom.get("name") or "")
        ds = str(dom.get("subtitle") or "")
        cand_ws.append(estimate_text_width(dn, 13.0) + dom_pad_x * 2 + 12)
        if ds:
            sc = contains_cjk(ds)
            cand_ws.append(estimate_text_width(ds, 12.0 if sc else 9.5, is_mono=not sc) + dom_pad_x * 2 + 12)
        for node in dom.get("nodes") or []:
            nn = str(node.get("name") or node.get("id") or "")
            ns = str(node.get("subtitle") or "")
            cand_ws.append(estimate_text_width(nn, 13.0 if contains_cjk(nn) else 12.5) + 32 + dom_pad_x * 2)
            if ns:
                sc = contains_cjk(ns)
                cand_ws.append(estimate_text_width(ns, 12.0 if sc else 10.0, is_mono=not sc) + 32 + dom_pad_x * 2)
        dom_ws.append(min(280, snap4(max(cand_ws))))

    # Classify connections: same-domain vertical, adjacent cross-domain, multi-hop bypass
    same_dom_conns: list[tuple[int, dict[str, Any]]] = []
    adj_conns: dict[int, list[tuple[int, dict[str, Any]]]] = {i: [] for i in range(max(0, len(domains) - 1))}
    bypass_conns: list[tuple[int, dict[str, Any]]] = []
    for idx_c, c in enumerate(connections):
        src, dst = str(c.get("from", "")), str(c.get("to", ""))
        if src not in node_meta or dst not in node_meta:
            continue
        sd, _, _ = node_meta[src]
        dd, _, _ = node_meta[dst]
        if sd == dd:
            same_dom_conns.append((idx_c, c))
        elif dd == sd + 1:
            adj_conns[sd].append((idx_c, c))
        else:
            bypass_conns.append((idx_c, c))

    # Dynamic corridor widths based on crossing labels and barriers
    corridor_ws: list[int] = []
    for ci in range(max(0, len(domains) - 1)):
        base = 160 if ci in barrier_after else 92
        max_lbl = 0.0
        for _, c in adj_conns[ci]:
            lbl = str(c.get("label") or "").strip()
            if lbl:
                lc = contains_cjk(lbl)
                max_lbl = max(max_lbl, estimate_text_width(lbl, 12.0 if lc else 9.5, is_mono=not lc) + 32)
        if ci in barrier_after:
            br = barrier_after[ci]
            bl = str(br.get("label") or "")
            bs = str(br.get("subtitle") or "")
            bmax = max(
                estimate_text_width(bl, 12.0 if contains_cjk(bl) else 9.5, is_mono=not contains_cjk(bl)) + 24,
                estimate_text_width(bs, 12.0 if contains_cjk(bs) else 9.5, is_mono=not contains_cjk(bs)) + 24,
            )
            # Keep enough clear horizontal room right of the isolation double-line for bus labels
            base = max(base, snap4(bmax), snap4(max_lbl + 68))
        corridor_ws.append(max(base, snap4(max_lbl + 24)))

    margin_x = 36
    total_content_w = sum(dom_ws) + sum(corridor_ws)
    view_w = snap4(max(920, total_content_w + margin_x * 2))
    # Distribute extra slack if view_w grew past content
    extra_x = view_w - margin_x * 2 - total_content_w
    start_x = float(margin_x + extra_x // 2)

    # Vertical layout: compute tallest domain column (with extra vertical gap for labeled intra-column edges)
    node_h = 78
    dom_hdr_h = 62
    dom_pad_b = 18
    labeled_same_pairs = {
        (str(c["from"]), str(c["to"])) for _, c in same_dom_conns if str(c.get("label") or "").strip()
    }
    dom_node_ys: list[list[float]] = []
    max_dom_h = 180
    for dom in domains:
        nodes = list(dom.get("nodes") or [])
        ys: list[float] = []
        yc = float(dom_hdr_h)
        for ni, node in enumerate(nodes):
            ys.append(yc)
            if ni + 1 < len(nodes):
                id_a = str(node.get("id") or node.get("name"))
                id_b = str(nodes[ni + 1].get("id") or nodes[ni + 1].get("name"))
                has_lbl = (id_a, id_b) in labeled_same_pairs or (id_b, id_a) in labeled_same_pairs
                yc += node_h + (56 if has_lbl else 28)
            else:
                yc += node_h
        dom_node_ys.append(ys)
        max_dom_h = max(max_dom_h, int(math.ceil(yc + dom_pad_b)))

    barrier_top_pad = 36 if barriers else 0
    hdr_bottom = (88 if subtitle else 68) + barrier_top_pad
    dom_y = float(hdr_bottom)
    dom_rects: list[Rect] = []
    node_rects: dict[str, Rect] = {}
    xc = start_x
    for d_idx, dom in enumerate(domains):
        dw = dom_ws[d_idx]
        dr = Rect(xc, dom_y, dw, max_dom_h, str(dom.get("name", "")))
        dom_rects.append(dr)
        nodes = list(dom.get("nodes") or [])
        # Vertically center sparse domains (e.g., single MCU hub) for visual poise
        if nodes:
            first_top = dom_node_ys[d_idx][0]
            last_bot = dom_node_ys[d_idx][-1] + node_h
            col_span = last_bot - first_top
            inner_avail = max_dom_h - dom_hdr_h - dom_pad_b
            shift = max(0.0, (inner_avail - col_span) / 2.0)
            for ni, node in enumerate(nodes):
                nid = str(node.get("id") or node.get("name"))
                nr = Rect(xc + dom_pad_x, dom_y + dom_node_ys[d_idx][ni] + shift, dw - dom_pad_x * 2, node_h, str(node.get("name", nid)))
                node_rects[nid] = nr
        xc += dw + (corridor_ws[d_idx] if d_idx < len(corridor_ws) else 0)

    barrier_bot_pad = 34 if any(b.get("subtitle") for b in barriers) else (12 if barriers else 0)
    bypass_band_h = (len(bypass_conns) * 32 + 24) if bypass_conns else 0
    after_doms_y = dom_y + max_dom_h + barrier_bot_pad

    rail_y = after_doms_y + bypass_band_h + (20 if rail_summary else 0)
    rail_h = 56 if rail_summary else 0
    legend_y = rail_y + rail_h + 24

    legend_items: list[tuple[str, str, str]] = list(spec.get("legend") or [
        ("accent-line", skin.accent, "Power Rail"),
        ("link-line", skin.link, "Isolated / External Bus"),
        ("line", skin.muted, "Local Peripheral Bus"),
        ("focal", skin.accent, "Core Controller"),
    ])
    leg_xml, leg_bottom = _render_wrapped_legend(view_w, legend_y, legend_items, skin)
    footnote = str(spec.get("footnote") or "")
    fn_xml, fn_bottom = _render_footnote(view_w, leg_bottom + 6, footnote, skin)
    view_h = snap4(fn_bottom + 20)

    body_parts: list[str] = [_render_header(view_w, title, subtitle, skin, eyebrow="HARDWARE TOPOLOGY")]

    # 1. Domain containers (background layer)
    for d_idx, (dr, dom) in enumerate(zip(dom_rects, domains, strict=True)):
        is_focal_dom = bool(dom.get("focal"))
        z_fill = skin.accent_tint if is_focal_dom else skin.paper_2
        z_stroke = skin.accent if is_focal_dom else skin.rule_solid
        body_parts.append(
            f'<rect x="{dr.x:.1f}" y="{dr.y:.1f}" width="{dr.w:.1f}" height="{dr.h:.1f}" '
            f'rx="8" fill="{z_fill}" stroke="{z_stroke}" stroke-width="1.2"/>'
        )
        tag = str(dom.get("tag") or f"DOMAIN {d_idx + 1}")
        tc = contains_cjk(tag)
        tc_ls = "" if tc else ' letter-spacing="1.0"'
        body_parts.append(
            f'<text x="{dr.x + 14:.1f}" y="{dr.y + 18:.1f}" fill="{skin.accent if is_focal_dom else skin.muted}" '
            f'font-size="{12.0 if tc else 9.0}" font-family="{xml_esc(FONT_SANS if tc else FONT_MONO)}" '
            f'font-weight="600"{tc_ls}>{xml_esc(tag if tc else tag.upper())}</text>'
        )
        body_parts.append(
            f'<text x="{dr.x + 14:.1f}" y="{dr.y + 38:.1f}" fill="{skin.ink}" '
            f'font-size="13.5" font-weight="600" font-family="{xml_esc(FONT_SANS)}">{xml_esc(str(dom.get("name", "")))}</text>'
        )
        ds = str(dom.get("subtitle") or "")
        if ds:
            sc = contains_cjk(ds)
            body_parts.append(
                f'<text x="{dr.x + 14:.1f}" y="{dr.y + 54:.1f}" fill="{skin.soft}" '
                f'font-size="{12.0 if sc else 9.5}" font-family="{xml_esc(FONT_SANS if sc else FONT_MONO)}">'
                f"{xml_esc(ds)}</text>"
            )

    # 2. Electrical isolation barriers (drawn behind connectors' masks, with top/bottom badges clear of nodes)
    for d_idx, br in barrier_after.items():
        left_edge = dom_rects[d_idx].right
        right_edge = dom_rects[d_idx + 1].x
        # Place isolation barrier slightly left of center when labels live on destination runs
        bx_mid = left_edge + (right_edge - left_edge) * 0.34 if adj_conns.get(d_idx) else (left_edge + right_edge) / 2.0
        y_top = dom_y - 8
        y_bot = dom_y + max_dom_h + 8
        body_parts.append(
            f'<line x1="{bx_mid - 4:.1f}" y1="{y_top:.1f}" x2="{bx_mid - 4:.1f}" y2="{y_bot:.1f}" '
            f'stroke="{skin.accent}" stroke-width="1.3" stroke-dasharray="5,4"/>'
            f'<line x1="{bx_mid + 4:.1f}" y1="{y_top:.1f}" x2="{bx_mid + 4:.1f}" y2="{y_bot:.1f}" '
            f'stroke="{skin.accent}" stroke-width="1.3" stroke-dasharray="5,4"/>'
        )
        bl = str(br.get("label") or "Isolation")
        bc = contains_cjk(bl)
        bw = snap4(estimate_text_width(bl, 12.0 if bc else 9.5, is_mono=not bc) + 18)
        bh = 22 if bc else 18
        body_parts.append(
            f'<rect x="{bx_mid - bw / 2:.1f}" y="{y_top - bh - 4:.1f}" width="{bw}" height="{bh}" rx="3" '
            f'fill="{skin.accent_tint}" stroke="{skin.accent}" stroke-width="1.0"/>'
            f'<text x="{bx_mid:.1f}" y="{y_top - bh * 0.28 - 4:.1f}" fill="{skin.accent}" '
            f'font-size="{12.0 if bc else 9.5}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS if bc else FONT_MONO)}" text-anchor="middle">{xml_esc(bl)}</text>'
        )
        bs = str(br.get("subtitle") or "")
        if bs:
            sc = contains_cjk(bs)
            sw = snap4(estimate_text_width(bs, 12.0 if sc else 9.5, is_mono=not sc) + 16)
            sh = 20 if sc else 17
            body_parts.append(
                f'<rect x="{bx_mid - sw / 2:.1f}" y="{y_bot + 4:.1f}" width="{sw}" height="{sh}" rx="3" '
                f'fill="{skin.paper}" stroke="{skin.accent}" stroke-width="0.9"/>'
                f'<text x="{bx_mid:.1f}" y="{y_bot + 4 + sh * 0.72:.1f}" fill="{skin.accent}" '
                f'font-size="{12.0 if sc else 9.5}" font-weight="500" '
                f'font-family="{xml_esc(FONT_SANS if sc else FONT_MONO)}" text-anchor="middle">{xml_esc(bs)}</text>'
            )

    # 3. Pre-allocate fanned attachment points for cross-domain edges (zero overlapping arrows)
    out_edges_by_src: dict[str, list[int]] = {}
    in_edges_by_dst: dict[str, list[int]] = {}
    all_cross = [(i, c) for i, c in enumerate(connections) if node_meta.get(str(c.get("from", "")), (-1,))[0] != node_meta.get(str(c.get("to", "")), (-2,))[0]]
    for idx_c, c in all_cross:
        src, dst = str(c.get("from", "")), str(c.get("to", ""))
        if src in node_rects and dst in node_rects:
            out_edges_by_src.setdefault(src, []).append(idx_c)
            in_edges_by_dst.setdefault(dst, []).append(idx_c)

    out_ys: dict[tuple[int, str], float] = {}
    for src, lst in out_edges_by_src.items():
        # Sort by target center Y to minimize line crossings!
        lst_sorted = sorted(lst, key=lambda idx_c: node_rects[str(connections[idx_c]["to"])].cy)
        r = node_rects[src]
        for idx_c, py in zip(lst_sorted, fan_positions(r.y + 8, r.h - 16, len(lst_sorted)), strict=True):
            out_ys[(idx_c, src)] = py

    in_ys: dict[tuple[int, str], float] = {}
    for dst, lst in in_edges_by_dst.items():
        lst_sorted = sorted(lst, key=lambda idx_c: node_rects[str(connections[idx_c]["from"])].cy)
        r = node_rects[dst]
        for idx_c, py in zip(lst_sorted, fan_positions(r.y + 8, r.h - 16, len(lst_sorted)), strict=True):
            in_ys[(idx_c, dst)] = py

    # 4. Draw connectors BEFORE node boxes (z-order contract)
    for _, c in same_dom_conns:
        r0 = node_rects[str(c["from"])]
        r1 = node_rects[str(c["to"])]
        lbl = str(c.get("label") or "")
        role = str(c.get("role") or "accent")
        if r0.y < r1.y:
            pts = [(r0.cx, r0.bottom), (r1.cx, r1.y)]
            mid_y = (r0.bottom + r1.y) / 2.0
        else:
            pts = [(r0.cx, r0.y), (r1.cx, r1.bottom)]
            mid_y = (r0.y + r1.bottom) / 2.0
        body_parts.append(
            render_connector(
                pts,
                slug,
                skin,
                role=role,
                dashed=bool(c.get("dashed")),
                bidirectional=bool(c.get("bidirectional")),
                label=lbl,
                label_pos=(r0.cx, mid_y),
                label_orientation="right",
                stroke_width=1.4 if role == "accent" else 1.25,
            )
        )

    for ci, clist in adj_conns.items():
        if not clist:
            continue
        left_x = dom_rects[ci].right
        right_x = dom_rects[ci + 1].x
        has_bar = ci in barrier_after
        bx_bar = (left_x + (right_x - left_x) * 0.34) if has_bar else ((left_x + right_x) / 2.0)
        # Keep elbow turns neatly staggered inside the left portion of the corridor
        turn_start = left_x + 12
        turn_span = max(16.0, (bx_bar - 18) - turn_start) if has_bar else max(24.0, right_x - left_x - 24)
        turn_xs = fan_positions(turn_start, turn_span, len(clist))
        for k, (idx_c, c) in enumerate(clist):
            src, dst = str(c["from"]), str(c["to"])
            r0, r1 = node_rects[src], node_rects[dst]
            y0 = out_ys.get((idx_c, src), r0.cy)
            y1 = in_ys.get((idx_c, dst), r1.cy)
            tx = turn_xs[k]
            if abs(y0 - y1) < 2.0:
                pts = [(r0.right, y0), (r1.x, y0)]
                lpos = (((bx_bar + 12) + r1.x) / 2.0, y0) if has_bar else ((r0.right + r1.x) / 2.0, y0)
            else:
                pts = [(r0.right, y0), (tx, y0), (tx, y1), (r1.x, y1)]
                # Anchor label cleanly on the destination horizontal run (well-separated across targets!)
                if has_bar:
                    lpos = (((bx_bar + 12) + r1.x) / 2.0, y1)
                else:
                    lpos = ((tx + r1.x) / 2.0, y1)
            role = str(c.get("role") or "default")
            body_parts.append(
                render_connector(
                    pts,
                    slug,
                    skin,
                    role=role,
                    dashed=bool(c.get("dashed")),
                    bidirectional=bool(c.get("bidirectional")),
                    label=str(c.get("label") or ""),
                    label_pos=lpos,
                    label_orientation="above",
                    stroke_width=1.4 if role == "accent" else 1.25,
                )
            )

    for b_i, (_, c) in enumerate(bypass_conns):
        src, dst = str(c["from"]), str(c["to"])
        r0, r1 = node_rects[src], node_rects[dst]
        sd, dd = node_meta[src][0], node_meta[dst][0]
        by = dom_y + max_dom_h + barrier_bot_pad + 18 + b_i * 32
        sx = r0.cx
        ex = r1.cx
        pts = [(sx, r0.bottom), (sx, by), (ex, by), (ex, r1.bottom)]
        role = str(c.get("role") or "link")
        # Route outside source/target domain boxes cleanly if there are nodes below r0 or r1
        if sd != dd:
            pts = [(r0.cx, r0.bottom), (r0.cx, by), (r1.cx, by), (r1.cx, r1.bottom)]
        body_parts.append(
            render_connector(
                pts,
                slug,
                skin,
                role=role,
                dashed=bool(c.get("dashed", True)),
                bidirectional=bool(c.get("bidirectional")),
                label=str(c.get("label") or ""),
                label_pos=((r0.cx + r1.cx) / 2.0, by),
                label_orientation="above",
            )
        )

    # 5. Draw node boxes on top of connector strokes
    for dom in domains:
        for node in dom.get("nodes") or []:
            nid = str(node.get("id") or node.get("name"))
            nr = node_rects[nid]
            treat = "focal" if node.get("focal") else str(node.get("treatment") or "backend")
            tag = str(node.get("tag") or node.get("rail") or "")
            body_parts.append(
                render_node_box(
                    nr,
                    str(node.get("name") or nid),
                    skin,
                    subtitle=str(node.get("subtitle") or ""),
                    tag=tag,
                    treatment=treat,
                )
            )

    # 6. Optional bottom power rail budget summary strip
    if rail_summary:
        rw_total = view_w - margin_x * 2
        rgap = 12
        rw = snap4((rw_total - (len(rail_summary) - 1) * rgap) / len(rail_summary), mode="floor")
        rx = float(margin_x)
        for rs in rail_summary:
            rname = str(rs.get("rail") or "")
            rload = str(rs.get("load") or "")
            rpow = str(rs.get("power") or "")
            body_parts.append(
                f'<rect x="{rx:.1f}" y="{rail_y:.1f}" width="{rw}" height="{rail_h}" rx="6" '
                f'fill="{skin.paper_2}" stroke="{skin.rule_solid}" stroke-width="1.0"/>'
                f'<rect x="{rx:.1f}" y="{rail_y:.1f}" width="4" height="{rail_h}" rx="2" fill="{skin.accent}"/>'
                f'<text x="{rx + 14:.1f}" y="{rail_y + 24:.1f}" fill="{skin.ink}" font-size="13" '
                f'font-weight="600" font-family="{xml_esc(FONT_SANS)}">{xml_esc(rname)}</text>'
            )
            if rpow:
                pc = contains_cjk(rpow)
                body_parts.append(
                    f'<text x="{rx + rw - 12:.1f}" y="{rail_y + 24:.1f}" fill="{skin.accent}" '
                    f'font-size="{12.0 if pc else 11.0}" font-weight="600" '
                    f'font-family="{xml_esc(FONT_SANS if pc else FONT_MONO)}" text-anchor="end">{xml_esc(rpow)}</text>'
                )
            if rload:
                lc = contains_cjk(rload)
                body_parts.append(
                    f'<text x="{rx + 14:.1f}" y="{rail_y + 44:.1f}" fill="{skin.soft}" '
                    f'font-size="{12.0 if lc else 10.0}" '
                    f'font-family="{xml_esc(FONT_SANS if lc else FONT_MONO)}">{xml_esc(rload)}</text>'
                )
            rx += rw + rgap

    body_parts.append(leg_xml)
    if fn_xml:
        body_parts.append(fn_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        diagram_type="hardware_topology",
    )
    return svg, warnings


# ---------------------------------------------------------------------------
# Template 7: metric_chart (grouped_bar | line)
# ---------------------------------------------------------------------------


def _render_metric_chart(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Quantitative comparison chart for {title}.")

    chart_type = str(spec.get("chart_type") or "grouped_bar").strip().lower()
    if chart_type in ("bar", "bars", "column"):
        chart_type = "grouped_bar"
    if chart_type not in ("grouped_bar", "line"):
        raise ValueError(f"Unsupported chart_type '{chart_type}'. Use 'grouped_bar' or 'line'.")

    categories: list[str] = [str(c) for c in (spec.get("categories") or [])]
    series: list[dict[str, Any]] = list(spec.get("series") or [])
    if not categories or not series:
        raise ValueError("metric_chart spec requires non-empty 'categories' and 'series'.")
    if len(series) > 5:
        warnings.append(f"Design budget warning: {len(series)} series plotted (recommended max is 5).")

    focal_count = sum(1 for s in series if s.get("focal"))
    _check_focal_budget(focal_count, warnings)

    x_label = str(spec.get("x_label") or "")
    y_label = str(spec.get("y_label") or "")
    show_values = bool(spec.get("show_values", True))
    show_best = bool(spec.get("show_best", True))
    best_dir = str(spec.get("best_direction") or "max").lower()
    ref_line: dict[str, Any] | None = spec.get("reference_line")

    # Collect raw bounds including error bars and reference line
    raw_vals: list[float] = []
    for s in series:
        vals = list(s.get("values") or [])
        errs = list(s.get("errors") or [])
        for i, v in enumerate(vals):
            if v is None:
                continue
            fv = float(v)
            ev = float(errs[i]) if i < len(errs) and errs[i] is not None else 0.0
            raw_vals.append(fv - abs(ev))
            raw_vals.append(fv + abs(ev))
    if ref_line and ref_line.get("value") is not None:
        raw_vals.append(float(ref_line["value"]))
    if not raw_vals:
        raw_vals = [0.0, 1.0]

    data_lo = min(raw_vals)
    data_hi = max(raw_vals)
    explicit_ymin = spec.get("y_min")
    explicit_ymax = spec.get("y_max")

    truncated_bar = False
    if explicit_ymin is not None:
        req_lo = float(explicit_ymin)
        if chart_type == "grouped_bar" and req_lo > 0.0:
            truncated_bar = True
            warnings.append(
                f"Honest-data notice: bar chart y_min={_format_num(req_lo)} does not start at 0; axis break symbol drawn."
            )
        y_lo, y_hi, step, ticks = nice_axis_bounds(
            req_lo,
            float(explicit_ymax) if explicit_ymax is not None else data_hi,
            force_zero=False,
        )
        if explicit_ymax is not None:
            y_hi = max(y_lo + step, float(explicit_ymax))
            if ticks[-1] < y_hi - 1e-9:
                ticks = [t for t in ticks if t <= y_hi + 1e-9]
                if abs(ticks[-1] - y_hi) > 1e-6:
                    ticks.append(y_hi)
        elif y_lo < req_lo:
            y_lo = req_lo
            ticks = [t for t in ticks if t >= y_lo - 1e-9]
            if not ticks or abs(ticks[0] - y_lo) > 1e-6:
                ticks.insert(0, y_lo)
    else:
        force_zero = chart_type == "grouped_bar" or (data_lo >= 0.0 and data_lo < 0.35 * max(data_hi, 1e-9))
        y_lo, y_hi, step, ticks = nice_axis_bounds(
            data_lo,
            float(explicit_ymax) if explicit_ymax is not None else data_hi,
            force_zero=force_zero,
        )
    # Give headroom for value labels above tallest error bar / marker
    if explicit_ymax is None and show_values:
        if data_hi > y_hi - step * 0.25:
            y_hi = y_hi + step
            ticks.append(round(y_hi, 10))

    # Measure axis margins dynamically so zero labels clip
    max_tick_w = max(estimate_text_width(_format_num(t), 10.0, is_mono=True) for t in ticks)
    y_title_pad = 28.0 if y_label else 0.0
    margin_l = snap4(36.0 + y_title_pad + max_tick_w + 14.0)

    ref_lbl_w = 0.0
    if ref_line and ref_line.get("label"):
        rl = str(ref_line["label"])
        rc = contains_cjk(rl)
        ref_lbl_w = estimate_text_width(rl, 12.0 if rc else 9.5, is_mono=not rc) + 20.0
    margin_r = snap4(max(44.0, (ref_lbl_w + 36.0) if ref_line else 44.0))

    n_cat = len(categories)
    n_ser = len(series)
    max_cat_w = max(estimate_text_width(c, 12.0 if contains_cjk(c) else 11.0) for c in categories)
    if chart_type == "grouped_bar":
        min_pitch = max(max_cat_w + 24.0, n_ser * 38.0 + 34.0, 120.0)
    else:
        min_pitch = max(max_cat_w + 28.0, 110.0)
    plot_w = float(snap4(max(680.0, n_cat * min_pitch)))
    view_w = snap4(margin_l + plot_w + margin_r)

    hdr_bottom = 92 if subtitle else 72
    plot_y0 = float(hdr_bottom + 14)
    plot_h = 312.0
    plot_y1 = plot_y0 + plot_h
    x_tick_y = plot_y1 + 22.0
    x_title_y = x_tick_y + (24.0 if x_label else 0.0)
    legend_y = x_title_y + 20.0

    # Color + dash + marker assignments
    palette = get_series_palette(skin)
    non_focal_idx = 0
    ser_colors: list[str] = []
    ser_dashes: list[str] = []
    ser_markers: list[str] = []
    for s in series:
        if s.get("focal"):
            ser_colors.append(skin.accent)
            ser_dashes.append("")
            ser_markers.append("circle")
        else:
            ser_colors.append(palette[non_focal_idx % len(palette)])
            ser_dashes.append(_LINE_DASH_PATTERNS[(non_focal_idx + 1) % len(_LINE_DASH_PATTERNS)])
            ser_markers.append(_MARKER_SHAPES[(non_focal_idx + 1) % len(_MARKER_SHAPES)])
            non_focal_idx += 1

    legend_items: list[tuple[str, str, str]] = list(spec.get("legend") or [])
    dash_map: dict[int, str] = {}
    marker_map: dict[int, str] = {}
    if not legend_items:
        for si, s in enumerate(series):
            kind = "bar" if chart_type == "grouped_bar" else "series-line"
            legend_items.append((kind, ser_colors[si], str(s.get("name", f"S{si + 1}"))))
            dash_map[si] = ser_dashes[si]
            marker_map[si] = ser_markers[si]

    leg_xml, leg_bottom = _render_wrapped_legend(
        view_w,
        legend_y,
        legend_items,
        skin,
        dash_map=dash_map,
        marker_map=marker_map,
    )
    footnote = str(spec.get("footnote") or "")
    fn_xml, fn_bottom = _render_footnote(view_w, leg_bottom + 6, footnote, skin)
    view_h = snap4(fn_bottom + 20)

    def y_to_px(v: float) -> float:
        return plot_y1 - ((v - y_lo) / (y_hi - y_lo)) * plot_h

    body_parts: list[str] = [
        _render_header(
            view_w,
            title,
            subtitle,
            skin,
            eyebrow="METRIC CHART · BAR" if chart_type == "grouped_bar" else "METRIC CHART · LINE",
        )
    ]

    # Plot background frame (clean editorial white/surface tint)
    body_parts.append(
        f'<rect x="{margin_l}" y="{plot_y0:.1f}" width="{plot_w:.1f}" height="{plot_h:.1f}" '
        f'fill="{skin.surface}" stroke="none"/>'
    )

    # 1. Horizontal gridlines & Y ticks
    for t in ticks:
        ty = y_to_px(t)
        is_base = abs(t - y_lo) < 1e-9
        is_zero = abs(t) < 1e-9 and not is_base
        if is_base:
            body_parts.append(
                f'<line x1="{margin_l}" y1="{ty:.1f}" x2="{margin_l + plot_w:.1f}" y2="{ty:.1f}" '
                f'stroke="{skin.ink}" stroke-width="1.2"/>'
            )
        else:
            body_parts.append(
                f'<line x1="{margin_l}" y1="{ty:.1f}" x2="{margin_l + plot_w:.1f}" y2="{ty:.1f}" '
                f'stroke="{skin.ink if is_zero else skin.rule}" stroke-width="{"1.0" if is_zero else "0.9"}" '
                f'stroke-opacity="{"0.35" if is_zero else "0.85"}"/>'
            )
        body_parts.append(
            f'<text x="{margin_l - 10}" y="{ty + 3.6:.1f}" fill="{skin.soft}" font-size="10.0" '
            f'font-family="{xml_esc(FONT_MONO)}" text-anchor="end">{xml_esc(_format_num(t))}</text>'
        )

    # Y axis line
    body_parts.append(
        f'<line x1="{margin_l}" y1="{plot_y0:.1f}" x2="{margin_l}" y2="{plot_y1:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.1"/>'
    )
    if truncated_bar:
        # Clean non-diagonal-<line> axis-break symbol near bottom of Y axis
        by = plot_y1 - 12.0
        body_parts.append(
            f'<rect x="{margin_l - 6}" y="{by - 4:.1f}" width="12" height="8" fill="{skin.paper}"/>'
            f'<path d="M {margin_l - 6} {by - 1:.1f} L {margin_l + 6} {by - 5:.1f} '
            f'M {margin_l - 6} {by + 5:.1f} L {margin_l + 6} {by + 1:.1f}" '
            f'stroke="{skin.accent}" stroke-width="1.3" fill="none"/>'
        )

    # Optional rotated Y-axis title
    if y_label:
        yc = contains_cjk(y_label)
        y_mid = plot_y0 + plot_h / 2.0
        y_tx = 22.0
        body_parts.append(
            f'<text x="{y_tx:.1f}" y="{y_mid:.1f}" fill="{skin.muted}" '
            f'font-size="{12.0 if yc else 11.0}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS if yc else FONT_MONO)}" text-anchor="middle" '
            f'transform="rotate(-90 {y_tx:.1f} {y_mid:.1f})">{xml_esc(y_label)}</text>'
        )

    # Optional horizontal reference line: dashed rule drawn BEHIND data bars/text; label placed cleanly in right margin!
    ref_line_xml = ""
    ref_badge_xml = ""
    if ref_line and ref_line.get("value") is not None:
        rv = float(ref_line["value"])
        if y_lo <= rv <= y_hi:
            ry = y_to_px(rv)
            rlbl = str(ref_line.get("label") or f"Ref {_format_num(rv)}")
            rc = contains_cjk(rlbl)
            fs = 12.0 if rc else 9.5
            rw = snap4(estimate_text_width(rlbl, fs, is_mono=not rc) + 14)
            rh = 21 if rc else 17
            rx = margin_l + plot_w + 8
            ref_line_xml = (
                f'<line x1="{margin_l}" y1="{ry:.1f}" x2="{margin_l + plot_w:.1f}" y2="{ry:.1f}" '
                f'stroke="{skin.link}" stroke-width="1.25" stroke-dasharray="6,4"/>'
            )
            ref_badge_xml = (
                f'<line x1="{margin_l + plot_w:.1f}" y1="{ry:.1f}" x2="{rx:.1f}" y2="{ry:.1f}" '
                f'stroke="{skin.link}" stroke-width="1.1"/>'
                f'<rect x="{rx:.1f}" y="{ry - rh / 2:.1f}" width="{rw}" height="{rh}" rx="3" '
                f'fill="{skin.link_tint}" stroke="{skin.link}" stroke-width="0.9"/>'
                f'<text x="{rx + rw / 2:.1f}" y="{ry + (4.2 if rc else 3.3):.1f}" fill="{skin.link}" '
                f'font-size="{fs:.1f}" font-weight="500" '
                f'font-family="{xml_esc(FONT_SANS if rc else FONT_MONO)}" text-anchor="middle">{xml_esc(rlbl)}</text>'
            )

    if ref_line_xml:
        body_parts.append(ref_line_xml)

    extra_defs = ""
    if chart_type == "grouped_bar":
        cat_pitch = plot_w / n_cat
        group_w = cat_pitch * 0.72
        bar_gap = 4.0 if n_ser > 1 else 0.0
        bar_w = max(14.0, (group_w - bar_gap * (n_ser - 1)) / n_ser)
        actual_group_w = bar_w * n_ser + bar_gap * (n_ser - 1)

        if skin.name == "mono-print":
            extra_defs = _hatch_pattern_def(slug, skin.ink, pid="bar-hatch", spacing=6)

        for ci, cat in enumerate(categories):
            cx_center = margin_l + (ci + 0.5) * cat_pitch
            group_x0 = cx_center - actual_group_w / 2.0

            # Identify best series value within this category
            best_si: int | None = None
            best_val: float | None = None
            if show_best:
                for si, s in enumerate(series):
                    vals = s.get("values") or []
                    if ci >= len(vals) or vals[ci] is None:
                        continue
                    fv = float(vals[ci])
                    if best_val is None or (fv > best_val if best_dir == "max" else fv < best_val):
                        best_val = fv
                        best_si = si

            for si, s in enumerate(series):
                vals = s.get("values") or []
                errs = s.get("errors") or []
                if ci >= len(vals) or vals[ci] is None:
                    continue
                fv = float(vals[ci])
                ev = abs(float(errs[ci])) if ci < len(errs) and errs[ci] is not None else 0.0
                bx = group_x0 + si * (bar_w + bar_gap)
                y_val = y_to_px(max(y_lo, min(y_hi, fv)))
                y_zero = y_to_px(max(y_lo, min(y_hi, 0.0)))
                top_y = min(y_val, y_zero)
                bh = max(1.0, abs(y_zero - y_val))
                col = ser_colors[si]
                is_focal = bool(s.get("focal"))
                fill_op = "0.34" if is_focal else "0.20"
                sw = "1.5" if is_focal else "1.1"
                fill_attr = f"url(#{slug}-bar-hatch)" if (skin.name == "mono-print" and si == 1) else col
                body_parts.append(
                    f'<rect data-series="{xml_esc(str(s.get("name", si)))}" data-category="{xml_esc(cat)}" '
                    f'data-value="{_format_num(fv)}" x="{bx:.1f}" y="{top_y:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
                    f'rx="2" fill="{skin.paper}"/>'
                    f'<rect x="{bx:.1f}" y="{top_y:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="2" '
                    f'fill="{fill_attr}" fill-opacity="{fill_op}" stroke="{col}" stroke-width="{sw}"/>'
                )
                label_anchor_y = top_y
                if ev > 0:
                    err_top = y_to_px(min(y_hi, fv + ev))
                    err_bot = y_to_px(max(y_lo, fv - ev))
                    cap_hw = min(6.0, bar_w * 0.25)
                    ecx = bx + bar_w / 2.0
                    body_parts.append(
                        f'<line x1="{ecx:.1f}" y1="{err_top:.1f}" x2="{ecx:.1f}" y2="{err_bot:.1f}" '
                        f'stroke="{skin.ink}" stroke-width="1.2"/>'
                        f'<line x1="{ecx - cap_hw:.1f}" y1="{err_top:.1f}" x2="{ecx + cap_hw:.1f}" y2="{err_top:.1f}" '
                        f'stroke="{skin.ink}" stroke-width="1.2"/>'
                        f'<line x1="{ecx - cap_hw:.1f}" y1="{err_bot:.1f}" x2="{ecx + cap_hw:.1f}" y2="{err_bot:.1f}" '
                        f'stroke="{skin.ink}" stroke-width="1.2"/>'
                    )
                    label_anchor_y = err_top

                if show_values:
                    is_best = best_si == si
                    vt = _format_num(fv)
                    v_col = skin.accent if is_best and is_focal else (skin.ink if is_best else skin.muted)
                    vy = max(plot_y0 + 18.0, label_anchor_y - 7.0)
                    vw = estimate_text_width(vt, 9.5, is_mono=True) + 6.0
                    body_parts.append(
                        f'<rect x="{bx + bar_w / 2 - vw / 2:.1f}" y="{vy - 9.5:.1f}" width="{vw:.1f}" height="12.5" rx="2" fill="{skin.surface}"/>'
                    )
                    body_parts.append(
                        f'<text x="{bx + bar_w / 2:.1f}" y="{vy:.1f}" fill="{v_col}" '
                        f'font-size="9.5" font-weight="{"700" if is_best else "500"}" '
                        f'font-family="{xml_esc(FONT_MONO)}" text-anchor="middle">{xml_esc(vt)}</text>'
                    )
                    if is_best:
                        # Clean geometric crown dot above best bar value
                        body_parts.append(
                            f'<polygon points="{bx + bar_w / 2:.1f},{vy - 15:.1f} '
                            f'{bx + bar_w / 2 + 3.5:.1f},{vy - 10:.1f} {bx + bar_w / 2 - 3.5:.1f},{vy - 10:.1f}" '
                            f'fill="{v_col}"/>'
                        )

            cc = contains_cjk(cat)
            body_parts.append(
                f'<text x="{cx_center:.1f}" y="{x_tick_y:.1f}" fill="{skin.ink}" '
                f'font-size="{12.0 if cc else 11.0}" font-weight="600" '
                f'font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">{xml_esc(cat)}</text>'
            )
    else:
        # Multi-series line chart (zero diagonal <line>; uses <polyline>)
        xs = [margin_l + (plot_w * i / max(1, n_cat - 1)) if n_cat > 1 else margin_l + plot_w / 2.0 for i in range(n_cat)]
        # Faint vertical category guide lines
        for x, cat in zip(xs, categories, strict=True):
            body_parts.append(
                f'<line x1="{x:.1f}" y1="{plot_y0:.1f}" x2="{x:.1f}" y2="{plot_y1:.1f}" '
                f'stroke="{skin.rule}" stroke-width="0.8" stroke-dasharray="3,3"/>'
            )
            cc = contains_cjk(cat)
            body_parts.append(
                f'<text x="{x:.1f}" y="{x_tick_y:.1f}" fill="{skin.ink}" '
                f'font-size="{12.0 if cc else 11.0}" font-weight="600" '
                f'font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">{xml_esc(cat)}</text>'
            )

        best_global: tuple[float, float, float, str, int] | None = None  # (val, px, py, sname, si)
        # Error bars behind polylines
        for si, s in enumerate(series):
            vals = s.get("values") or []
            errs = s.get("errors") or []
            col = ser_colors[si]
            for i, v in enumerate(vals):
                if v is None or i >= len(xs):
                    continue
                ev = abs(float(errs[i])) if i < len(errs) and errs[i] is not None else 0.0
                if ev <= 0:
                    continue
                px = xs[i]
                et = y_to_px(min(y_hi, float(v) + ev))
                eb = y_to_px(max(y_lo, float(v) - ev))
                body_parts.append(
                    f'<line x1="{px:.1f}" y1="{et:.1f}" x2="{px:.1f}" y2="{eb:.1f}" '
                    f'stroke="{col}" stroke-width="1.0" stroke-opacity="0.72"/>'
                    f'<line x1="{px - 4:.1f}" y1="{et:.1f}" x2="{px + 4:.1f}" y2="{et:.1f}" '
                    f'stroke="{col}" stroke-width="1.0" stroke-opacity="0.72"/>'
                    f'<line x1="{px - 4:.1f}" y1="{eb:.1f}" x2="{px + 4:.1f}" y2="{eb:.1f}" '
                    f'stroke="{col}" stroke-width="1.0" stroke-opacity="0.72"/>'
                )

        # Draw non-focal series first, focal series last on top
        draw_order = [i for i, s in enumerate(series) if not s.get("focal")] + [
            i for i, s in enumerate(series) if s.get("focal")
        ]
        for si in draw_order:
            s = series[si]
            vals = s.get("values") or []
            col = ser_colors[si]
            is_focal = bool(s.get("focal"))
            pts: list[tuple[float, float, float]] = []
            for i, v in enumerate(vals):
                if v is None or i >= len(xs):
                    continue
                fv = float(v)
                px, py = xs[i], y_to_px(fv)
                pts.append((px, py, fv))
                if show_best and (
                    best_global is None or (fv > best_global[0] if best_dir == "max" else fv < best_global[0])
                ):
                    best_global = (fv, px, py, str(s.get("name", f"S{si + 1}")), si)
            if not pts:
                continue
            if is_focal and len(pts) >= 2 and y_lo <= 0.0 <= y_hi:
                base_y = y_to_px(0.0)
                poly_pts = " ".join(f"{px:.1f},{py:.1f}" for px, py, _ in pts)
                poly_pts += f" {pts[-1][0]:.1f},{base_y:.1f} {pts[0][0]:.1f},{base_y:.1f}"
                body_parts.append(f'<polygon points="{poly_pts}" fill="{col}" fill-opacity="0.07"/>')
            line_pts = " ".join(f"{px:.1f},{py:.1f}" for px, py, _ in pts)
            dash = ser_dashes[si]
            d_attr = f' stroke-dasharray="{dash}"' if dash else ""
            raw_joined = ",".join(_format_num(v) for _, _, v in pts)
            body_parts.append(
                f'<polyline data-series="{xml_esc(str(s.get("name", si)))}" data-values="{raw_joined}" '
                f'points="{line_pts}" fill="none" stroke="{col}" stroke-width="{"2.2" if is_focal else "1.45"}" '
                f'stroke-linejoin="round" stroke-linecap="round"{d_attr}/>'
            )
            for px, py, _ in pts:
                body_parts.append(_render_marker(px, py, ser_markers[si], col, skin.paper, size=4.6 if is_focal else 3.6))

        if show_best and best_global is not None:
            bv, bpx, bpy, bname, bsi = best_global
            bcol = ser_colors[bsi]
            lbl = f"Best: {_format_num(bv)}"
            bw = snap4(estimate_text_width(lbl, 9.5, is_mono=True) + 14)
            bh = 17
            above = bpy - bh - 12 >= plot_y0
            ry = bpy - bh - 10 if above else bpy + 10
            rx = max(margin_l + 4, min(margin_l + plot_w - bw - 4, bpx - bw / 2.0))
            body_parts.append(
                f'<rect x="{rx:.1f}" y="{ry:.1f}" width="{bw}" height="{bh}" rx="3" '
                f'fill="{skin.paper}" stroke="{bcol}" stroke-width="1.0"/>'
                f'<text x="{rx + bw / 2:.1f}" y="{ry + bh * 0.72:.1f}" fill="{bcol}" '
                f'font-size="9.5" font-weight="600" font-family="{xml_esc(FONT_MONO)}" '
                f'text-anchor="middle">{xml_esc(lbl)}</text>'
            )

    if ref_badge_xml:
        body_parts.append(ref_badge_xml)

    if x_label:
        xc = contains_cjk(x_label)
        body_parts.append(
            f'<text x="{margin_l + plot_w / 2:.1f}" y="{x_title_y:.1f}" fill="{skin.muted}" '
            f'font-size="{12.0 if xc else 11.0}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS if xc else FONT_MONO)}" text-anchor="middle">{xml_esc(x_label)}</text>'
        )

    body_parts.append(leg_xml)
    if fn_xml:
        body_parts.append(fn_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        extra_defs=extra_defs,
        diagram_type="metric_chart",
    )
    return svg, warnings


# ---------------------------------------------------------------------------
# Template 8: roadmap (gantt | milestone)
# ---------------------------------------------------------------------------


def _render_roadmap_gantt(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Research roadmap Gantt chart for {title}.")

    phases: list[dict[str, Any]] = list(spec.get("phases") or [])
    milestones: list[dict[str, Any]] = list(spec.get("milestones") or [])
    dependencies: list[dict[str, Any]] = list(spec.get("dependencies") or [])
    today: dict[str, Any] | None = spec.get("today")
    unit = str(spec.get("timeline_unit") or "")

    # Infer total timeline units
    max_at = 1.0
    for ph in phases:
        for t in ph.get("tasks") or []:
            max_at = max(max_at, float(t.get("end", 0)))
    for ms in milestones:
        max_at = max(max_at, float(ms.get("at", 0)))
    if today and today.get("at") is not None:
        max_at = max(max_at, float(today["at"]))
    tick_labels: list[str] = [str(x) for x in (spec.get("tick_labels") or [])]
    total_units = float(spec.get("total_units") or max(len(tick_labels), math.ceil(max_at)))
    total_units = max(1.0, total_units)

    focal_count = sum(1 for ph in phases for t in (ph.get("tasks") or []) if t.get("focal")) + sum(
        1 for ms in milestones if ms.get("focal")
    )
    _check_focal_budget(focal_count, warnings)

    # Dynamic left task label width
    cand_ws = [196.0]
    for ph in phases:
        pn = str(ph.get("name") or "")
        cand_ws.append(estimate_text_width(pn, 12.5) + 32.0)
        for t in ph.get("tasks") or []:
            tn = str(t.get("name") or t.get("id") or "")
            cand_ws.append(estimate_text_width(tn, 12.0 if contains_cjk(tn) else 11.5) + 28.0)
    label_col_w = snap4(min(300.0, max(cand_ws)))

    margin_l = 36
    margin_r = 40
    tl_x0 = float(margin_l + label_col_w + 16)
    tl_w = float(snap4(max(640.0, total_units * 84.0)))
    tl_w = min(920.0, tl_w)
    tl_x1 = tl_x0 + tl_w
    view_w = snap4(tl_x1 + margin_r)

    def t_to_x(v: float) -> float:
        return tl_x0 + (max(0.0, min(total_units, v)) / total_units) * tl_w

    today_pad = 28 if today else 0
    hdr_bottom = 86 if subtitle else 66
    axis_y = hdr_bottom + today_pad + 18
    cursor_y = axis_y + 16

    row_h = 38
    phase_hdr_h = 28
    phase_gap = 12
    phase_layouts: list[tuple[dict[str, Any], float, float, list[tuple[dict[str, Any], float]]]] = []
    task_rects: dict[str, Rect] = {}
    for ph in phases:
        ph_top = cursor_y
        y_row = ph_top + phase_hdr_h + 4
        t_rows: list[tuple[dict[str, Any], float]] = []
        for t in ph.get("tasks") or []:
            t_rows.append((t, y_row))
            tid = str(t.get("id") or t.get("name") or "")
            sx = t_to_x(float(t.get("start", 0)))
            ex = t_to_x(float(t.get("end", 0)))
            bar_w = max(8.0, ex - sx)
            task_rects[tid] = Rect(sx, y_row + 7, bar_w, 24, str(t.get("name", tid)))
            y_row += row_h
        ph_bot = y_row + 6
        phase_layouts.append((ph, ph_top, ph_bot, t_rows))
        cursor_y = ph_bot + phase_gap

    # Milestone track (dedicated band below phases so diamonds never cover task bars)
    ms_track_h = 0
    ms_lane_items: list[tuple[dict[str, Any], float, float, str]] = []
    ms_lanes: list[int] = []
    ms_y = cursor_y + 18
    if milestones:
        for ms in milestones:
            mx = t_to_x(float(ms.get("at", 0)))
            ml = str(ms.get("label") or "")
            mc = contains_cjk(ml)
            mw = estimate_text_width(ml, 12.0 if mc else 10.0, is_mono=not mc) + 16.0
            ms_lane_items.append((ms, mx, mw, ml))
        ms_intervals = [(mx - mw / 2.0, mx + mw / 2.0) for _, mx, mw, _ in ms_lane_items]
        ms_lanes = _assign_lanes(ms_intervals, gap=10.0)
        n_ms_lanes = (max(ms_lanes) + 1) if ms_lanes else 1
        ms_track_h = 28 + n_ms_lanes * 24 + 10
        cursor_y = ms_y + ms_track_h

    legend_y = cursor_y + 12
    legend_items: list[tuple[str, str, str]] = list(spec.get("legend") or [
        ("bar", skin.muted, "Planned / Completed"),
        ("focal", skin.accent, "Critical Path"),
        ("diamond", skin.accent, "Milestone"),
        ("dashed", skin.link, "Check Node"),
    ])
    leg_xml, leg_bottom = _render_wrapped_legend(view_w, legend_y, legend_items, skin)
    footnote = str(spec.get("footnote") or "")
    fn_xml, fn_bottom = _render_footnote(view_w, leg_bottom + 6, footnote, skin)
    view_h = snap4(fn_bottom + 20)

    body_parts: list[str] = [_render_header(view_w, title, subtitle, skin, eyebrow="ROADMAP · GANTT")]

    # 1. Time axis header + vertical gridlines
    n_ticks = len(tick_labels) if tick_labels else int(round(total_units))
    n_ticks = max(1, n_ticks)
    tick_pitch = tl_w / n_ticks
    grid_bottom = ms_y + 10 if milestones else cursor_y - phase_gap
    for i in range(n_ticks + 1):
        gx = tl_x0 + i * tick_pitch
        body_parts.append(
            f'<line x1="{gx:.1f}" y1="{axis_y + 6:.1f}" x2="{gx:.1f}" y2="{grid_bottom:.1f}" '
            f'stroke="{skin.rule}" stroke-width="0.9" stroke-dasharray="3,3"/>'
        )
    body_parts.append(
        f'<line x1="{margin_l}" y1="{axis_y + 8:.1f}" x2="{tl_x1:.1f}" y2="{axis_y + 8:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.0"/>'
    )

    dep_sources = {str(dep.get("from", "")) for dep in dependencies}

    # 2. Phase containers + task rows + bars
    for ph, ph_top, ph_bot, t_rows in phase_layouts:
        body_parts.append(
            f'<rect x="{margin_l}" y="{ph_top:.1f}" width="{tl_x1 - margin_l:.1f}" height="{ph_bot - ph_top:.1f}" '
            f'rx="6" fill="{skin.paper_2}" fill-opacity="0.58" stroke="{skin.rule_solid}" stroke-width="0.9"/>'
        )
        ptag = str(ph.get("tag") or "")
        pname = str(ph.get("name") or "")
        head_x = float(margin_l + 12)
        if ptag:
            tc = contains_cjk(ptag)
            tw = snap4(estimate_text_width(ptag, 12.0 if tc else 9.0, is_mono=not tc) + 12)
            th = 18 if tc else 16
            body_parts.append(
                f'<rect x="{head_x:.1f}" y="{ph_top + 6:.1f}" width="{tw}" height="{th}" rx="2" '
                f'fill="{skin.surface}" stroke="{skin.rule_solid}" stroke-width="0.8"/>'
                f'<text x="{head_x + tw / 2:.1f}" y="{ph_top + 6 + th * 0.74:.1f}" fill="{skin.muted}" '
                f'font-size="{12.0 if tc else 9.0}" font-weight="600" '
                f'font-family="{xml_esc(FONT_SANS if tc else FONT_MONO)}" text-anchor="middle">{xml_esc(ptag)}</text>'
            )
            head_x += tw + 10
        body_parts.append(
            f'<text x="{head_x:.1f}" y="{ph_top + 20:.1f}" fill="{skin.ink}" '
            f'font-size="12.5" font-weight="600" font-family="{xml_esc(FONT_SANS)}">{xml_esc(pname)}</text>'
        )

        for t, y_row in t_rows:
            tid = str(t.get("id") or t.get("name") or "")
            tname = str(t.get("name") or tid)
            tr = task_rects[tid]
            is_focal = bool(t.get("focal"))
            prog = t.get("progress")
            prog_f = max(0.0, min(1.0, float(prog))) if prog is not None else 0.0
            base_col = skin.accent if is_focal else skin.muted
            fill_bg = skin.accent_tint if is_focal else skin.surface

            body_parts.append(
                f'<text x="{tl_x0 - 14:.1f}" y="{y_row + 23:.1f}" fill="{skin.accent if is_focal else skin.ink}" '
                f'font-size="12.0" font-weight="{"600" if is_focal else "500"}" '
                f'font-family="{xml_esc(FONT_SANS)}" text-anchor="end">{xml_esc(tname)}</text>'
            )
            # Planned duration bar
            body_parts.append(
                f'<rect x="{tr.x:.1f}" y="{tr.y:.1f}" width="{tr.w:.1f}" height="{tr.h:.1f}" rx="4" '
                f'fill="{fill_bg}" stroke="{base_col}" stroke-width="{"1.3" if is_focal else "1.0"}"/>'
            )
            # Progress inner fill
            if prog_f > 0.0:
                pw = max(4.0, (tr.w - 2.0) * prog_f)
                body_parts.append(
                    f'<rect x="{tr.x + 1:.1f}" y="{tr.y + 1:.1f}" width="{pw:.1f}" height="{tr.h - 2:.1f}" rx="3" '
                    f'fill="{base_col}" fill-opacity="{"0.32" if is_focal else "0.24"}"/>'
                )
            # Progress percentage label (keep clear of outgoing dependency connectors!)
            if prog is not None:
                plbl = f"{int(round(prog_f * 100))}%"
                plw = estimate_text_width(plbl, 9.5, is_mono=True)
                has_out_dep = tid in dep_sources
                if has_out_dep and tr.w >= plw + 16:
                    lx, anchor = tr.right - 8.0, "end"
                elif has_out_dep:
                    lx, anchor = tr.x - 8.0, "end"
                elif tr.right + 8 + plw <= tl_x1:
                    lx, anchor = tr.right + 8.0, "start"
                elif tr.w >= plw + 16:
                    lx, anchor = tr.right - 8.0, "end"
                else:
                    lx, anchor = tr.x - 8.0, "end"
                body_parts.append(
                    f'<text x="{lx:.1f}" y="{tr.cy + 3.4:.1f}" fill="{base_col}" font-size="9.5" '
                    f'font-weight="600" font-family="{xml_esc(FONT_MONO)}" text-anchor="{anchor}">{plbl}</text>'
                )

    # 3. Optional dependency orthogonal dashed connectors
    for dep in dependencies:
        src_id, dst_id = str(dep.get("from", "")), str(dep.get("to", ""))
        if src_id not in task_rects or dst_id not in task_rects:
            continue
        r0, r1 = task_rects[src_id], task_rects[dst_id]
        if r1.x >= r0.right + 14:
            mx = (r0.right + r1.x) / 2.0
            pts = [(r0.right, r0.cy), (mx, r0.cy), (mx, r1.cy), (r1.x, r1.cy)]
        else:
            step_x = min(tl_x1 - 4, r0.right + 12)
            mid_y = (r0.bottom + r1.y) / 2.0 if r1.y >= r0.bottom else r0.bottom + 8
            pts = [(r0.right, r0.cy), (step_x, r0.cy), (step_x, mid_y), (r1.x - 10, mid_y), (r1.x - 10, r1.cy), (r1.x, r1.cy)]
        body_parts.append(
            f'<path d="{orthogonal_path_d(pts, radius=5.0)}" stroke="{skin.soft}" stroke-width="1.0" '
            f'stroke-dasharray="3,2" fill="none" marker-end="url(#{slug}-arrow)"/>'
        )

    # 4. Today / checkpoint vertical dashed line
    if today and today.get("at") is not None:
        tx = t_to_x(float(today["at"]))
        tlbl = str(today.get("label") or "Today")
        tc = contains_cjk(tlbl)
        tw = snap4(estimate_text_width(tlbl, 12.0 if tc else 9.5, is_mono=not tc) + 16)
        th = 20 if tc else 17
        bx = max(tl_x0, min(tl_x1 - tw, tx - tw / 2.0))
        by = hdr_bottom + 2
        body_parts.append(
            f'<line x1="{tx:.1f}" y1="{by + th:.1f}" x2="{tx:.1f}" y2="{grid_bottom:.1f}" '
            f'stroke="{skin.link}" stroke-width="1.4" stroke-dasharray="5,4"/>'
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{tw}" height="{th}" rx="3" '
            f'fill="{skin.link_tint}" stroke="{skin.link}" stroke-width="0.9"/>'
            f'<text x="{bx + tw / 2:.1f}" y="{by + th * 0.72:.1f}" fill="{skin.link}" '
            f'font-size="{12.0 if tc else 9.5}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS if tc else FONT_MONO)}" text-anchor="middle">{xml_esc(tlbl)}</text>'
        )

    # 4b. Draw time-axis labels AFTER today dashed line with opaque paper masks (zero slash-through!)
    for i in range(n_ticks):
        lbl = tick_labels[i] if i < len(tick_labels) else f"{i + 1}{unit}"
        cx = tl_x0 + (i + 0.5) * tick_pitch
        lc = contains_cjk(lbl)
        fs = 12.0 if lc else 10.0
        lw = estimate_text_width(lbl, fs, is_mono=not lc) + 8.0
        lh = 17.0 if lc else 14.0
        body_parts.append(
            f'<rect x="{cx - lw / 2:.1f}" y="{axis_y - lh + 4:.1f}" width="{lw:.1f}" height="{lh:.1f}" rx="2" fill="{skin.paper}"/>'
        )
        body_parts.append(
            f'<text x="{cx:.1f}" y="{axis_y:.1f}" fill="{skin.soft}" '
            f'font-size="{fs:.1f}" font-weight="500" '
            f'font-family="{xml_esc(FONT_SANS if lc else FONT_MONO)}" text-anchor="middle">{xml_esc(lbl)}</text>'
        )

    # 5. Dedicated milestone track at bottom
    if milestones:
        body_parts.append(
            f'<text x="{tl_x0 - 14:.1f}" y="{ms_y + 14:.1f}" fill="{skin.muted}" font-size="12.0" '
            f'font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="end">关键里程碑</text>'
            f'<line x1="{tl_x0:.1f}" y1="{ms_y + 10:.1f}" x2="{tl_x1:.1f}" y2="{ms_y + 10:.1f}" '
            f'stroke="{skin.rule_solid}" stroke-width="1.5"/>'
        )
        for (ms, mx, mw, ml), lane in zip(ms_lane_items, ms_lanes, strict=True):
            is_focal = bool(ms.get("focal"))
            col = skin.accent if is_focal else skin.ink
            my = ms_y + 10.0
            dr = 7.0 if is_focal else 5.5
            pts = f"{mx:.1f},{my - dr:.1f} {mx + dr:.1f},{my:.1f} {mx:.1f},{my + dr:.1f} {mx - dr:.1f},{my:.1f}"
            lbl_y = my + 24.0 + lane * 24.0
            if lane > 0:
                body_parts.append(
                    f'<line x1="{mx:.1f}" y1="{my + dr:.1f}" x2="{mx:.1f}" y2="{lbl_y - 12:.1f}" '
                    f'stroke="{col}" stroke-width="0.9" stroke-dasharray="2,2"/>'
                )
            body_parts.append(f'<polygon points="{pts}" fill="{col}" stroke="{skin.paper}" stroke-width="1.0"/>')
            mc = contains_cjk(ml)
            bx = max(float(margin_l), min(float(view_w - margin_r - mw), mx - mw / 2.0))
            body_parts.append(
                f'<text x="{bx + mw / 2:.1f}" y="{lbl_y:.1f}" fill="{col}" '
                f'font-size="{12.0 if mc else 10.0}" font-weight="{"600" if is_focal else "500"}" '
                f'font-family="{xml_esc(FONT_SANS if mc else FONT_MONO)}" text-anchor="middle">{xml_esc(ml)}</text>'
            )

    body_parts.append(leg_xml)
    if fn_xml:
        body_parts.append(fn_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        diagram_type="roadmap",
    )
    return svg, warnings


def _render_roadmap_milestone(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    """Proportional horizontal milestone timeline with collision-free alternating cards."""
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Milestone timeline roadmap for {title}.")

    milestones: list[dict[str, Any]] = list(spec.get("milestones") or [])
    if not milestones:
        raise ValueError("roadmap milestone mode requires a non-empty 'milestones' list.")

    focal_count = sum(1 for ms in milestones if ms.get("focal"))
    _check_focal_budget(focal_count, warnings)

    ats = [float(ms.get("at", i)) for i, ms in enumerate(milestones)]
    min_at, max_at = min(ats), max(ats)
    span = max(1e-6, max_at - min_at) if max_at > min_at else 1.0
    unit = str(spec.get("timeline_unit") or "")

    margin_x = 48
    card_ws: list[float] = []
    for ms in milestones:
        ml = str(ms.get("label") or "")
        msu = str(ms.get("subtitle") or "")
        w1 = estimate_text_width(ml, 12.5) + 28
        w2 = estimate_text_width(msu, 12.0 if contains_cjk(msu) else 9.5, is_mono=not contains_cjk(msu)) + 28
        card_ws.append(min(216.0, max(132.0, float(snap4(max(w1, w2))))))

    view_w = snap4(max(960.0, len(milestones) * 148.0 + margin_x * 2))
    axis_x0 = float(margin_x + 76)
    axis_x1 = float(view_w - margin_x - 76)

    def at_to_x(v: float) -> float:
        return axis_x0 + ((v - min_at) / span) * (axis_x1 - axis_x0) if max_at > min_at else (axis_x0 + axis_x1) / 2.0

    # Alternating above/below assignment + lane packing within each side
    above_idxs: list[int] = []
    below_idxs: list[int] = []
    order = sorted(range(len(milestones)), key=lambda i: ats[i])
    for pos, i in enumerate(order):
        if pos % 2 == 0:
            above_idxs.append(i)
        else:
            below_idxs.append(i)

    def _pack_side(idxs: list[int]) -> dict[int, int]:
        if not idxs:
            return {}
        iv = []
        for i in idxs:
            cx = max(float(margin_x) + card_ws[i] / 2.0, min(float(view_w - margin_x) - card_ws[i] / 2.0, at_to_x(ats[i])))
            iv.append((cx - card_ws[i] / 2.0, cx + card_ws[i] / 2.0))
        lanes = _assign_lanes(iv, gap=10.0)
        return {idx: lane for idx, lane in zip(idxs, lanes, strict=True)}

    above_lanes = _pack_side(above_idxs)
    below_lanes = _pack_side(below_idxs)
    n_above = (max(above_lanes.values()) + 1) if above_lanes else 1
    n_below = (max(below_lanes.values()) + 1) if below_lanes else 1

    card_h = 68.0
    lane_pitch = card_h + 18.0
    hdr_bottom = 86 if subtitle else 66
    axis_y = float(hdr_bottom + 24 + n_above * lane_pitch + 14)
    bottom_cards_end = axis_y + 28 + n_below * lane_pitch
    legend_y = bottom_cards_end + 16
    legend_items: list[tuple[str, str, str]] = list(spec.get("legend") or [
        ("dot", skin.ink, "Milestone"),
        ("focal", skin.accent, "Key Gate / Deliverable"),
    ])
    leg_xml, leg_bottom = _render_wrapped_legend(view_w, legend_y, legend_items, skin)
    footnote = str(spec.get("footnote") or "")
    fn_xml, fn_bottom = _render_footnote(view_w, leg_bottom + 6, footnote, skin)
    view_h = snap4(fn_bottom + 20)

    body_parts: list[str] = [_render_header(view_w, title, subtitle, skin, eyebrow="ROADMAP · MILESTONES")]

    # Main horizontal timeline baseline
    body_parts.append(
        f'<line x1="{axis_x0 - 24:.1f}" y1="{axis_y:.1f}" x2="{axis_x1 + 24:.1f}" y2="{axis_y:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.8" marker-end="url(#{slug}-arrow)"/>'
    )
    if unit:
        uc = contains_cjk(unit)
        body_parts.append(
            f'<text x="{axis_x1 + 32:.1f}" y="{axis_y + 4:.1f}" fill="{skin.muted}" '
            f'font-size="{12.0 if uc else 9.5}" font-family="{xml_esc(FONT_SANS if uc else FONT_MONO)}">{xml_esc(unit)}</text>'
        )

    # Drops & event cards (drop lines before cards for clean z-order)
    for i, ms in enumerate(milestones):
        ax = at_to_x(ats[i])
        is_focal = bool(ms.get("focal"))
        col = skin.accent if is_focal else skin.ink
        cw = card_ws[i]
        cx = max(float(margin_x) + cw / 2.0, min(float(view_w - margin_x) - cw / 2.0, ax))
        is_above = i in above_lanes
        lane = above_lanes[i] if is_above else below_lanes[i]
        cy_top = (axis_y - 26 - card_h - lane * lane_pitch) if is_above else (axis_y + 26 + lane * lane_pitch)
        r = Rect(cx - cw / 2.0, cy_top, cw, card_h, str(ms.get("label", "")))
        attach_y = r.bottom if is_above else r.y

        if abs(ax - cx) < 1.0:
            body_parts.append(
                f'<line x1="{ax:.1f}" y1="{axis_y:.1f}" x2="{ax:.1f}" y2="{attach_y:.1f}" '
                f'stroke="{col}" stroke-width="1.1"/>'
            )
        else:
            mid_y = (axis_y + attach_y) / 2.0
            pts = [(ax, axis_y), (ax, mid_y), (cx, mid_y), (cx, attach_y)]
            body_parts.append(
                f'<path d="{orthogonal_path_d(pts, radius=6.0)}" stroke="{col}" stroke-width="1.1" fill="none"/>'
            )

        body_parts.append(
            f'<circle cx="{ax:.1f}" cy="{axis_y:.1f}" r="{"6.5" if is_focal else "4.8"}" '
            f'fill="{col}" stroke="{skin.paper}" stroke-width="1.5"/>'
        )
        body_parts.append(
            render_node_box(
                r,
                str(ms.get("label") or ""),
                skin,
                subtitle=str(ms.get("subtitle") or ""),
                tag=str(ms.get("tag") or f"{_format_num(ats[i])}{unit}"),
                treatment="focal" if is_focal else "backend",
            )
        )

    body_parts.append(leg_xml)
    if fn_xml:
        body_parts.append(fn_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        diagram_type="roadmap",
    )
    return svg, warnings


def _render_roadmap(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    mode = str(spec.get("mode") or ("gantt" if spec.get("phases") else "milestone")).strip().lower()
    if mode == "gantt":
        return _render_roadmap_gantt(spec, skin)
    if mode in ("milestone", "milestones", "timeline"):
        return _render_roadmap_milestone(spec, skin)
    raise ValueError(f"Unsupported roadmap mode '{mode}'. Use 'gantt' or 'milestone'.")


def render_engineering_template(template_name: str, spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    t = template_name.strip().lower()
    if t == "timing_wave":
        return _render_timing_wave(spec, skin)
    if t == "hardware_topology":
        return _render_hardware_topology(spec, skin)
    if t == "metric_chart":
        return _render_metric_chart(spec, skin)
    if t == "roadmap":
        return _render_roadmap(spec, skin)
    raise ValueError(f"Unknown engineering template '{template_name}'.")
