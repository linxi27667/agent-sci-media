"""Four publication-grade HTML/SVG vector diagram templates.

Design grammar informed by diagram-design (MIT License, Cathryn Lavery):
- Editorial restraint (<=2 focal accent elements), 4px structural grid, zero drop shadows.
- Orthogonal rounded connectors (r=8), masked labels with >=6px stroke gap.
- Accessible SVG contract (role="img", aria-labelledby, first-child <title>/<desc>).
- Full Simplified Chinese & Latin width budgeting with >=12px CJK floor.
"""

from __future__ import annotations

from typing import Any

from agent_sci_media.diagram.academic_templates import (
    ACADEMIC_TEMPLATE_CATALOG,
    render_academic_template,
)
from agent_sci_media.diagram.engineering_templates import (
    ENGINEERING_TEMPLATE_CATALOG,
    render_engineering_template,
)
from agent_sci_media.diagram.research_templates import (
    RESEARCH_TEMPLATE_CATALOG,
    render_research_template,
)
from agent_sci_media.diagram.svg_primitives import (
    Rect,
    build_accessible_svg,
    fan_positions,
    render_connector,
    render_legend,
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
    snap4,
)

TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "architecture": {
        "name": "architecture",
        "title": "System Architecture Diagram",
        "description": "Multi-tier architecture with optional top external/cloud tier, central zoned hub with modules and optional bus bar, and bottom edge/execution tier.",
        "required_keys": ["title", "hub"],
        "optional_keys": ["slug", "subtitle", "desc", "top_tier", "bottom_tier", "bottom_bus_label", "legend"],
    },
    "flowchart": {
        "name": "flowchart",
        "title": "Experiment / Algorithm Flowchart",
        "description": "Top-to-bottom or left-to-right flowchart with terminal capsules, process steps, decision diamonds, and orthogonal skip/loop-back routing.",
        "required_keys": ["title", "nodes"],
        "optional_keys": ["slug", "subtitle", "desc", "direction", "edges", "legend"],
    },
    "layered_stack": {
        "name": "layered_stack",
        "title": "Hardware / Software Layered Block Diagram",
        "description": "Stacked horizontal architectural layers with inner modules, inter-layer vertical connectors, and optional vertical cross-cutting side rails.",
        "required_keys": ["title", "layers"],
        "optional_keys": ["slug", "subtitle", "desc", "side_rails", "inter_layer_labels", "legend"],
    },
    "comparison_matrix": {
        "name": "comparison_matrix",
        "title": "Method Comparison Matrix",
        "description": "Clean horizontal-rule publication matrix supporting text, numeric metrics, boolean check/dash, and Harvey-ball ratings (full/partial/none) with one focal column.",
        "required_keys": ["title", "columns", "rows"],
        "optional_keys": ["slug", "subtitle", "desc", "metric_header", "footnote"],
    },
    **ENGINEERING_TEMPLATE_CATALOG,
    **ACADEMIC_TEMPLATE_CATALOG,
    **RESEARCH_TEMPLATE_CATALOG,
}


def list_templates() -> list[dict[str, Any]]:
    return [dict(v) for v in TEMPLATE_CATALOG.values()]


def _safe_wrap_node_lines(text: str, max_px: float, fs: float, *, is_mono: bool = False) -> list[str]:
    return wrap_lines(text, max_px, fs, is_mono=is_mono)


def _header_height(title: str, subtitle: str) -> int:
    return 72 if subtitle else 48


