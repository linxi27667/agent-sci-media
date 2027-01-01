"""Four publication-grade scientific & hardware vector SVG templates (v0.4 expansion).

Templates:
- hardware_block_diagram: Central SoC/MCU/FPGA block surrounded by zoned peripheral banks & orthogonal buses.
- protocol_sequence:      Participant lifelines, activation bars, numbered sync/async/self arrows & phase bands.
- confusion_matrix:       Standalone vector N×N confusion matrix with perceptual ramp, WCAG auto-ink & F1 strip.
- ablation_bars:          Ablation study bar chart with baseline rule, ±std error whiskers & signed delta badges.

Strict editorial & SVG contract:
- 4px grid constants, zero drop shadows, zero diagonal <line> elements, WCAG >=4.5:1 contrast.
- Accessible <svg role="img" aria-labelledby="..."> with first-child <title>, <desc>, data-diagram-type.
- Full CJK & Latin width budgeting (>=12px Han floor, >=8px Latin floor).
"""

from __future__ import annotations

from typing import Any

from agent_sci_media.diagram.engineering_templates import (
    _check_focal_budget,
    _format_num,
    _render_footnote,
    _render_header,
    _render_wrapped_legend,
)
from agent_sci_media.diagram.svg_primitives import (
    Rect,
    build_accessible_svg,
    fan_positions,
    render_arrow_label,
    render_connector,
    render_node_box,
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
    snap4,
)

RESEARCH_TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "hardware_block_diagram": {
        "name": "hardware_block_diagram",
        "title": "SoC / Board Hardware Block Diagram",
        "description": "Central MCU/FPGA/SoC core surrounded by top/left/right/bottom peripheral & power subsystem banks with labeled orthogonal bus interfaces and voltage domain badges.",
        "required_keys": ["title", "core"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "top_blocks",
            "left_blocks",
            "right_blocks",
            "bottom_blocks",
            "legend",
            "footnote",
        ],
    },
    "protocol_sequence": {
        "name": "protocol_sequence",
        "title": "Protocol / Interaction Sequence Diagram",
        "description": "UML/RFC/embedded bus sequence diagram with participant headers, dashed lifelines, activation bars, numbered sync/async/response/self arrows, phase bands, and latency notes.",
        "required_keys": ["title", "participants", "messages"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "phases",
            "show_numbers",
            "legend",
            "footnote",
        ],
    },
    "confusion_matrix": {
        "name": "confusion_matrix",
        "title": "Classification Confusion Matrix (Vector)",
        "description": "Publication-grade N×N confusion matrix with perceptual colorblind-safe ramp, WCAG auto-contrast cell annotations, optional row normalization, per-class Precision/Recall/F1 strip, and colorbar.",
        "required_keys": ["title", "labels", "matrix"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "normalize",
            "show_metrics",
            "x_label",
            "y_label",
            "colormap",
            "footnote",
        ],
    },
    "ablation_bars": {
        "name": "ablation_bars",
        "title": "Ablation Study Bar Chart (With Delta Badges)",
        "description": "Publication ablation study bar chart (horizontal or vertical) featuring a dashed baseline reference rule, ±std error whiskers, direct numeric readouts, signed delta badges, and focal proposed highlight.",
        "required_keys": ["title", "variants"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "orientation",
            "metric_label",
            "unit",
            "baseline_value",
            "higher_is_better",
            "axis_min",
            "axis_max",
            "precision",
            "legend",
            "footnote",
        ],
    },
}


# ---------------------------------------------------------------------------
# Color ramp helpers for Confusion Matrix (colorblind-safe + WCAG ink)
# ---------------------------------------------------------------------------

_RAMPS: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    "teal": ((240, 249, 247), (14, 107, 71)),
    "blue": ((239, 246, 255), (29, 78, 216)),
    "slate": ((244, 245, 247), (30, 41, 59)),
}


def _lerp_hex(c0: tuple[int, int, int], c1: tuple[int, int, int], t: float) -> str:
    tc = max(0.0, min(1.0, t))
    r = int(round(c0[0] + (c1[0] - c0[0]) * tc))
    g = int(round(c0[1] + (c1[1] - c0[1]) * tc))
    b = int(round(c0[2] + (c1[2] - c0[2]) * tc))
    return f"#{r:02X}{g:02X}{b:02X}"


def _best_ink_for_bg(bg_hex: str, light_ink: str = "#FFFFFF", dark_ink: str = "#111827") -> str:
    return light_ink if contrast_ratio(light_ink, bg_hex) >= contrast_ratio(dark_ink, bg_hex) else dark_ink


# ---------------------------------------------------------------------------
# Template 11: hardware_block_diagram
# ---------------------------------------------------------------------------