def _render_svg_title_block(
    view_w: int,
    title: str,
    subtitle: str,
    skin: Skin,
    *,
    eyebrow: str = "",
) -> str:
    """Optional minimal internal header for standalone SVG/PNG readability."""
    parts: list[str] = []
    if eyebrow:
        ey_cjk = contains_cjk(eyebrow)
        fs = 12.0 if ey_cjk else 9.5
        ff = FONT_SANS if ey_cjk else FONT_MONO
        disp = eyebrow if ey_cjk else eyebrow.upper()
        ey_ls = "" if ey_cjk else 'letter-spacing="1.2"'
        parts.append(
            f'<text x="36" y="24" fill="{skin.muted}" font-size="{fs:.1f}" '
            f'font-family="{xml_esc(ff)}" font-weight="500" '
            f"{ey_ls}>{xml_esc(disp)}</text>"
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


def _check_focal_budget(count: int, warnings: list[str]) -> None:
    if count > 2:
        warnings.append(
            f"Design budget warning: {count} focal elements marked (recommended max is 2 for visual hierarchy)."
        )


def _render_architecture(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"System architecture diagram for {title}.")

    top_tier: list[dict[str, Any]] = list(spec.get("top_tier") or [])
    hub: dict[str, Any] = dict(spec.get("hub") or {})
    modules: list[dict[str, Any]] = list(hub.get("modules") or [])
    footer_bar: dict[str, Any] | None = hub.get("footer_bar")
    bottom_tier: list[dict[str, Any]] = list(spec.get("bottom_tier") or [])
    bottom_bus_label = str(spec.get("bottom_bus_label") or "")

    # Track focal count
    focal_count = (
        sum(1 for n in top_tier if n.get("focal"))
        + sum(1 for m in modules if m.get("focal"))
        + sum(1 for n in bottom_tier if n.get("focal"))
        + (1 if hub.get("focal") else 0)
    )
    _check_focal_budget(focal_count, warnings)

    margin_x = 36
    mod_gap = 16
    hub_pad_x = 20
    tier_gap = 24

    def _estimate_box_w(node: dict[str, Any], min_w: int = 160) -> int:
        lbl = str(node.get("name") or node.get("title") or "")
        sub = str(node.get("subtitle") or "")
        w1 = estimate_text_width(lbl, 13.0 if contains_cjk(lbl) else 12.5)
        w2 = estimate_text_width(sub, 12.0 if contains_cjk(sub) else 9.5, is_mono=not contains_cjk(sub))
        return max(min_w, min(320, snap4(max(w1, w2) + 32)))

    mod_req_w = sum(_estimate_box_w(m, 148) for m in modules) + max(0, len(modules) - 1) * mod_gap + hub_pad_x * 2
    top_req_w = sum(_estimate_box_w(n, 220) for n in top_tier) + max(0, len(top_tier) - 1) * tier_gap
    bot_req_w = sum(_estimate_box_w(n, 180) for n in bottom_tier) + max(0, len(bottom_tier) - 1) * tier_gap
    content_w = max(888, mod_req_w, top_req_w, bot_req_w)
    view_w = snap4(content_w + margin_x * 2)
    usable_w = view_w - margin_x * 2

    hdr_y = 88 if subtitle else 68
    y = hdr_y

    # Top tier boxes
    top_rects: list[tuple[Rect, dict[str, Any]]] = []
    if top_tier:
        top_h = 84
        n_top = len(top_tier)
        box_w = snap4((usable_w - (n_top - 1) * tier_gap) / n_top, mode="floor")
        for i, node in enumerate(top_tier):
            x = margin_x + i * (box_w + tier_gap)
            top_rects.append((Rect(x, y, box_w, top_h, str(node.get("name", ""))), node))
        y += top_h + 68  # generous corridor for connector + masked label

    # Central hub zone
    hub_y = y
    hub_title = str(hub.get("name") or hub.get("title") or "Core System Hub")
    hub_subtitle = str(hub.get("subtitle") or "")
    hub_hdr_h = 56 if hub_subtitle else 40
    mod_h = 88
    footer_h = 52 if footer_bar else 0
    hub_h = hub_hdr_h + (mod_h + 16 if modules else 0) + (footer_h + 12 if footer_bar else 0) + 16
    hub_rect = Rect(margin_x, hub_y, usable_w, hub_h, hub_title)

    mod_rects: list[tuple[Rect, dict[str, Any]]] = []
    if modules:
        n_mod = len(modules)
        inner_w = usable_w - hub_pad_x * 2
        mw = snap4((inner_w - (n_mod - 1) * mod_gap) / n_mod, mode="floor")
        my = hub_y + hub_hdr_h
        for i, m in enumerate(modules):
            mx = margin_x + hub_pad_x + i * (mw + mod_gap)
            mod_rects.append((Rect(mx, my, mw, mod_h, str(m.get("name", ""))), m))

    footer_rect: Rect | None = None
    if footer_bar:
        fy = hub_y + hub_hdr_h + (mod_h + 16 if modules else 0)
        footer_rect = Rect(margin_x + hub_pad_x, fy, usable_w - hub_pad_x * 2, footer_h, str(footer_bar.get("name", "")))

    y = hub_rect.bottom

    # Bottom tier boxes
    bot_rects: list[tuple[Rect, dict[str, Any]]] = []
    bot_corridor_mid_y = y + 36
    bus_y = y + 48
    if bottom_tier:
        y += 92 if bottom_bus_label else 60
        bot_corridor_mid_y = hub_rect.bottom + (y - hub_rect.bottom) / 2.0
        bus_y = y - 28
        bot_h = 104
        n_bot = len(bottom_tier)
        bw = snap4((usable_w - (n_bot - 1) * tier_gap) / n_bot, mode="floor")
        for i, node in enumerate(bottom_tier):
            bx = margin_x + i * (bw + tier_gap)
            bot_rects.append((Rect(bx, y, bw, bot_h, str(node.get("name", ""))), node))
        y += bot_h

    legend_items: list[tuple[str, str, str]] = list(spec.get("legend") or [])
    if not legend_items:
        legend_items = [
            ("box", skin.ink, "Core Module"),
            ("focal", skin.accent, "Focal Component"),
            ("link-line", skin.link, "External / Network"),
            ("line", skin.muted, "Internal Link"),
        ]

    legend_y = y + 28
    view_h = snap4(legend_y + 52)

    body_parts: list[str] = [
        _render_svg_title_block(view_w, title, subtitle, skin, eyebrow="ARCHITECTURE")
    ]

    # 1. Draw hub zone container first (background layer)
    hub_stroke = skin.accent if hub.get("focal") else skin.rule_solid
    hub_fill = skin.accent_tint if hub.get("focal") else skin.paper_2
    body_parts.append(
        f'<rect x="{hub_rect.x:.1f}" y="{hub_rect.y:.1f}" width="{hub_rect.w:.1f}" height="{hub_rect.h:.1f}" '
        f'rx="8" fill="{hub_fill}" stroke="{hub_stroke}" stroke-width="1.2"/>'
    )
    body_parts.append(
        f'<text x="{hub_rect.x + 20:.1f}" y="{hub_rect.y + 26:.1f}" fill="{skin.ink}" '
        f'font-size="14" font-weight="600" font-family="{xml_esc(FONT_SANS)}">{xml_esc(hub_title)}</text>'
    )
    if hub_subtitle:
        body_parts.append(
            f'<text x="{hub_rect.x + 20:.1f}" y="{hub_rect.y + 44:.1f}" fill="{skin.soft}" '
            f'font-size="12" font-family="{xml_esc(FONT_SANS)}">{xml_esc(hub_subtitle)}</text>'
        )

    # 2. Draw connectors BEFORE node boxes (z-order contract)
    if top_rects:
        for rect, node in top_rects:
            edge_role = str(node.get("edge_role") or "link")
            conn_label = str(node.get("edge_label") or "")
            bidir = bool(node.get("bidirectional", True))
            x_conn = rect.cx
            pts = [(x_conn, rect.bottom), (x_conn, hub_rect.y)]
            mid_y = (rect.bottom + hub_rect.y) / 2.0
            body_parts.append(
                render_connector(
                    pts,
                    slug,
                    skin,
                    role=edge_role,
                    bidirectional=bidir,
                    label=conn_label,
                    label_pos=(x_conn, mid_y),
                    label_orientation="right",
                )
            )

    if bot_rects:
        if bottom_bus_label and len(bot_rects) >= 2:
            # Structured bus topology: hub center trunk -> label capsule -> horizontal bus -> per-node drops
            trunk_x = hub_rect.cx
            first_cx = bot_rects[0][0].cx
            last_cx = bot_rects[-1][0].cx
            # Vertical trunk from hub bottom to horizontal bus (bidirectional)
            body_parts.append(
                f'<line x1="{trunk_x:.1f}" y1="{hub_rect.bottom:.1f}" x2="{trunk_x:.1f}" y2="{bus_y:.1f}" '
                f'stroke="{skin.muted}" stroke-width="1.35" '
                f'marker-start="url(#{slug}-arrow-start)"/>'
            )
            # Horizontal distribution bus bar
            body_parts.append(
                f'<line x1="{first_cx:.1f}" y1="{bus_y:.1f}" x2="{last_cx:.1f}" y2="{bus_y:.1f}" '
                f'stroke="{skin.muted}" stroke-width="1.5"/>'
            )
            # Per-node vertical drop connectors from bus bar down to each node
            for rect, node in bot_rects:
                edge_role = str(node.get("edge_role") or "default")
                pts = [(rect.cx, bus_y), (rect.cx, rect.y)]
                body_parts.append(
                    render_connector(
                        pts,
                        slug,
                        skin,
                        role=edge_role,
                        bidirectional=False,
                    )
                )
            # Centered protocol capsule positioned cleanly above the horizontal bus bar
            is_cjk = contains_cjk(bottom_bus_label)
            fs = 12.0 if is_cjk else 9.5
            ff = FONT_SANS if is_cjk else FONT_MONO
            lw = estimate_text_width(bottom_bus_label, fs, is_mono=not is_cjk)
            pw = min(usable_w - 16, snap4(lw + 28))
            ph = 24
            px = trunk_x - pw / 2.0
            py = (hub_rect.bottom + bus_y) / 2.0 - ph / 2.0 + 1.0
            body_parts.append(
                f'<rect x="{px:.1f}" y="{py:.1f}" width="{pw}" height="{ph}" rx="4" '
                f'fill="{skin.paper}" stroke="{skin.rule_solid}" stroke-width="1.0"/>'
            )
            body_parts.append(
                f'<text x="{trunk_x:.1f}" y="{py + ph * 0.70:.1f}" fill="{skin.soft}" '
                f'font-size="{fs:.1f}" font-weight="500" font-family="{xml_esc(ff)}" text-anchor="middle">'
                f"{xml_esc(bottom_bus_label)}</text>"
            )
        else:
            for rect, node in bot_rects:
                edge_role = str(node.get("edge_role") or "default")
                conn_label = str(node.get("edge_label") or "")
                bidir = bool(node.get("bidirectional", True))
                x_conn = rect.cx
                pts = [(x_conn, hub_rect.bottom), (x_conn, rect.y)]
                body_parts.append(
                    render_connector(
                        pts,
                        slug,
                        skin,
                        role=edge_role,
                        bidirectional=bidir,
                        label=conn_label,
                        label_pos=(x_conn, bot_corridor_mid_y),
                        label_orientation="right",
                    )
                )

    # 3. Draw node boxes on top of strokes
    for rect, node in top_rects:
        treat = "focal" if node.get("focal") else str(node.get("treatment") or "external")
        body_parts.append(
            render_node_box(
                rect,
                str(node.get("name", "")),
                skin,
                subtitle=str(node.get("subtitle", "")),
                tag=str(node.get("tag", "")),
                treatment=treat,
            )
        )

    for rect, m in mod_rects:
        treat = "focal" if m.get("focal") else str(m.get("treatment") or "backend")
        body_parts.append(
            render_node_box(
                rect,
                str(m.get("name", "")),
                skin,
                subtitle=str(m.get("subtitle", "")),
                tag=str(m.get("tag", "")),
                treatment=treat,
            )
        )

    if footer_rect and footer_bar:
        treat = "focal" if footer_bar.get("focal") else "store"
        body_parts.append(
            render_node_box(
                footer_rect,
                str(footer_bar.get("name", "")),
                skin,
                subtitle=str(footer_bar.get("subtitle", "")),
                tag=str(footer_bar.get("tag", "")),
                treatment=treat,
            )
        )

    for rect, node in bot_rects:
        treat = "focal" if node.get("focal") else str(node.get("treatment") or "backend")
        body_parts.append(
            render_node_box(
                rect,
                str(node.get("name", "")),
                skin,
                subtitle=str(node.get("subtitle", "")),
                tag=str(node.get("tag", "")),
                treatment=treat,
            )
        )

    # 4. Bottom legend bar
    body_parts.append(render_legend(view_w, legend_y, legend_items, skin))

    svg = build_accessible_svg(
        slug=slug,
        title=title,
        desc=desc,
        width=view_w,
        height=view_h,
        skin=skin,
        body_xml="\n".join(body_parts),
    )
    return svg, warnings


def _render_flowchart(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Flowchart illustrating {title}.")
    direction = str(spec.get("direction") or "lr").lower()
    if direction not in ("lr", "tb"):
        direction = "lr"

    nodes: list[dict[str, Any]] = list(spec.get("nodes") or [])
    if not nodes:
        raise ValueError("Flowchart spec requires a non-empty 'nodes' list.")

    # Default linear chain if edges omitted
    edges: list[dict[str, Any]] = list(spec.get("edges") or [])
    if not edges and len(nodes) > 1:
        for i in range(len(nodes) - 1):
            edges.append({"from": nodes[i]["id"], "to": nodes[i + 1]["id"]})

    focal_count = sum(1 for n in nodes if n.get("type") == "focal" or n.get("focal"))
    _check_focal_budget(focal_count, warnings)

    idx_map = {str(n["id"]): i for i, n in enumerate(nodes)}
    margin_x = 40
    gutter_extra = 84  # room for orthogonal loop-back / skip arcs

    def _node_size(node: dict[str, Any]) -> tuple[int, int]:
        lbl = str(node.get("label") or node.get("name") or node["id"])
        sub = str(node.get("subtitle") or "")
        lw = estimate_text_width(lbl, 13.0 if contains_cjk(lbl) else 12.5)
        sw = estimate_text_width(sub, 12.0 if contains_cjk(sub) else 9.5, is_mono=not contains_cjk(sub))
        w = max(136, min(220, snap4(max(lw, sw) + 32)))
        ntype = str(node.get("type") or "process")
        if ntype == "decision":
            return (max(148, w + 16), 88)
        if ntype == "terminal":
            return (max(124, w), 56)
        if ntype == "io":
            return (max(148, w), 88 if sub else 68)
        return (w, 76 if sub else 56)

    sizes = [_node_size(n) for n in nodes]
    inline_edge_labels = [
        str(e.get("label") or "")
        for e in edges
        if str(e.get("from")) in idx_map
        and str(e.get("to")) in idx_map
        and idx_map[str(e["to"])] == idx_map[str(e["from"])] + 1
        and str(e.get("label") or "").strip()
    ]
    if inline_edge_labels:
        max_lbl_px = max(
            estimate_text_width(lbl, 12.0 if contains_cjk(lbl) else 9.5, is_mono=not contains_cjk(lbl))
            for lbl in inline_edge_labels
        )
        step_gap = max(76, snap4(max_lbl_px + 36))
    else:
        step_gap = 52
    has_back_edge = any(idx_map.get(str(e["to"]), 0) < idx_map.get(str(e["from"]), 0) for e in edges if str(e["from"]) in idx_map and str(e["to"]) in idx_map)
    has_skip_edge = any(idx_map.get(str(e["to"]), 0) > idx_map.get(str(e["from"]), 0) + 1 for e in edges if str(e["from"]) in idx_map and str(e["to"]) in idx_map)

    rects: dict[str, Rect] = {}
    if direction == "lr":
        max_h = max(h for _, h in sizes)
        hdr_h = 88 if subtitle else 68
        center_y = hdr_h + (gutter_extra if has_skip_edge else 24) + max_h / 2.0
        x = margin_x
        for node, (nw, nh) in zip(nodes, sizes, strict=True):
            rects[str(node["id"])] = Rect(x, center_y - nh / 2.0, nw, nh, str(node.get("label") or node["id"]))
            x += nw + step_gap
        content_bottom = center_y + max_h / 2.0 + (gutter_extra if has_back_edge else 24)
        view_w = snap4(x - step_gap + margin_x)
    else:
        max_w = max(w for w, _ in sizes)
        hdr_h = 88 if subtitle else 68
        center_x = margin_x + (gutter_extra if has_back_edge else 24) + max_w / 2.0
        y = hdr_h + 16
        for node, (nw, nh) in zip(nodes, sizes, strict=True):
            rects[str(node["id"])] = Rect(center_x - nw / 2.0, y, nw, nh, str(node.get("label") or node["id"]))
            y += nh + step_gap
        content_bottom = y - step_gap + 24
        view_w = snap4(max(760, center_x + max_w / 2.0 + (gutter_extra if has_skip_edge else 24) + margin_x))

    legend_y = content_bottom + 16
    view_h = snap4(legend_y + 52)
    legend_items = list(spec.get("legend") or [
        ("box", skin.ink, "Process Step"),
        ("focal", skin.accent, "Focal Step"),
        ("line", skin.muted, "Main Flow"),
        ("dashed", skin.accent, "Retry / Feedback"),
    ])

    body_parts = [_render_svg_title_block(view_w, title, subtitle, skin, eyebrow="FLOWCHART")]

    # Connectors first
    back_lane = 0
    skip_lane = 0
    for e in edges:
        src_id = str(e["from"])
        dst_id = str(e["to"])
        if src_id not in rects or dst_id not in rects:
            continue
        r0 = rects[src_id]
        r1 = rects[dst_id]
        i0 = idx_map[src_id]
        i1 = idx_map[dst_id]
        lbl = str(e.get("label") or "")
        role = str(e.get("role") or ("accent" if e.get("branch") == "retry" else "default"))
        dashed = bool(e.get("dashed") or i1 < i0)

        if i1 == i0 + 1:
            if direction == "lr":
                pts = [(r0.right, r0.cy), (r1.x, r1.cy)]
                lpos = ((r0.right + r1.x) / 2.0, r0.cy)
                orient = "above"
            else:
                pts = [(r0.cx, r0.bottom), (r1.cx, r1.y)]
                lpos = (r0.cx, (r0.bottom + r1.y) / 2.0)
                orient = "right"
        elif i1 > i0 + 1:
            skip_lane += 1
            if direction == "lr":
                top_y = min(r0.y, r1.y) - 24 - (skip_lane - 1) * 24
                pts = [(r0.cx, r0.y), (r0.cx, top_y), (r1.cx, top_y), (r1.cx, r1.y)]
                lpos = ((r0.cx + r1.cx) / 2.0, top_y)
                orient = "above"
            else:
                rx = max(r0.right, r1.right) + 32 + (skip_lane - 1) * 24
                pts = [(r0.right, r0.cy), (rx, r0.cy), (rx, r1.cy), (r1.right, r1.cy)]
                lpos = (rx, (r0.cy + r1.cy) / 2.0)
                orient = "right"
        else:
            back_lane += 1
            if direction == "lr":
                bot_y = max(r0.bottom, r1.bottom) + 28 + (back_lane - 1) * 24
                pts = [(r0.cx, r0.bottom), (r0.cx, bot_y), (r1.cx, bot_y), (r1.cx, r1.bottom)]
                lpos = ((r0.cx + r1.cx) / 2.0, bot_y)
                orient = "below"
            else:
                lx = min(r0.x, r1.x) - 32 - (back_lane - 1) * 24
                pts = [(r0.x, r0.cy), (lx, r0.cy), (lx, r1.cy), (r1.x, r1.cy)]
                lpos = (lx, (r0.cy + r1.cy) / 2.0)
                orient = "left"

        body_parts.append(
            render_connector(
                pts,
                slug,
                skin,
                role=role,
                dashed=dashed,
                label=lbl,
                label_pos=lpos,
                label_orientation=orient,
            )
        )

    # Nodes
    for node in nodes:
        nid = str(node["id"])
        r = rects[nid]
        ntype = str(node.get("type") or "process").lower()
        lbl = str(node.get("label") or node.get("name") or nid)
        sub = str(node.get("subtitle") or "")
        is_focal = bool(node.get("focal") or ntype == "focal")

        if ntype == "decision":
            fill = skin.accent_tint if is_focal else skin.surface
            stroke = skin.accent if is_focal else skin.ink
            pts_poly = f"{r.cx:.1f},{r.y:.1f} {r.right:.1f},{r.cy:.1f} {r.cx:.1f},{r.bottom:.1f} {r.x:.1f},{r.cy:.1f}"
            fs = 12.5 if contains_cjk(lbl) else 12.0
            lines = _safe_wrap_node_lines(lbl, r.w * 0.56, fs)
            lh = fs * 1.25
            start_y = r.cy - (len(lines) - 1) * lh / 2.0 + fs * 0.35
            text_xml = "".join(
                f'<text x="{r.cx:.1f}" y="{start_y + i * lh:.1f}" fill="{skin.ink}" '
                f'font-size="{fs:.1f}" font-weight="600" font-family="{xml_esc(FONT_SANS)}" '
                f'text-anchor="middle">{xml_esc(ln)}</text>'
                for i, ln in enumerate(lines)
            )
            body_parts.append(
                f'<g class="node-box" data-node-label="{xml_esc(lbl)}">'
                f'<rect x="{r.x:.1f}" y="{r.y:.1f}" width="{r.w:.1f}" height="{r.h:.1f}" opacity="0"/>'
                f'<polygon points="{pts_poly}" fill="{skin.paper}"/>'
                f'<polygon points="{pts_poly}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'
                f"{text_xml}</g>"
            )
        elif ntype == "terminal":
            body_parts.append(
                render_node_box(
                    r,
                    lbl,
                    skin,
                    subtitle=sub,
                    treatment="focal" if is_focal else "input",
                    radius=int(r.h // 2),
                )
            )
        elif ntype == "io":
            body_parts.append(
                render_node_box(r, lbl, skin, subtitle=sub, tag="I/O", treatment="focal" if is_focal else "store")
            )
        else:
            body_parts.append(
                render_node_box(r, lbl, skin, subtitle=sub, treatment="focal" if is_focal else "backend")
            )

    body_parts.append(render_legend(view_w, legend_y, legend_items, skin))
    svg = build_accessible_svg(slug=slug, title=title, desc=desc, width=view_w, height=view_h, skin=skin, body_xml="\n".join(body_parts))
    return svg, warnings


def _render_layered_stack(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Layered stack diagram for {title}.")

    layers: list[dict[str, Any]] = list(spec.get("layers") or [])
    if not layers:
        raise ValueError("layered_stack spec requires a non-empty 'layers' list.")
    side_rails: list[dict[str, Any]] = list(spec.get("side_rails") or [])[:2]
    inter_labels: list[str] = list(spec.get("inter_layer_labels") or [])

    focal_count = sum(1 for ly in layers if ly.get("focal")) + sum(
        1 for ly in layers for m in (ly.get("modules") or []) if m.get("focal")
    )
    _check_focal_budget(focal_count, warnings)

    margin_x = 36
    label_col_w = 188
    rail_w = 104
    rail_gap = 16
    layer_h = 84
    layer_gap = 28

    max_mods = max(1, *(len(ly.get("modules") or []) for ly in layers))
    mod_area_w = max(660, max_mods * 164 + (max_mods - 1) * 14)
    rails_total_w = len(side_rails) * (rail_w + rail_gap)
    view_w = snap4(margin_x * 2 + label_col_w + 16 + mod_area_w + rails_total_w)
    stack_w = view_w - margin_x * 2 - rails_total_w

    hdr_y = 88 if subtitle else 68
    y = hdr_y
    layer_rects: list[Rect] = []
    body_parts = [_render_svg_title_block(view_w, title, subtitle, skin, eyebrow="LAYERED STACK")]

    # Compute layer bounds first so inter-layer arrows can be emitted before node boxes
    for ly in layers:
        layer_rects.append(Rect(margin_x, y, stack_w, layer_h, str(ly.get("name", ""))))
        y += layer_h + layer_gap
    stack_bottom = layer_rects[-1].bottom

    # Inter-layer vertical arrows
    for i in range(len(layer_rects) - 1):
        r0, r1 = layer_rects[i], layer_rects[i + 1]
        xs = fan_positions(r0.x + label_col_w + 16, r0.w - label_col_w - 32, min(3, max(1, len(layers[i].get("modules") or []))))
        ilbl = inter_labels[i] if i < len(inter_labels) else ""
        for k, ax in enumerate(xs):
            body_parts.append(
                render_connector(
                    [(ax, r0.bottom), (ax, r1.y)],
                    slug,
                    skin,
                    role="default",
                    bidirectional=True,
                    label=ilbl if k == len(xs) // 2 else "",
                    label_pos=(ax, (r0.bottom + r1.y) / 2.0),
                    label_orientation="right",
                )
            )

    # Layer containers + labels + modules
    for r, ly in zip(layer_rects, layers, strict=True):
        is_focal_layer = bool(ly.get("focal"))
        zone_fill = skin.accent_tint if is_focal_layer else skin.paper_2
        zone_stroke = skin.accent if is_focal_layer else skin.rule_solid
        bar_color = skin.accent if is_focal_layer else skin.ink
        body_parts.append(
            f'<rect x="{r.x:.1f}" y="{r.y:.1f}" width="{r.w:.1f}" height="{r.h:.1f}" '
            f'rx="8" fill="{zone_fill}" stroke="{zone_stroke}" stroke-width="1.1"/>'
        )
        body_parts.append(
            f'<rect x="{r.x:.1f}" y="{r.y:.1f}" width="6" height="{r.h:.1f}" rx="3" fill="{bar_color}"/>'
        )
        tag = str(ly.get("tag") or "")
        lname = str(ly.get("name") or "")
        lsub = str(ly.get("subtitle") or "")
        if tag:
            tc = contains_cjk(tag)
            tc_ls = "" if tc else 'letter-spacing="1.1"'
            body_parts.append(
                f'<text x="{r.x + 20:.1f}" y="{r.y + 22:.1f}" fill="{skin.muted}" '
                f'font-size="{12 if tc else 8.5}" font-family="{xml_esc(FONT_SANS if tc else FONT_MONO)}" '
                f"{tc_ls}>{xml_esc(tag if tc else tag.upper())}</text>"
            )
        body_parts.append(
            f'<text x="{r.x + 20:.1f}" y="{r.y + (44 if tag else 38):.1f}" fill="{skin.ink}" '
            f'font-size="13.5" font-weight="600" font-family="{xml_esc(FONT_SANS)}">{xml_esc(lname)}</text>'
        )
        if lsub:
            sc = contains_cjk(lsub)
            body_parts.append(
                f'<text x="{r.x + 20:.1f}" y="{r.y + (64 if tag else 58):.1f}" fill="{skin.soft}" '
                f'font-size="{12 if sc else 9.5}" font-family="{xml_esc(FONT_SANS if sc else FONT_MONO)}">'
                f"{xml_esc(lsub)}</text>"
            )

        mods = list(ly.get("modules") or [])
        if mods:
            mx_start = r.x + label_col_w + 16
            avail_w = r.w - label_col_w - 30
            mgap = 12
            mw = snap4((avail_w - (len(mods) - 1) * mgap) / len(mods), mode="floor")
            for j, mod in enumerate(mods):
                mr = Rect(mx_start + j * (mw + mgap), r.y + 12, mw, r.h - 24, str(mod.get("name", "")))
                body_parts.append(
                    render_node_box(
                        mr,
                        str(mod.get("name", "")),
                        skin,
                        subtitle=str(mod.get("subtitle", "")),
                        treatment="focal" if mod.get("focal") else "backend",
                    )
                )

    # Cross-cutting side rails
    rail_x = margin_x + stack_w + rail_gap
    for rail in side_rails:
        rr = Rect(rail_x, hdr_y, rail_w, stack_bottom - hdr_y, str(rail.get("name", "")))
        treat = "security" if rail.get("kind") == "security" else "store"
        fill = skin.accent_tint if treat == "security" else skin.paper_2
        stroke = skin.accent if treat == "security" else skin.muted
        dash = ' stroke-dasharray="4,3"' if treat == "security" else ""
        body_parts.append(
            f'<g class="node-box" data-node-label="{xml_esc(rr.label)}">'
            f'<rect x="{rr.x:.1f}" y="{rr.y:.1f}" width="{rr.w:.1f}" height="{rr.h:.1f}" rx="8" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.1"{dash}/>'
        )
        r_lines = _safe_wrap_node_lines(rr.label, rail_w - 16, 12.5)
        ry_start = rr.cy - (len(r_lines) - 1) * 16 / 2.0
        for idx_l, rl in enumerate(r_lines):
            body_parts.append(
                f'<text x="{rr.cx:.1f}" y="{ry_start + idx_l * 16:.1f}" fill="{skin.ink}" '
                f'font-size="12.5" font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">'
                f"{xml_esc(rl)}</text>"
            )
        rsub = str(rail.get("subtitle") or "")
        if rsub:
            sub_lines = _safe_wrap_node_lines(rsub, rail_w - 16, 11.5 if contains_cjk(rsub) else 9.0, is_mono=not contains_cjk(rsub))
            for idx_s, sl in enumerate(sub_lines):
                body_parts.append(
                    f'<text x="{rr.cx:.1f}" y="{ry_start + len(r_lines) * 16 + 8 + idx_s * 14:.1f}" '
                    f'fill="{skin.soft}" font-size="{11.5 if contains_cjk(rsub) else 9.0}" '
                    f'font-family="{xml_esc(FONT_SANS if contains_cjk(rsub) else FONT_MONO)}" text-anchor="middle">'
                    f"{xml_esc(sl)}</text>"
                )
        body_parts.append("</g>")
        rail_x += rail_w + rail_gap

    legend_y = stack_bottom + 28
    view_h = snap4(legend_y + 52)
    legend_items = list(spec.get("legend") or [
        ("box", skin.ink, "Module"),
        ("focal", skin.accent, "Focal Layer / Module"),
        ("line", skin.muted, "Layer Interface"),
    ])
    body_parts.append(render_legend(view_w, legend_y, legend_items, skin))

    svg = build_accessible_svg(slug=slug, title=title, desc=desc, width=view_w, height=view_h, skin=skin, body_xml="\n".join(body_parts))
    return svg, warnings


def _render_harvey_ball(cx: float, cy: float, r: float, level: str, color: str, bg: str) -> str:
    lv = level.lower()
    if lv in ("full", "high", "yes", "true", "pass"):
        return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{color}" stroke="{color}" stroke-width="1.2"/>'
    if lv in ("partial", "medium", "mid"):
        return (
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{bg}" stroke="{color}" stroke-width="1.2"/>'
            f'<path d="M {cx:.1f} {cy - r:.1f} A {r:.1f} {r:.1f} 0 0 0 {cx:.1f} {cy + r:.1f} Z" fill="{color}"/>'
        )
    return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{bg}" stroke="{color}" stroke-width="1.1" opacity="0.55"/>'


def _render_comparison_matrix(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Comparison matrix for {title}.")
    metric_header = str(spec.get("metric_header") or "Criterion")
    footnote = str(spec.get("footnote") or "")

    columns: list[dict[str, Any]] = list(spec.get("columns") or [])
    rows: list[dict[str, Any]] = list(spec.get("rows") or [])
    if not columns or not rows:
        raise ValueError("comparison_matrix spec requires non-empty 'columns' and 'rows'.")

    focal_count = sum(1 for c in columns if c.get("focal"))
    _check_focal_budget(focal_count, warnings)

    margin_x = 36
    # Calculate column widths generously from actual text budgets
    metric_texts = [metric_header] + [str(r.get("metric", "")) + (f" ({r['unit']})" if r.get("unit") else "") for r in rows]
    metric_col_w = max(180, min(320, snap4(max(estimate_text_width(t, 12.5) for t in metric_texts) + 32)))

    col_ws: list[int] = []
    for ci, col in enumerate(columns):
        texts = [str(col.get("name", "")), str(col.get("subtitle", ""))]
        for r in rows:
            vals = r.get("values") or []
            if ci < len(vals):
                texts.append(str(vals[ci]))
        mw = max(estimate_text_width(t, 12.5 if contains_cjk(t) else 11.5) for t in texts)
        col_ws.append(max(116, min(216, snap4(mw + 28))))

    table_w = metric_col_w + sum(col_ws)
    view_w = snap4(max(760, table_w + margin_x * 2))
    # Distribute extra slack evenly if view_w grew past table_w
    extra = view_w - margin_x * 2 - table_w
    if extra > 0:
        metric_col_w += extra // 2
        per_col = (extra - extra // 2) // len(col_ws)
        col_ws = [w + per_col for w in col_ws]
        col_ws[-1] += (view_w - margin_x * 2 - metric_col_w - sum(col_ws))

    hdr_top = 88 if subtitle else 68
    th_h = 62 if any(c.get("subtitle") for c in columns) else 44
    row_h = 44
    table_h = th_h + len(rows) * row_h
    footnote_fs = 12.0 if contains_cjk(footnote) else 11.0
    footnote_lines = wrap_lines(footnote, view_w - margin_x * 2 - 24, footnote_fs) if footnote else []
    footnote_lh = footnote_fs * 1.4
    footer_space = (48 + len(footnote_lines) * footnote_lh + 12) if footnote_lines else 48
    view_h = snap4(hdr_top + table_h + footer_space)

    body_parts = [_render_svg_title_block(view_w, title, subtitle, skin, eyebrow="COMPARISON MATRIX")]

    # Focal column tinted background (drawn behind rules/text)
    cx = margin_x + metric_col_w
    col_xs: list[int] = []
    for cw, col in zip(col_ws, columns, strict=True):
        col_xs.append(cx)
        if col.get("focal"):
            body_parts.append(
                f'<rect x="{cx}" y="{hdr_top}" width="{cw}" height="{table_h}" fill="{skin.accent_tint}"/>'
            )
            body_parts.append(
                f'<rect x="{cx}" y="{hdr_top}" width="{cw}" height="3" fill="{skin.accent}"/>'
            )
        cx += cw

    # Outer top & header bottom rules (editorial table: NO vertical cage!)
    table_end_x = margin_x + metric_col_w + sum(col_ws)
    body_parts.append(f'<line x1="{margin_x}" y1="{hdr_top}" x2="{table_end_x}" y2="{hdr_top}" stroke="{skin.ink}" stroke-width="1.4"/>')
    body_parts.append(f'<line x1="{margin_x}" y1="{hdr_top + th_h}" x2="{table_end_x}" y2="{hdr_top + th_h}" stroke="{skin.ink}" stroke-width="1.0"/>')

    # Column headers
    mh_cjk = contains_cjk(metric_header)
    mh_ls = "" if mh_cjk else 'letter-spacing="1.0"'
    body_parts.append(
        f'<text x="{margin_x + 12}" y="{hdr_top + th_h * 0.58:.1f}" fill="{skin.muted}" '
        f'font-size="{12 if mh_cjk else 10.0}" font-family="{xml_esc(FONT_SANS if mh_cjk else FONT_MONO)}" '
        f'font-weight="600" {mh_ls}>{xml_esc(metric_header if mh_cjk else metric_header.upper())}</text>'
    )
    for x0, cw, col in zip(col_xs, col_ws, columns, strict=True):
        col_name = str(col.get("name", ""))
        col_sub = str(col.get("subtitle", ""))
        text_color = skin.accent if col.get("focal") else skin.ink
        cy_name = hdr_top + (24 if col_sub else th_h * 0.60)
        body_parts.append(
            f'<text x="{x0 + cw / 2:.1f}" y="{cy_name:.1f}" fill="{text_color}" '
            f'font-size="13" font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">'
            f"{xml_esc(col_name)}</text>"
        )
        if col_sub:
            sc = contains_cjk(col_sub)
            body_parts.append(
                f'<text x="{x0 + cw / 2:.1f}" y="{hdr_top + 46:.1f}" fill="{skin.soft}" '
                f'font-size="{12.0 if sc else 10.0}" font-family="{xml_esc(FONT_SANS if sc else FONT_MONO)}" '
                f'text-anchor="middle">{xml_esc(col_sub)}</text>'
            )

    # Data rows
    rating_tokens = {"full", "high", "partial", "medium", "mid", "none", "low"}
    for ri, row in enumerate(rows):
        ry = hdr_top + th_h + ri * row_h
        ry_mid = ry + row_h / 2.0
        metric_lbl = str(row.get("metric", ""))
        unit = str(row.get("unit", ""))
        full_lbl = f"{metric_lbl} ({unit})" if unit else metric_lbl
        body_parts.append(
            f'<text x="{margin_x + 12}" y="{ry_mid + 4.5:.1f}" fill="{skin.ink}" '
            f'font-size="12.5" font-weight="500" font-family="{xml_esc(FONT_SANS)}">{xml_esc(full_lbl)}</text>'
        )

        vals = list(row.get("values") or [])
        for ci, (x0, cw, col) in enumerate(zip(col_xs, col_ws, columns, strict=True)):
            val = vals[ci] if ci < len(vals) else "-"
            cell_cx = x0 + cw / 2.0
            is_focal_col = bool(col.get("focal"))
            fg = skin.accent if is_focal_col else skin.ink
            if isinstance(val, bool):
                body_parts.append(_render_harvey_ball(cell_cx, ry_mid, 6.5, "full" if val else "none", fg, skin.surface))
            elif isinstance(val, str) and val.strip().lower() in rating_tokens:
                body_parts.append(_render_harvey_ball(cell_cx, ry_mid, 6.5, val.strip().lower(), fg, skin.surface))
            else:
                sval = str(val)
                is_cjk = contains_cjk(sval)
                ff = FONT_SANS if is_cjk else FONT_MONO
                fs = 12.0 if is_cjk else 11.0
                fw = "600" if is_focal_col else "400"
                body_parts.append(
                    f'<text x="{cell_cx:.1f}" y="{ry_mid + 4.0:.1f}" fill="{fg}" '
                    f'font-size="{fs:.1f}" font-weight="{fw}" font-family="{xml_esc(ff)}" text-anchor="middle">'
                    f"{xml_esc(sval)}</text>"
                )

        # Horizontal hairline rule
        rule_color = skin.ink if ri == len(rows) - 1 else skin.rule
        rule_w = "1.2" if ri == len(rows) - 1 else "0.9"
        body_parts.append(
            f'<line x1="{margin_x}" y1="{ry + row_h}" x2="{table_end_x}" y2="{ry + row_h}" '
            f'stroke="{rule_color}" stroke-width="{rule_w}"/>'
        )

    # Compact key for Harvey balls (dynamic spacing prevents overlap)
    key_y = hdr_top + table_h + 24
    kx = margin_x + 12.0
    for lv, lbl in (("full", "Full / Yes"), ("partial", "Partial"), ("none", "None / No")):
        body_parts.append(_render_harvey_ball(kx + 6, key_y, 5.5, lv, skin.muted, skin.surface))
        body_parts.append(
            f'<text x="{kx + 18:.1f}" y="{key_y + 3.6:.1f}" fill="{skin.soft}" font-size="10.0" '
            f'font-family="{xml_esc(FONT_MONO)}">{lbl}</text>'
        )
        kx += 18.0 + estimate_text_width(lbl, 10.0, is_mono=True) + 28.0
    if footnote_lines:
        fy = key_y + 24.0
        for line in footnote_lines:
            body_parts.append(
                f'<text x="{margin_x + 12}" y="{fy:.1f}" fill="{skin.muted}" font-size="{footnote_fs:.1f}" '
                f'font-family="{xml_esc(FONT_SANS)}">{xml_esc(line)}</text>'
            )
            fy += footnote_lh

    svg = build_accessible_svg(slug=slug, title=title, desc=desc, width=view_w, height=view_h, skin=skin, body_xml="\n".join(body_parts))
    return svg, warnings


def render_template_svg(template_name: str, spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    t = template_name.strip().lower()
    if t == "architecture":
        return _render_architecture(spec, skin)
    if t == "flowchart":
        return _render_flowchart(spec, skin)
    if t == "layered_stack":
        return _render_layered_stack(spec, skin)
    if t == "comparison_matrix":
        return _render_comparison_matrix(spec, skin)
    if t in ENGINEERING_TEMPLATE_CATALOG:
        return render_engineering_template(t, spec, skin)
    if t in ACADEMIC_TEMPLATE_CATALOG:
        return render_academic_template(t, spec, skin)
    if t in RESEARCH_TEMPLATE_CATALOG:
        return render_research_template(t, spec, skin)
    raise ValueError(
        f"Unknown template '{template_name}'. Available: {', '.join(sorted(TEMPLATE_CATALOG))}"
    )