def _render_hardware_block_diagram(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Hardware block diagram for {title}.")
    footnote = str(spec.get("footnote") or "")

    core = dict(spec.get("core") or {})
    if not core:
        raise ValueError("hardware_block_diagram requires a 'core' object.")
    top_blocks: list[dict[str, Any]] = list(spec.get("top_blocks") or [])
    left_blocks: list[dict[str, Any]] = list(spec.get("left_blocks") or [])
    right_blocks: list[dict[str, Any]] = list(spec.get("right_blocks") or [])
    bottom_blocks: list[dict[str, Any]] = list(spec.get("bottom_blocks") or [])

    focal_cnt = (
        (1 if core.get("focal", True) else 0)
        + sum(1 for b in top_blocks + left_blocks + right_blocks + bottom_blocks if b.get("focal"))
    )
    _check_focal_budget(focal_cnt, warnings)

    margin_x = 36
    side_w = 188
    side_gap = 16
    corridor_x = 96
    corridor_y = 68
    block_h = 68
    horiz_gap = 16

    has_left = len(left_blocks) > 0
    has_right = len(right_blocks) > 0
    max_side_n = max(len(left_blocks), len(right_blocks), 1)
    core_min_h = max(168, max_side_n * block_h + (max_side_n - 1) * side_gap)
    core_w = 276

    # Ensure top/bottom rows fit cleanly inside total canvas width
    center_span = (
        (side_w + corridor_x if has_left else 0)
        + core_w
        + (side_w + corridor_x if has_right else 0)
    )
    top_req = len(top_blocks) * 168 + max(0, len(top_blocks) - 1) * horiz_gap
    bot_req = len(bottom_blocks) * 168 + max(0, len(bottom_blocks) - 1) * horiz_gap
    usable_w = max(840, center_span, top_req, bot_req)
    view_w = snap4(usable_w + margin_x * 2)

    hdr_y = 88 if subtitle else 68
    y = hdr_y

    # Top row rects
    top_rects: list[tuple[Rect, dict[str, Any]]] = []
    if top_blocks:
        n_t = len(top_blocks)
        tw = min(228, snap4((usable_w - (n_t - 1) * horiz_gap) / n_t, mode="floor"))
        row_total = n_t * tw + (n_t - 1) * horiz_gap
        start_x = margin_x + (usable_w - row_total) / 2.0
        for i, blk in enumerate(top_blocks):
            top_rects.append((Rect(start_x + i * (tw + horiz_gap), y, tw, block_h, str(blk.get("name", ""))), blk))
        y += block_h + corridor_y

    # Middle band: left bank + central core + right bank
    mid_y = y
    core_x = margin_x + (usable_w - core_w) / 2.0
    core_rect = Rect(core_x, mid_y, core_w, core_min_h, str(core.get("name") or "Core MCU"))

    left_rects: list[tuple[Rect, dict[str, Any]]] = []
    if has_left:
        lx = max(float(margin_x), core_rect.x - corridor_x - side_w)
        total_lh = len(left_blocks) * block_h + (len(left_blocks) - 1) * side_gap
        ly0 = mid_y + (core_min_h - total_lh) / 2.0
        for i, blk in enumerate(left_blocks):
            left_rects.append((Rect(lx, ly0 + i * (block_h + side_gap), side_w, block_h, str(blk.get("name", ""))), blk))

    right_rects: list[tuple[Rect, dict[str, Any]]] = []
    if has_right:
        rx = min(float(view_w - margin_x - side_w), core_rect.right + corridor_x)
        total_rh = len(right_blocks) * block_h + (len(right_blocks) - 1) * side_gap
        ry0 = mid_y + (core_min_h - total_rh) / 2.0
        for i, blk in enumerate(right_blocks):
            right_rects.append((Rect(rx, ry0 + i * (block_h + side_gap), side_w, block_h, str(blk.get("name", ""))), blk))

    y = core_rect.bottom

    # Bottom row rects
    bot_rects: list[tuple[Rect, dict[str, Any]]] = []
    if bottom_blocks:
        y += corridor_y
        n_b = len(bottom_blocks)
        bw = min(228, snap4((usable_w - (n_b - 1) * horiz_gap) / n_b, mode="floor"))
        row_total = n_b * bw + (n_b - 1) * horiz_gap
        start_x = margin_x + (usable_w - row_total) / 2.0
        for i, blk in enumerate(bottom_blocks):
            bot_rects.append((Rect(start_x + i * (bw + horiz_gap), y, bw, block_h, str(blk.get("name", ""))), blk))
        y += block_h

    legend_items = list(spec.get("legend") or [
        ("focal", skin.accent, "Core SoC / MCU"),
        ("box", skin.ink, "Subsystem Block"),
        ("accent-line", skin.accent, "Power Rail"),
        ("link-line", skin.link, "High-Speed / External Bus"),
        ("line", skin.muted, "Control / Peripheral Bus"),
    ])
    legend_y = y + 24
    legend_xml, legend_h = _render_wrapped_legend(view_w, legend_y, legend_items, skin)
    foot_xml, foot_h = _render_footnote(view_w, legend_y + legend_h + 12, footnote, skin) if footnote else ("", 0.0)
    view_h = snap4(legend_y + legend_h + (foot_h + 24 if footnote else 24))

    body_parts = [_render_header(view_w, title, subtitle, skin, eyebrow="HARDWARE BLOCK DIAGRAM")]

    # Connectors first (strictly orthogonal, z-ordered behind node boxes)
    if top_rects:
        attach_xs = fan_positions(core_rect.x + 16, core_rect.w - 32, len(top_rects))
        for (r, blk), cx_core in zip(top_rects, attach_xs, strict=True):
            mid_cy = (r.bottom + core_rect.y) / 2.0
            pts = [(r.cx, r.bottom), (r.cx, mid_cy), (cx_core, mid_cy), (cx_core, core_rect.y)]
            role = str(blk.get("role") or ("accent" if blk.get("kind") == "power" else "default"))
            body_parts.append(
                render_connector(
                    pts,
                    slug,
                    skin,
                    role=role,
                    bidirectional=bool(blk.get("bidirectional", blk.get("kind") != "power")),
                    label=str(blk.get("bus") or ""),
                    label_pos=((r.cx + cx_core) / 2.0, mid_cy),
                    label_orientation="above",
                )
            )

    if bot_rects:
        attach_xs = fan_positions(core_rect.x + 16, core_rect.w - 32, len(bot_rects))
        for (r, blk), cx_core in zip(bot_rects, attach_xs, strict=True):
            mid_cy = (core_rect.bottom + r.y) / 2.0
            pts = [(cx_core, core_rect.bottom), (cx_core, mid_cy), (r.cx, mid_cy), (r.cx, r.y)]
            role = str(blk.get("role") or "link")
            body_parts.append(
                render_connector(
                    pts,
                    slug,
                    skin,
                    role=role,
                    bidirectional=bool(blk.get("bidirectional", True)),
                    label=str(blk.get("bus") or ""),
                    label_pos=((r.cx + cx_core) / 2.0, mid_cy),
                    label_orientation="below",
                )
            )

    for r, blk in left_rects:
        role = str(blk.get("role") or ("accent" if blk.get("kind") == "power" else "default"))
        pts = [(r.right, r.cy), (core_rect.x, r.cy)]
        body_parts.append(
            render_connector(
                pts,
                slug,
                skin,
                role=role,
                bidirectional=bool(blk.get("bidirectional", blk.get("kind") != "power")),
                label=str(blk.get("bus") or ""),
                label_pos=((r.right + core_rect.x) / 2.0, r.cy),
                label_orientation="above",
            )
        )

    for r, blk in right_rects:
        role = str(blk.get("role") or "link")
        pts = [(core_rect.right, r.cy), (r.x, r.cy)]
        body_parts.append(
            render_connector(
                pts,
                slug,
                skin,
                role=role,
                bidirectional=bool(blk.get("bidirectional", True)),
                label=str(blk.get("bus") or ""),
                label_pos=((core_rect.right + r.x) / 2.0, r.cy),
                label_orientation="above",
            )
        )

    # Central Core Block with inner specs
    core_sub_parts: list[str] = []
    if core.get("subtitle"):
        core_sub_parts.append(str(core["subtitle"]))
    for feat in list(core.get("features") or [])[:3]:
        core_sub_parts.append(str(feat))
    body_parts.append(
        render_node_box(
            core_rect,
            str(core.get("name") or "Core MCU"),
            skin,
            subtitle=" · ".join(core_sub_parts),
            tag=str(core.get("tag") or core.get("voltage") or "CORE"),
            treatment="focal" if core.get("focal", True) else "backend",
            radius=10,
        )
    )

    for r, blk in top_rects + left_rects + right_rects + bot_rects:
        treat = "focal" if blk.get("focal") else (
            "store" if blk.get("kind") == "memory" else (
                "external" if blk.get("kind") == "interface" else "backend"
            )
        )
        body_parts.append(
            render_node_box(
                r,
                str(blk.get("name") or ""),
                skin,
                subtitle=str(blk.get("subtitle") or ""),
                tag=str(blk.get("voltage") or blk.get("tag") or ""),
                treatment=treat,
            )
        )

    body_parts.append(legend_xml)
    if foot_xml:
        body_parts.append(foot_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        diagram_type="hardware_block_diagram",
    )
    return svg, warnings


# ---------------------------------------------------------------------------
# Template 12: protocol_sequence
# ---------------------------------------------------------------------------


def _render_protocol_sequence(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Protocol sequence diagram for {title}.")
    footnote = str(spec.get("footnote") or "")
    show_numbers = bool(spec.get("show_numbers", True))

    participants: list[dict[str, Any]] = list(spec.get("participants") or [])
    messages: list[dict[str, Any]] = list(spec.get("messages") or [])
    phases: list[dict[str, Any]] = list(spec.get("phases") or [])
    if len(participants) < 2:
        raise ValueError("protocol_sequence requires at least 2 participants.")
    if not messages:
        raise ValueError("protocol_sequence requires a non-empty 'messages' list.")

    focal_cnt = sum(1 for p in participants if p.get("focal"))
    _check_focal_budget(focal_cnt, warnings)

    margin_x = 40
    actor_w = 152
    actor_h = 56
    has_latency = any(m.get("latency") or m.get("note") for m in messages)
    right_gutter = 148 if has_latency else 24

    # Dynamic lane spacing from longest message label
    max_lbl_px = 0.0
    for i, m in enumerate(messages, start=1):
        txt = f"{i}. {m.get('label', '')}" if show_numbers else str(m.get("label", ""))
        fs = 12.0 if contains_cjk(txt) else 10.0
        max_lbl_px = max(max_lbl_px, estimate_text_width(txt, fs, is_mono=not contains_cjk(txt)))
    lane_gap = max(196, min(280, snap4(max_lbl_px * 0.72 + 56)))

    n_p = len(participants)
    lanes_w = actor_w + (n_p - 1) * lane_gap
    view_w = snap4(max(820, margin_x * 2 + lanes_w + right_gutter))
    start_cx = margin_x + actor_w / 2.0

    p_idx: dict[str, int] = {}
    p_cx: dict[str, float] = {}
    top_y = 88 if subtitle else 68
    for idx, p in enumerate(participants):
        pid = str(p["id"])
        p_idx[pid] = idx
        p_cx[pid] = start_cx + idx * lane_gap

    row_h = 54
    msg_start_y = top_y + actor_h + 36
    msg_ys = [msg_start_y + i * row_h for i in range(len(messages))]
    lifeline_bottom = msg_ys[-1] + 44
    bot_actor_y = lifeline_bottom
    legend_y = bot_actor_y + actor_h + 24

    legend_items = list(spec.get("legend") or [
        ("focal", skin.accent, "Focal Actor"),
        ("line", skin.muted, "Request / Command"),
        ("dashed", skin.link, "Response / ACK"),
        ("accent-line", skin.accent, "Critical / Fault Event"),
    ])
    legend_xml, legend_h = _render_wrapped_legend(view_w, legend_y, legend_items, skin)
    foot_xml, foot_h = _render_footnote(view_w, legend_y + legend_h + 12, footnote, skin) if footnote else ("", 0.0)
    view_h = snap4(legend_y + legend_h + (foot_h + 24 if footnote else 24))

    body_parts = [_render_header(view_w, title, subtitle, skin, eyebrow="PROTOCOL SEQUENCE")]

    # Optional phase / fragment background bands
    for ph in phases:
        f_idx = max(0, min(len(messages) - 1, int(ph.get("from_step", 1)) - 1))
        t_idx = max(f_idx, min(len(messages) - 1, int(ph.get("to_step", len(messages))) - 1))
        band_y = msg_ys[f_idx] - 26
        band_h = (msg_ys[t_idx] - msg_ys[f_idx]) + 46
        band_x = margin_x - 8
        band_w = lanes_w + 16
        kind_tag = str(ph.get("kind") or "PHASE").upper()
        ph_lbl = str(ph.get("label") or "")
        body_parts.append(
            f'<rect x="{band_x:.1f}" y="{band_y:.1f}" width="{band_w:.1f}" height="{band_h:.1f}" '
            f'rx="6" fill="{skin.paper_2}" stroke="{skin.rule_solid}" stroke-width="1" stroke-dasharray="4,3"/>'
        )
        tag_txt = f"{kind_tag}: {ph_lbl}" if ph_lbl else kind_tag
        tcjk = contains_cjk(tag_txt)
        tfs = 12.0 if tcjk else 9.5
        tw = snap4(estimate_text_width(tag_txt, tfs, is_mono=not tcjk) + 18)
        body_parts.append(
            f'<rect x="{band_x:.1f}" y="{band_y:.1f}" width="{tw}" height="20" rx="4" '
            f'fill="{skin.surface}" stroke="{skin.rule_solid}" stroke-width="0.9"/>'
            f'<text x="{band_x + 9:.1f}" y="{band_y + 14:.1f}" fill="{skin.muted}" font-size="{tfs:.1f}" '
            f'font-weight="600" font-family="{xml_esc(FONT_SANS if tcjk else FONT_MONO)}">{xml_esc(tag_txt)}</text>'
        )

    # Vertical dashed lifelines
    for p in participants:
        cx = p_cx[str(p["id"])]
        body_parts.append(
            f'<line x1="{cx:.1f}" y1="{top_y + actor_h:.1f}" x2="{cx:.1f}" y2="{bot_actor_y:.1f}" '
            f'stroke="{skin.rule_solid}" stroke-width="1.2" stroke-dasharray="5,4"/>'
        )

    # Subtle activation bars on message targets
    for i, m in enumerate(messages):
        dst = str(m.get("to") or "")
        if dst in p_cx and bool(m.get("activate", True)):
            cx = p_cx[dst]
            ay = msg_ys[i] - 6
            body_parts.append(
                f'<rect x="{cx - 4:.1f}" y="{ay:.1f}" width="8" height="24" rx="2" '
                f'fill="{skin.surface}" stroke="{skin.muted}" stroke-width="1.0"/>'
            )

    # Message arrows
    for i, m in enumerate(messages):
        src = str(m.get("from") or "")
        dst = str(m.get("to") or "")
        if src not in p_cx or dst not in p_cx:
            continue
        my = msg_ys[i]
        x0 = p_cx[src]
        x1 = p_cx[dst]
        kind = str(m.get("kind") or "sync").lower()
        dashed = bool(m.get("dashed") or kind in ("response", "return", "ack"))
        role = str(m.get("role") or ("link" if dashed else "default"))
        raw_lbl = str(m.get("label") or "")
        lbl = f"{i + 1}. {raw_lbl}" if show_numbers else raw_lbl

        if src == dst:
            # Orthogonal self-call loop on right side of lifeline
            loop_w = 46.0
            pts = [(x0 + 4, my - 6), (x0 + loop_w, my - 6), (x0 + loop_w, my + 12), (x0 + 4, my + 12)]
            body_parts.append(render_connector(pts, slug, skin, role=role, dashed=dashed))
            body_parts.append(render_arrow_label(x0 + loop_w + 2, my + 3, lbl, skin, orientation="right", gap=6.0))
        else:
            offset_x = 5.0 if x1 > x0 else -5.0
            pts = [(x0 + offset_x, my), (x1 - offset_x, my)]
            body_parts.append(
                render_connector(
                    pts,
                    slug,
                    skin,
                    role=role,
                    dashed=dashed,
                    label=lbl,
                    label_pos=((x0 + x1) / 2.0, my),
                    label_orientation="above",
                )
            )

        lat = str(m.get("latency") or m.get("note") or "").strip()
        if lat:
            lx = margin_x + lanes_w + 18
            lcjk = contains_cjk(lat)
            body_parts.append(
                f'<text x="{lx:.1f}" y="{my + 4:.1f}" fill="{skin.soft}" '
                f'font-size="{12.0 if lcjk else 10.0}" font-family="{xml_esc(FONT_SANS if lcjk else FONT_MONO)}">'
                f"{xml_esc(lat)}</text>"
            )

    # Top and bottom participant boxes (rendered on top of lifelines)
    for p in participants:
        pid = str(p["id"])
        cx = p_cx[pid]
        name = str(p.get("name") or pid)
        psub = str(p.get("subtitle") or "")
        treat = "focal" if p.get("focal") else "backend"
        body_parts.append(render_node_box(Rect(cx - actor_w / 2.0, top_y, actor_w, actor_h, name), name, skin, subtitle=psub, treatment=treat))
        body_parts.append(render_node_box(Rect(cx - actor_w / 2.0, bot_actor_y, actor_w, actor_h, f"{name}-end"), name, skin, subtitle=psub, treatment=treat))

    body_parts.append(legend_xml)
    if foot_xml:
        body_parts.append(foot_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        diagram_type="protocol_sequence",
    )
    return svg, warnings


# ---------------------------------------------------------------------------
# Template 13: confusion_matrix
# ---------------------------------------------------------------------------


def _render_confusion_matrix(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Confusion matrix for {title}.")
    footnote = str(spec.get("footnote") or "")
    normalize = bool(spec.get("normalize", True))
    show_metrics = bool(spec.get("show_metrics", True))
    x_label = str(spec.get("x_label") or "Predicted Class")
    y_label = str(spec.get("y_label") or "True Class")
    cmap_name = str(spec.get("colormap") or "teal").lower()
    if skin.name == "mono-print":
        cmap_name = "slate"
    c0, c1 = _RAMPS.get(cmap_name, _RAMPS["teal"])
    if skin.polarity == "dark":
        c0 = (26, 34, 44)
        c1 = (56, 178, 172) if cmap_name == "teal" else ((78, 148, 245) if cmap_name == "blue" else (148, 163, 184))

    labels = [str(x) for x in (spec.get("labels") or [])]
    matrix_raw = list(spec.get("matrix") or [])
    n = len(labels)
    if n < 2 or len(matrix_raw) != n or any(len(row) != n for row in matrix_raw):
        raise ValueError("confusion_matrix requires matching N×N 'labels' (N>=2) and 'matrix'.")
    matrix = [[float(v) for v in row] for row in matrix_raw]

    row_sums = [sum(row) for row in matrix]
    col_sums = [sum(matrix[r][c] for r in range(n)) for c in range(n)]
    total = sum(row_sums)
    correct = sum(matrix[i][i] for i in range(n))
    accuracy = (correct / total * 100.0) if total > 0 else 0.0

    per_class_f1: list[float] = []
    per_class_rec: list[float] = []
    per_class_prec: list[float] = []
    for i in range(n):
        tp = matrix[i][i]
        rec = (tp / row_sums[i]) if row_sums[i] > 0 else 0.0
        prec = (tp / col_sums[i]) if col_sums[i] > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        per_class_rec.append(rec * 100.0)
        per_class_prec.append(prec * 100.0)
        per_class_f1.append(f1 * 100.0)
    macro_f1 = sum(per_class_f1) / n

    # Values used for cell shading
    shade_vals = [
        [(matrix[r][c] / row_sums[r]) if (normalize and row_sums[r] > 0) else matrix[r][c] for c in range(n)]
        for r in range(n)
    ]
    vmax = max(1e-9, max(v for row in shade_vals for v in row))

    margin_x = 36
    max_lbl_w = max(estimate_text_width(lb, 12.5 if contains_cjk(lb) else 11.5) for lb in labels)
    row_lbl_w = max(108, min(188, snap4(max_lbl_w + 24)))
    cell_size = max(72, min(104, snap4(max_lbl_w + 28)))
    grid_w = n * cell_size
    grid_h = n * cell_size
    metrics_w = 148 if show_metrics else 0
    cbar_w = 64

    view_w = snap4(max(720, margin_x * 2 + 28 + row_lbl_w + grid_w + 24 + cbar_w + (metrics_w + 20 if show_metrics else 0)))
    hdr_y = 92 if subtitle else 72
    kpi_y = hdr_y + 8
    grid_x = margin_x + 28 + row_lbl_w
    grid_y = kpi_y + 56
    bottom_y = grid_y + grid_h + 44

    foot_xml, foot_h = _render_footnote(view_w, bottom_y + 12, footnote, skin) if footnote else ("", 0.0)
    view_h = snap4(bottom_y + (foot_h + 24 if footnote else 24))

    body_parts = [_render_header(view_w, title, subtitle, skin, eyebrow="CONFUSION MATRIX")]

    # Header KPI strip (Overall Accuracy + Macro-F1 + N samples)
    kpi_txt = f"Accuracy: {accuracy:.1f}%   |   Macro-F1: {macro_f1:.1f}%   |   N = {int(round(total))}"
    body_parts.append(
        f'<rect x="{grid_x:.1f}" y="{kpi_y - 16:.1f}" width="{grid_w + (metrics_w + 20 if show_metrics else 0):.1f}" '
        f'height="28" rx="4" fill="{skin.paper_2}" stroke="{skin.rule}" stroke-width="1"/>'
        f'<text x="{grid_x + 12:.1f}" y="{kpi_y + 2:.1f}" fill="{skin.ink}" font-size="11.5" font-weight="600" '
        f'font-family="{xml_esc(FONT_MONO)}">{xml_esc(kpi_txt)}</text>'
    )

    # Column headers (Predicted)
    xl_cjk = contains_cjk(x_label)
    body_parts.append(
        f'<text x="{grid_x + grid_w / 2:.1f}" y="{grid_y - 26:.1f}" fill="{skin.muted}" '
        f'font-size="{12.0 if xl_cjk else 10.5}" font-weight="600" text-anchor="middle" '
        f'font-family="{xml_esc(FONT_SANS if xl_cjk else FONT_MONO)}">{xml_esc(x_label)}</text>'
    )
    for c, lb in enumerate(labels):
        cx = grid_x + c * cell_size + cell_size / 2.0
        lcjk = contains_cjk(lb)
        body_parts.append(
            f'<text x="{cx:.1f}" y="{grid_y - 8:.1f}" fill="{skin.ink}" '
            f'font-size="{12.0 if lcjk else 11.0}" font-weight="600" text-anchor="middle" '
            f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(lb)}</text>'
        )

    # Rotated Y axis label
    yl_cjk = contains_cjk(y_label)
    y_ax_x = margin_x + 12
    y_ax_y = grid_y + grid_h / 2.0
    body_parts.append(
        f'<text x="{y_ax_x:.1f}" y="{y_ax_y:.1f}" fill="{skin.muted}" '
        f'font-size="{12.0 if yl_cjk else 10.5}" font-weight="600" text-anchor="middle" '
        f'transform="rotate(-90 {y_ax_x:.1f} {y_ax_y:.1f})" '
        f'font-family="{xml_esc(FONT_SANS if yl_cjk else FONT_MONO)}">{xml_esc(y_label)}</text>'
    )

    # Matrix cells & row labels
    for r, r_lb in enumerate(labels):
        ry = grid_y + r * cell_size
        rcy = ry + cell_size / 2.0
        rcjk = contains_cjk(r_lb)
        body_parts.append(
            f'<text x="{grid_x - 10:.1f}" y="{rcy + 4:.1f}" fill="{skin.ink}" '
            f'font-size="{12.0 if rcjk else 11.0}" font-weight="600" text-anchor="end" '
            f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(r_lb)}</text>'
        )
        for c in range(n):
            cx = grid_x + c * cell_size
            norm_v = shade_vals[r][c] / vmax
            bg_hex = _lerp_hex(c0, c1, norm_v)
            fg_hex = _best_ink_for_bg(bg_hex)
            stroke = skin.accent if r == c else skin.rule
            sw = "1.8" if r == c else "0.9"
            body_parts.append(
                f'<rect x="{cx:.1f}" y="{ry:.1f}" width="{cell_size}" height="{cell_size}" '
                f'fill="{bg_hex}" stroke="{stroke}" stroke-width="{sw}"/>'
            )
            raw_v = matrix[r][c]
            pct_v = (raw_v / row_sums[r] * 100.0) if row_sums[r] > 0 else 0.0
            if normalize:
                main_txt = f"{pct_v:.1f}%"
                sub_txt = f"n={_format_num(raw_v)}"
                body_parts.append(
                    f'<text x="{cx + cell_size / 2:.1f}" y="{rcy - 2:.1f}" fill="{fg_hex}" '
                    f'font-size="13.0" font-weight="700" text-anchor="middle" font-family="{xml_esc(FONT_MONO)}">{main_txt}</text>'
                    f'<text x="{cx + cell_size / 2:.1f}" y="{rcy + 15:.1f}" fill="{fg_hex}" '
                    f'font-size="9.5" opacity="0.88" text-anchor="middle" font-family="{xml_esc(FONT_MONO)}">{sub_txt}</text>'
                )
            else:
                body_parts.append(
                    f'<text x="{cx + cell_size / 2:.1f}" y="{rcy + 5:.1f}" fill="{fg_hex}" '
                    f'font-size="14.0" font-weight="700" text-anchor="middle" font-family="{xml_esc(FONT_MONO)}">{_format_num(raw_v)}</text>'
                )

    # Optional per-class Recall / F1 right summary strip
    cur_x = grid_x + grid_w + 18
    if show_metrics:
        body_parts.append(
            f'<text x="{cur_x + metrics_w / 2:.1f}" y="{grid_y - 8:.1f}" fill="{skin.muted}" '
            f'font-size="10.0" font-weight="600" text-anchor="middle" font-family="{xml_esc(FONT_MONO)}">RECALL / F1</text>'
        )
        for r in range(n):
            ry = grid_y + r * cell_size
            rcy = ry + cell_size / 2.0
            body_parts.append(
                f'<rect x="{cur_x:.1f}" y="{ry + 6:.1f}" width="{metrics_w}" height="{cell_size - 12}" rx="4" '
                f'fill="{skin.paper_2}" stroke="{skin.rule}" stroke-width="0.9"/>'
                f'<text x="{cur_x + metrics_w / 2:.1f}" y="{rcy - 2:.1f}" fill="{skin.ink}" '
                f'font-size="11.5" font-weight="600" text-anchor="middle" font-family="{xml_esc(FONT_MONO)}">'
                f"R {per_class_rec[r]:.1f}% · P {per_class_prec[r]:.1f}%</text>"
                f'<text x="{cur_x + metrics_w / 2:.1f}" y="{rcy + 15:.1f}" fill="{skin.accent}" '
                f'font-size="10.5" font-weight="600" text-anchor="middle" font-family="{xml_esc(FONT_MONO)}">'
                f"F1 = {per_class_f1[r]:.1f}%</text>"
            )
        cur_x += metrics_w + 20

    # Vertical perceptual colorbar (discrete stepped rects = zero gradient compatibility issues)
    cb_bar_w = 16
    steps = 16
    step_h = grid_h / steps
    for s_i in range(steps):
        frac = 1.0 - (s_i / (steps - 1))
        col = _lerp_hex(c0, c1, frac)
        body_parts.append(
            f'<rect x="{cur_x:.1f}" y="{grid_y + s_i * step_h:.1f}" width="{cb_bar_w}" '
            f'height="{step_h + 0.5:.1f}" fill="{col}"/>'
        )
    body_parts.append(
        f'<rect x="{cur_x:.1f}" y="{grid_y:.1f}" width="{cb_bar_w}" height="{grid_h}" '
        f'fill="none" stroke="{skin.rule_solid}" stroke-width="1"/>'
    )
    top_lbl = "100%" if normalize else _format_num(vmax)
    mid_lbl = "50%" if normalize else _format_num(vmax * 0.5)
    bot_lbl = "0%" if normalize else "0"
    for ly, ltxt in ((grid_y + 4, top_lbl), (grid_y + grid_h / 2 + 3, mid_lbl), (grid_y + grid_h, bot_lbl)):
        body_parts.append(
            f'<text x="{cur_x + cb_bar_w + 6:.1f}" y="{ly:.1f}" fill="{skin.muted}" '
            f'font-size="9.5" font-family="{xml_esc(FONT_MONO)}">{ltxt}</text>'
        )

    if foot_xml:
        body_parts.append(foot_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        diagram_type="confusion_matrix",
    )
    return svg, warnings


# ---------------------------------------------------------------------------
# Template 14: ablation_bars
# ---------------------------------------------------------------------------


def _render_ablation_bars(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Ablation bar chart for {title}.")
    footnote = str(spec.get("footnote") or "")
    metric_label = str(spec.get("metric_label") or "Score")
    unit = str(spec.get("unit") or "%")
    higher_is_better = bool(spec.get("higher_is_better", True))
    precision = int(spec.get("precision", 1))

    variants: list[dict[str, Any]] = list(spec.get("variants") or [])
    if not variants:
        raise ValueError("ablation_bars requires a non-empty 'variants' list.")

    focal_cnt = sum(1 for v in variants if v.get("focal"))
    _check_focal_budget(focal_cnt, warnings)

    vals = [float(v["value"]) for v in variants]
    errs = [float(v.get("err", 0.0) or 0.0) for v in variants]
    baseline_val = spec.get("baseline_value")
    if baseline_val is None:
        base_item = next((v for v in variants if v.get("baseline")), variants[0])
        baseline_val = float(base_item["value"])
    else:
        baseline_val = float(baseline_val)

    axis_min = float(spec.get("axis_min", 0.0))
    if axis_min != 0.0:
        warnings.append(
            f"Honest-data notice: ablation_bars axis_min={axis_min} does not start at 0; verify reader expectations."
        )
    max_data = max(v + e for v, e in zip(vals, errs, strict=True))
    axis_max = float(spec.get("axis_max") or max(axis_min + 1.0, max_data * 1.15))
    if axis_max <= axis_min:
        axis_max = axis_min + 1.0

    margin_x = 36
    max_name_px = max(
        estimate_text_width(str(v.get("name", "")), 12.5 if contains_cjk(str(v.get("name", ""))) else 12.0)
        for v in variants
    )
    label_w = max(168, min(280, snap4(max_name_px + 20)))
    plot_w = 480
    value_col_w = 152
    view_w = snap4(margin_x * 2 + label_w + plot_w + value_col_w)

    hdr_y = 92 if subtitle else 72
    plot_x = margin_x + label_w
    plot_y = hdr_y + 18
    row_h = 46
    bar_h = 24
    plot_h = len(variants) * row_h + 12

    legend_y = plot_y + plot_h + 44
    legend_items = list(spec.get("legend") or [
        ("focal", skin.accent, "Proposed / Full Model"),
        ("box", skin.ink, "Ablated Variant"),
        ("dashed", skin.link, f"Baseline ({baseline_val:.{precision}f}{unit})"),
    ])
    legend_xml, legend_h = _render_wrapped_legend(view_w, legend_y, legend_items, skin)
    foot_xml, foot_h = _render_footnote(view_w, legend_y + legend_h + 12, footnote, skin) if footnote else ("", 0.0)
    view_h = snap4(legend_y + legend_h + (foot_h + 24 if footnote else 24))

    def vx(val: float) -> float:
        frac = max(0.0, min(1.0, (val - axis_min) / (axis_max - axis_min)))
        return plot_x + frac * plot_w

    body_parts = [_render_header(view_w, title, subtitle, skin, eyebrow="ABLATION STUDY")]

    # Vertical gridlines & axis ticks
    n_ticks = 5
    for ti in range(n_ticks + 1):
        tv = axis_min + (axis_max - axis_min) * (ti / n_ticks)
        gx = vx(tv)
        body_parts.append(
            f'<line x1="{gx:.1f}" y1="{plot_y:.1f}" x2="{gx:.1f}" y2="{plot_y + plot_h:.1f}" '
            f'stroke="{skin.rule}" stroke-width="0.9"/>'
            f'<text x="{gx:.1f}" y="{plot_y + plot_h + 16:.1f}" fill="{skin.muted}" '
            f'font-size="10.0" text-anchor="middle" font-family="{xml_esc(FONT_MONO)}">{tv:.{precision}f}{xml_esc(unit)}</text>'
        )

    # Axis baseline & metric label
    body_parts.append(
        f'<line x1="{plot_x:.1f}" y1="{plot_y:.1f}" x2="{plot_x:.1f}" y2="{plot_y + plot_h:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.2"/>'
        f'<line x1="{plot_x:.1f}" y1="{plot_y + plot_h:.1f}" x2="{plot_x + plot_w:.1f}" y2="{plot_y + plot_h:.1f}" '
        f'stroke="{skin.ink}" stroke-width="1.2"/>'
    )
    ml_cjk = contains_cjk(metric_label)
    body_parts.append(
        f'<text x="{plot_x + plot_w / 2:.1f}" y="{plot_y + plot_h + 34:.1f}" fill="{skin.soft}" '
        f'font-size="{12.0 if ml_cjk else 10.5}" font-weight="600" text-anchor="middle" '
        f'font-family="{xml_esc(FONT_SANS if ml_cjk else FONT_MONO)}">{xml_esc(metric_label)}</text>'
    )

    # Dashed baseline reference line
    bx = vx(baseline_val)
    body_parts.append(
        f'<line x1="{bx:.1f}" y1="{plot_y - 6:.1f}" x2="{bx:.1f}" y2="{plot_y + plot_h:.1f}" '
        f'stroke="{skin.link}" stroke-width="1.3" stroke-dasharray="5,4"/>'
    )

    # Bars + error whiskers + direct readouts + signed delta badges
    for idx, var in enumerate(variants):
        ry = plot_y + 6 + idx * row_h
        cy = ry + row_h / 2.0
        name = str(var.get("name", f"Variant {idx + 1}"))
        val = float(var["value"])
        err = float(var.get("err", 0.0) or 0.0)
        is_focal = bool(var.get("focal"))
        is_base = bool(var.get("baseline"))

        ncjk = contains_cjk(name)
        body_parts.append(
            f'<text x="{plot_x - 12:.1f}" y="{cy + 4:.1f}" fill="{skin.accent if is_focal else skin.ink}" '
            f'font-size="{12.5 if ncjk else 12.0}" font-weight="{600 if is_focal else 500}" text-anchor="end" '
            f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(name)}</text>'
        )

        bar_x1 = vx(val)
        bw = max(2.0, bar_x1 - plot_x)
        fill = skin.accent if is_focal else (skin.muted if is_base else skin.link)
        fill_op = "0.92" if is_focal else ("0.55" if is_base else "0.75")
        body_parts.append(
            f'<rect x="{plot_x:.1f}" y="{cy - bar_h / 2:.1f}" width="{bw:.1f}" height="{bar_h}" rx="3" '
            f'fill="{fill}" fill-opacity="{fill_op}" stroke="{skin.ink if is_focal else fill}" stroke-width="{1.2 if is_focal else 0.8}"/>'
        )

        # Optional ±std whisker
        if err > 0:
            ex0 = vx(val - err)
            ex1 = vx(val + err)
            body_parts.append(
                f'<line x1="{ex0:.1f}" y1="{cy:.1f}" x2="{ex1:.1f}" y2="{cy:.1f}" stroke="{skin.ink}" stroke-width="1.3"/>'
                f'<line x1="{ex0:.1f}" y1="{cy - 5:.1f}" x2="{ex0:.1f}" y2="{cy + 5:.1f}" stroke="{skin.ink}" stroke-width="1.3"/>'
                f'<line x1="{ex1:.1f}" y1="{cy - 5:.1f}" x2="{ex1:.1f}" y2="{cy + 5:.1f}" stroke="{skin.ink}" stroke-width="1.3"/>'
            )

        # Direct numeric value + signed delta badge
        val_x = plot_x + plot_w + 14
        val_txt = f"{val:.{precision}f}{unit}" + (f" ±{err:.{precision}f}" if err > 0 else "")
        body_parts.append(
            f'<text x="{val_x:.1f}" y="{cy + 4:.1f}" fill="{skin.ink}" font-size="11.0" '
            f'font-weight="{700 if is_focal else 500}" font-family="{xml_esc(FONT_MONO)}">{xml_esc(val_txt)}</text>'
        )

        delta = val - baseline_val
        if not is_base and abs(delta) >= 10 ** (-precision - 1):
            improved = (delta > 0) if higher_is_better else (delta < 0)
            sign = "+" if delta > 0 else ""
            d_txt = f"{sign}{delta:.{precision}f}{unit}"
            dx = val_x + estimate_text_width(val_txt, 11.0, is_mono=True) + 10
            dw = snap4(estimate_text_width(d_txt, 9.5, is_mono=True) + 12)
            if dx + dw <= view_w - 12:
                d_fg = skin.accent if improved else skin.muted
                d_bg = skin.accent_tint if improved else skin.paper_2
                body_parts.append(
                    f'<rect x="{dx:.1f}" y="{cy - 9:.1f}" width="{dw}" height="18" rx="3" '
                    f'fill="{d_bg}" stroke="{d_fg}" stroke-width="0.8"/>'
                    f'<text x="{dx + dw / 2:.1f}" y="{cy + 3.2:.1f}" fill="{d_fg}" font-size="9.5" '
                    f'font-weight="600" text-anchor="middle" font-family="{xml_esc(FONT_MONO)}">{xml_esc(d_txt)}</text>'
                )

    body_parts.append(legend_xml)
    if foot_xml:
        body_parts.append(foot_xml)

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
        diagram_type="ablation_bars",
    )
    return svg, warnings


def render_research_template(template_name: str, spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    t = template_name.strip().lower()
    if t == "hardware_block_diagram":
        return _render_hardware_block_diagram(spec, skin)
    if t == "protocol_sequence":
        return _render_protocol_sequence(spec, skin)
    if t == "confusion_matrix":
        return _render_confusion_matrix(spec, skin)
    if t == "ablation_bars":
        return _render_ablation_bars(spec, skin)
    raise ValueError(f"Unknown research template: {template_name}")
