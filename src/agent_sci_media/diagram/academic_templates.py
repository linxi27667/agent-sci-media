"""Two academic & systems engineering SVG templates: state_machine and ablation_table.

Follows the diagram-design (MIT) editorial grammar:
- 4px structural grid, zero drop shadows, WCAG >=4.5:1 text tokens across all skins.
- Zero diagonal <line> elements (curves/arrows/checkmarks strictly use <path>/<polygon>).
- Accessible <svg role="img" aria-labelledby="..."> with first-child <title>, <desc>,
  slug-prefixed <defs>, and data-diagram-type attribute.
- Full CJK width budgeting with >=12px Han floor and zero external network dependencies.
"""

from __future__ import annotations

import math
import re
from typing import Any

from agent_sci_media.diagram.engineering_templates import (
    _check_focal_budget,
    _render_footnote,
    _render_header,
    _render_wrapped_legend,
)
from agent_sci_media.diagram.svg_primitives import (
    Rect,
    build_accessible_svg,
    orthogonal_path_d,
    render_arrow_label,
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

ACADEMIC_TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "state_machine": {
        "name": "state_machine",
        "title": "Finite State Machine (FSM) Diagram",
        "description": "Engineering & protocol finite state machine with initial/final/fault state markers, entry/exit compartments, guarded transitions (event [guard] / action), self-loops, and separated orthogonal/curved bidirectional arcs.",
        "required_keys": ["title", "states"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "initial",
            "transitions",
            "columns",
            "legend",
            "footnote",
        ],
    },
    "ablation_table": {
        "name": "ablation_table",
        "title": "Booktabs / IEEE Ablation & Statistical Comparison Table",
        "description": "Publication-grade booktabs statistical comparison table with grouped metric headers (cmidrules), component ablation toggles, mean ± std cells, automatic bold best & underlined second-best, and baseline delta badges.",
        "required_keys": ["title", "rows"],
        "optional_keys": [
            "slug",
            "subtitle",
            "desc",
            "method_header",
            "components",
            "metric_groups",
            "metrics",
            "show_deltas",
            "highlight_best",
            "underline_second",
            "footnote",
        ],
    },
}


# ---------------------------------------------------------------------------
# Template 9: state_machine
# ---------------------------------------------------------------------------


def _format_transition_label(tr: dict[str, Any]) -> str:
    explicit = str(tr.get("label") or "").strip()
    if explicit:
        return explicit
    parts: list[str] = []
    ev = str(tr.get("event") or "").strip()
    guard = str(tr.get("guard") or "").strip()
    action = str(tr.get("action") or "").strip()
    if ev:
        parts.append(ev)
    if guard:
        parts.append(guard if (guard.startswith("[") and guard.endswith("]")) else f"[{guard}]")
    if action:
        parts.append(f"/ {action}")
    return " ".join(parts)


def _edge_color_and_marker(slug: str, role: str, skin: Skin) -> tuple[str, str]:
    r = role.lower().strip()
    if r == "accent":
        return skin.accent, f"url(#{slug}-arrow-accent)"
    if r == "link":
        return skin.link, f"url(#{slug}-arrow-link)"
    return skin.muted, f"url(#{slug}-arrow)"


def _render_state_box(
    rect: Rect,
    state: dict[str, Any],
    skin: Skin,
) -> str:
    label = str(state.get("label") or state.get("name") or state["id"])
    sub = str(state.get("subtitle") or "").strip()
    entry_act = str(state.get("entry_action") or state.get("entry") or "").strip()
    exit_act = str(state.get("exit_action") or state.get("exit") or "").strip()
    kind = str(state.get("kind") or "normal").lower().strip()
    is_focal = bool(state.get("focal") or kind == "focal")
    is_final = kind == "final"
    is_error = kind in ("error", "fault")

    if is_focal or is_error:
        fill = skin.accent_tint
        stroke = skin.accent
        sw = 1.5
        dash = ' stroke-dasharray="5,3"' if is_error else ""
    elif kind == "initial":
        fill = skin.surface
        stroke = skin.link
        sw = 1.35
        dash = ""
    else:
        fill = skin.surface
        stroke = skin.ink
        sw = 1.2
        dash = ""

    rx = 12
    parts = [
        f'<g class="node-box" data-node-label="{xml_esc(label)}">',
        f'<rect x="{rect.x:.1f}" y="{rect.y:.1f}" width="{rect.w:.1f}" height="{rect.h:.1f}" rx="{rx}" fill="{skin.paper}"/>',
        f'<rect x="{rect.x:.1f}" y="{rect.y:.1f}" width="{rect.w:.1f}" height="{rect.h:.1f}" rx="{rx}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash}/>',
    ]
    if is_final:
        parts.append(
            f'<rect x="{rect.x + 4:.1f}" y="{rect.y + 4:.1f}" width="{rect.w - 8:.1f}" '
            f'height="{rect.h - 8:.1f}" rx="{max(4, rx - 3)}" fill="none" stroke="{stroke}" stroke-width="1.1"/>'
        )

    inner_w = max(60.0, rect.w - 22.0)
    lbl_fs = 13.0 if contains_cjk(label) else 12.5
    lbl_lines = wrap_lines(label, inner_w, lbl_fs)

    actions: list[str] = []
    if entry_act:
        actions.append(f"entry / {entry_act}" if not entry_act.startswith("entry") else entry_act)
    if exit_act:
        actions.append(f"exit / {exit_act}" if not exit_act.startswith("exit") else exit_act)
    if sub and not actions:
        actions.append(sub)
    elif sub and actions:
        actions.insert(0, sub)

    if actions:
        header_h = max(32.0, len(lbl_lines) * (lbl_fs * 1.3) + 12.0)
        div_y = rect.y + header_h
        ly = rect.y + (header_h - len(lbl_lines) * lbl_fs * 1.25) / 2.0 + lbl_fs * 0.9
        for ln in lbl_lines:
            parts.append(
                f'<text x="{rect.cx:.1f}" y="{ly:.1f}" fill="{skin.ink}" font-size="{lbl_fs:.1f}" '
                f'font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">{xml_esc(ln)}</text>'
            )
            ly += lbl_fs * 1.25
        inset = 8.0 if is_final else 2.0
        parts.append(
            f'<line x1="{rect.x + inset:.1f}" y1="{div_y:.1f}" x2="{rect.right - inset:.1f}" y2="{div_y:.1f}" '
            f'stroke="{skin.rule_solid}" stroke-width="0.9"/>'
        )
        ay = div_y + 16.0
        for act in actions:
            ac = contains_cjk(act)
            afs = 12.0 if ac else 9.5
            aff = FONT_SANS if ac else FONT_MONO
            parts.append(
                f'<text x="{rect.cx:.1f}" y="{ay:.1f}" fill="{skin.soft}" font-size="{afs:.1f}" '
                f'font-family="{xml_esc(aff)}" text-anchor="middle">{xml_esc(act)}</text>'
            )
            ay += afs * 1.45
    else:
        total_h = len(lbl_lines) * lbl_fs * 1.3
        ly = rect.cy - total_h / 2.0 + lbl_fs * 0.85
        for ln in lbl_lines:
            parts.append(
                f'<text x="{rect.cx:.1f}" y="{ly:.1f}" fill="{skin.ink}" font-size="{lbl_fs:.1f}" '
                f'font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">{xml_esc(ln)}</text>'
            )
            ly += lbl_fs * 1.3

    parts.append("</g>")
    return "\n".join(parts)


def _render_state_machine(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Finite state machine diagram for {title}.")

    states: list[dict[str, Any]] = list(spec.get("states") or [])
    if not states:
        raise ValueError("state_machine spec requires a non-empty 'states' list.")
    transitions: list[dict[str, Any]] = list(spec.get("transitions") or [])

    focal_count = sum(1 for s in states if s.get("focal") or str(s.get("kind", "")).lower() == "focal")
    _check_focal_budget(focal_count, warnings)

    # Identify initial state id
    initial_id = str(spec.get("initial") or "").strip()
    if not initial_id:
        for s in states:
            if str(s.get("kind") or "").lower() == "initial":
                initial_id = str(s["id"])
                break
        if not initial_id:
            initial_id = str(states[0]["id"])

    # Assign grid coordinates (respecting explicit row/col if provided)
    explicit_grid = all(("row" in s and "col" in s) for s in states)
    n_states = len(states)
    if explicit_grid:
        coords = {str(s["id"]): (int(s["row"]), int(s["col"])) for s in states}
    else:
        max_cols = int(spec.get("columns") or (n_states if n_states <= 4 else (3 if n_states <= 6 else 4)))
        max_cols = max(1, max_cols)
        coords = {}
        for idx, s in enumerate(states):
            r = idx // max_cols
            c = idx % max_cols
            coords[str(s["id"])] = (r, c)

    n_rows = max(r for r, _ in coords.values()) + 1
    n_cols = max(c for _, c in coords.values()) + 1

    # Measure generous uniform box dimensions so states align cleanly on the grid
    max_w = 160
    max_h = 68
    for s in states:
        lbl = str(s.get("label") or s.get("name") or s["id"])
        sub = str(s.get("subtitle") or "").strip()
        e_act = str(s.get("entry_action") or s.get("entry") or "").strip()
        x_act = str(s.get("exit_action") or s.get("exit") or "").strip()
        cand_ws = [estimate_text_width(lbl, 13.0 if contains_cjk(lbl) else 12.5) + 34.0]
        extra_lines = 0
        for t in (sub, f"entry / {e_act}" if e_act else "", f"exit / {x_act}" if x_act else ""):
            if t:
                extra_lines += 1
                tc = contains_cjk(t)
                cand_ws.append(estimate_text_width(t, 12.0 if tc else 9.5, is_mono=not tc) + 28.0)
        max_w = max(max_w, min(236, snap4(max(cand_ws))))
        if extra_lines > 0:
            max_h = max(max_h, snap4(42 + extra_lines * 18 + 12))

    # Measure transition labels to keep horizontal corridors collision-free
    max_tr_lbl_w = 0.0
    for tr in transitions:
        tl = _format_transition_label(tr)
        if tl:
            tc = contains_cjk(tl)
            max_tr_lbl_w = max(max_tr_lbl_w, estimate_text_width(tl, 12.0 if tc else 9.5, is_mono=not tc) + 20.0)

    col_gap = max(112, min(188, snap4(max(112.0, max_tr_lbl_w * 0.85 + 24.0))))
    row_gap = 104

    has_self_loop_top = any(
        str(tr.get("from")) == str(tr.get("to")) and coords.get(str(tr.get("from")), (1, 0))[0] == 0
        for tr in transitions
    )
    has_self_loop_bot = any(
        str(tr.get("from")) == str(tr.get("to")) and coords.get(str(tr.get("from")), (0, 0))[0] == n_rows - 1
        for tr in transitions
    )

    # Check if we need outer top/bottom bypass lanes for non-adjacent same-row or multi-hop transitions
    top_bypass_count = 0
    bot_bypass_count = 0
    for tr in transitions:
        s_from = str(tr.get("from", ""))
        s_to = str(tr.get("to", ""))
        if s_from not in coords or s_to not in coords or s_from == s_to:
            continue
        r0, c0 = coords[s_from]
        r1, c1 = coords[s_to]
        if r0 == r1 and abs(c1 - c0) > 1:
            if r0 == 0 and c1 > c0:
                top_bypass_count += 1
            else:
                bot_bypass_count += 1

    margin_l = 84  # generous left space for initial pseudostate circle + entry arrow
    margin_r = 48
    hdr_bottom = 84 if subtitle else 64
    top_pad = 32 + (44 if has_self_loop_top else 0) + top_bypass_count * 34
    bot_pad = 28 + (48 if has_self_loop_bot else 0) + bot_bypass_count * 34

    grid_x0 = margin_l
    grid_y0 = hdr_bottom + top_pad
    grid_w = n_cols * max_w + max(0, n_cols - 1) * col_gap
    grid_h = n_rows * max_h + max(0, n_rows - 1) * row_gap

    view_w = snap4(max(820, grid_x0 + grid_w + margin_r))
    # Center grid if view_w grew beyond required width
    slack_x = (view_w - margin_r - margin_l) - grid_w
    if slack_x > 16:
        grid_x0 += snap4(slack_x / 2.0, mode="floor")

    rects: dict[str, Rect] = {}
    for s in states:
        sid = str(s["id"])
        r, c = coords[sid]
        rx = grid_x0 + c * (max_w + col_gap)
        ry = grid_y0 + r * (max_h + row_gap)
        rects[sid] = Rect(rx, ry, max_w, max_h, str(s.get("label") or sid))

    legend_y = grid_y0 + grid_h + bot_pad + 12
    legend_items: list[tuple[str, str, str]] = list(spec.get("legend") or [
        ("dot", skin.ink, "Initial State"),
        ("box", skin.ink, "State"),
        ("focal", skin.accent, "Focal / Guarded Alert"),
        ("line", skin.muted, "Transition [guard] / action"),
        ("dashed", skin.accent, "Fault / Recovery"),
    ])
    leg_xml, leg_bottom = _render_wrapped_legend(view_w, legend_y, legend_items, skin)
    footnote = str(spec.get("footnote") or "")
    fn_xml, fn_bottom = _render_footnote(view_w, leg_bottom + 6, footnote, skin)
    view_h = snap4(fn_bottom + 20)

    body_parts: list[str] = [_render_header(view_w, title, subtitle, skin, eyebrow="STATE MACHINE")]

    # Pre-scan reverse transition pairs so A<->B separate cleanly
    edge_pairs: set[tuple[str, str]] = {
        (str(tr.get("from", "")), str(tr.get("to", "")))
        for tr in transitions
        if str(tr.get("from", "")) in rects and str(tr.get("to", "")) in rects
    }

    # 1. Draw initial pseudostate + arrow to initial state
    if initial_id in rects:
        r_init = rects[initial_id]
        dot_cx = r_init.x - 36.0
        dot_cy = r_init.cy
        body_parts.append(f'<circle cx="{dot_cx:.1f}" cy="{dot_cy:.1f}" r="6.5" fill="{skin.ink}"/>')
        body_parts.append(
            f'<line x1="{dot_cx + 6.5:.1f}" y1="{dot_cy:.1f}" x2="{r_init.x - 1.5:.1f}" y2="{dot_cy:.1f}" '
            f'stroke="{skin.ink}" stroke-width="1.4" marker-end="url(#{slug}-arrow)"/>'
        )

    # 2. Draw transitions BEFORE state boxes (z-order contract; deferred labels go on top!)
    label_overlays: list[str] = []
    top_lane = 0
    bot_lane = 0
    inter_row_lane: dict[int, int] = {}

    for tr in transitions:
        s_from = str(tr.get("from", ""))
        s_to = str(tr.get("to", ""))
        if s_from not in rects or s_to not in rects:
            continue
        r0 = rects[s_from]
        r1 = rects[s_to]
        row0, col0 = coords[s_from]
        row1, col1 = coords[s_to]
        role = str(tr.get("role") or "default")
        dashed = bool(tr.get("dashed", False))
        lbl = _format_transition_label(tr)
        color, marker_end = _edge_color_and_marker(slug, role, skin)
        dash_attr = ' stroke-dasharray="5,4"' if dashed else ""

        # Case A: Self-loop
        if s_from == s_to:
            go_up = row0 == 0
            if go_up:
                sx, ex = r0.cx - 22.0, r0.cx + 22.0
                sy = r0.y
                cy_ctrl = r0.y - 44.0
                d = f"M {sx:.1f} {sy:.1f} C {sx - 10:.1f} {cy_ctrl:.1f}, {ex + 10:.1f} {cy_ctrl:.1f}, {ex:.1f} {sy - 1.5:.1f}"
                lpos = (r0.cx, r0.y - 34.0)
                lorient = "above"
            else:
                sx, ex = r0.cx - 22.0, r0.cx + 22.0
                sy = r0.bottom
                cy_ctrl = r0.bottom + 44.0
                d = f"M {sx:.1f} {sy:.1f} C {sx - 10:.1f} {cy_ctrl:.1f}, {ex + 10:.1f} {cy_ctrl:.1f}, {ex:.1f} {sy + 1.5:.1f}"
                lpos = (r0.cx, r0.bottom + 34.0)
                lorient = "below"
            body_parts.append(
                f'<path d="{d}" stroke="{color}" stroke-width="1.35" fill="none"{dash_attr} marker-end="{marker_end}"/>'
            )
            if lbl:
                label_overlays.append(render_arrow_label(lpos[0], lpos[1], lbl, skin, orientation=lorient, gap=6.0))
            continue

        has_reverse = (s_to, s_from) in edge_pairs

        # Case B: Same-row adjacent states
        if row0 == row1 and abs(col1 - col0) == 1:
            going_right = col1 > col0
            if has_reverse:
                # Curved quadratic arcs cleanly separated vertically
                y_off = -14.0 if going_right else 14.0
                bow = -20.0 if going_right else 20.0
                x_start = r0.right if going_right else r0.x
                x_end = (r1.x - 1.5) if going_right else (r1.right + 1.5)
                y_pt = r0.cy + y_off
                mx = (x_start + x_end) / 2.0
                d = f"M {x_start:.1f} {y_pt:.1f} Q {mx:.1f} {y_pt + bow:.1f} {x_end:.1f} {y_pt:.1f}"
                body_parts.append(
                    f'<path d="{d}" stroke="{color}" stroke-width="1.35" fill="none"{dash_attr} marker-end="{marker_end}"/>'
                )
                if lbl:
                    label_overlays.append(
                        render_arrow_label(
                            mx,
                            y_pt + bow * 0.5,
                            lbl,
                            skin,
                            orientation="above" if going_right else "below",
                            gap=6.0,
                        )
                    )
            else:
                x_start = r0.right if going_right else r0.x
                x_end = (r1.x - 1.5) if going_right else (r1.right + 1.5)
                body_parts.append(
                    f'<line x1="{x_start:.1f}" y1="{r0.cy:.1f}" x2="{x_end:.1f}" y2="{r1.cy:.1f}" '
                    f'stroke="{color}" stroke-width="1.35"{dash_attr} marker-end="{marker_end}"/>'
                )
                if lbl:
                    label_overlays.append(
                        render_arrow_label((x_start + x_end) / 2.0, r0.cy, lbl, skin, orientation="above", gap=7.0)
                    )
            continue

        # Case C: Same-column adjacent states
        if col0 == col1 and abs(row1 - row0) == 1:
            going_down = row1 > row0
            if has_reverse:
                x_off = 18.0 if going_down else -18.0
                bow = 20.0 if going_down else -20.0
                x_pt = r0.cx + x_off
                y_start = r0.bottom if going_down else r0.y
                y_end = (r1.y - 1.5) if going_down else (r1.bottom + 1.5)
                my = (y_start + y_end) / 2.0
                d = f"M {x_pt:.1f} {y_start:.1f} Q {x_pt + bow:.1f} {my:.1f} {x_pt:.1f} {y_end:.1f}"
                body_parts.append(
                    f'<path d="{d}" stroke="{color}" stroke-width="1.35" fill="none"{dash_attr} marker-end="{marker_end}"/>'
                )
                if lbl:
                    label_overlays.append(
                        render_arrow_label(
                            x_pt + bow * 0.55,
                            my,
                            lbl,
                            skin,
                            orientation="right" if going_down else "left",
                            gap=6.0,
                        )
                    )
            else:
                y_start = r0.bottom if going_down else r0.y
                y_end = (r1.y - 1.5) if going_down else (r1.bottom + 1.5)
                body_parts.append(
                    f'<line x1="{r0.cx:.1f}" y1="{y_start:.1f}" x2="{r1.cx:.1f}" y2="{y_end:.1f}" '
                    f'stroke="{color}" stroke-width="1.35"{dash_attr} marker-end="{marker_end}"/>'
                )
                if lbl:
                    label_overlays.append(
                        render_arrow_label(r0.cx, (y_start + y_end) / 2.0, lbl, skin, orientation="right", gap=8.0)
                    )
            continue

        # Case D: Same-row skip (non-adjacent columns) -> clean orthogonal top/bottom bypass lane
        if row0 == row1:
            use_top = row0 == 0 and col1 > col0
            if use_top:
                top_lane += 1
                lane_y = r0.y - 26.0 - (top_lane - 1) * 32.0
                pts = [(r0.cx, r0.y), (r0.cx, lane_y), (r1.cx, lane_y), (r1.cx, r1.y - 1.5)]
                lorient = "above"
            else:
                bot_lane += 1
                lane_y = r0.bottom + 28.0 + (bot_lane - 1) * 32.0
                pts = [(r0.cx, r0.bottom), (r0.cx, lane_y), (r1.cx, lane_y), (r1.cx, r1.bottom + 1.5)]
                lorient = "below"
            d = orthogonal_path_d(pts, radius=8.0)
            body_parts.append(
                f'<path d="{d}" stroke="{color}" stroke-width="1.35" fill="none" stroke-linejoin="round"'
                f'{dash_attr} marker-end="{marker_end}"/>'
            )
            if lbl:
                label_overlays.append(
                    render_arrow_label((r0.cx + r1.cx) / 2.0, lane_y, lbl, skin, orientation=lorient, gap=6.0)
                )
            continue

        # Case E: Cross-row transition -> orthogonal inter-row corridor
        going_down = row1 > row0
        corridor_row = row0 if going_down else row1
        lane_idx = inter_row_lane.get(corridor_row, 0)
        inter_row_lane[corridor_row] = lane_idx + 1
        row_top_bottom = grid_y0 + corridor_row * (max_h + row_gap) + max_h
        base_mid_y = row_top_bottom + row_gap / 2.0
        offset_y = (lane_idx - 0.5) * 20.0 if lane_idx > 0 else (-12.0 if going_down else 12.0)
        mid_y = max(row_top_bottom + 18.0, min(row_top_bottom + row_gap - 18.0, base_mid_y + offset_y))

        src_x = r0.cx + (14.0 if col1 > col0 else -14.0)
        dst_x = r1.cx + (-14.0 if col1 > col0 else 14.0)
        if going_down:
            pts = [(src_x, r0.bottom), (src_x, mid_y), (dst_x, mid_y), (dst_x, r1.y - 1.5)]
            lorient = "above"
        else:
            pts = [(src_x, r0.y), (src_x, mid_y), (dst_x, mid_y), (dst_x, r1.bottom + 1.5)]
            lorient = "below"
        d = orthogonal_path_d(pts, radius=8.0)
        body_parts.append(
            f'<path d="{d}" stroke="{color}" stroke-width="1.35" fill="none" stroke-linejoin="round"'
            f'{dash_attr} marker-end="{marker_end}"/>'
        )
        if lbl:
            label_overlays.append(
                render_arrow_label((src_x + dst_x) / 2.0, mid_y, lbl, skin, orientation=lorient, gap=6.0)
            )

    # 3. Draw state boxes on top of strokes (opaque paper masks prevent bleed-through)
    for s in states:
        sid = str(s["id"])
        body_parts.append(_render_state_box(rects[sid], s, skin))

    # 4. Draw masked transition labels last so no line ever obscures a guard expression
    body_parts.extend(label_overlays)

    # 5. Legend + footnote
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
        diagram_type="state_machine",
    )
    return svg, warnings


# ---------------------------------------------------------------------------
# Template 10: ablation_table
# ---------------------------------------------------------------------------

_NUM_PREFIX_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)")


def _parse_cell_spec(raw: Any, precision: int | None) -> tuple[str, float | None, str | None, bool | None]:
    """Return `(display_text, numeric_mean, explicit_delta, explicit_best)`."""
    if raw is None:
        return "—", None, None, None
    if isinstance(raw, dict):
        val = raw.get("value")
        std = raw.get("std")
        delta = str(raw["delta"]).strip() if raw.get("delta") is not None else None
        explicit_best = raw.get("best")
        num = float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else None
        if num is not None:
            fmt_val = f"{num:.{precision}f}" if precision is not None else f"{num:g}"
            if std is not None:
                std_num = float(std)
                fmt_std = f"{std_num:.{precision}f}" if precision is not None else f"{std_num:g}"
                disp = f"{fmt_val} ± {fmt_std}"
            else:
                disp = fmt_val
        else:
            disp = str(val if val is not None else "—")
            m = _NUM_PREFIX_RE.match(disp)
            num = float(m.group(1)) if m else None
        return disp, num, delta, (bool(explicit_best) if explicit_best is not None else None)

    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        num = float(raw)
        disp = f"{num:.{precision}f}" if precision is not None else f"{num:g}"
        return disp, num, None, None

    disp = str(raw).strip() or "—"
    m = _NUM_PREFIX_RE.match(disp)
    num = float(m.group(1)) if m else None
    return disp, num, None, None


def _render_check_mark(cx: float, cy: float, active: bool, color: str, muted: str) -> str:
    if active:
        return (
            f'<path d="M {cx - 4.5:.1f} {cy + 0.5:.1f} L {cx - 1.2:.1f} {cy + 3.8:.1f} '
            f'L {cx + 5.0:.1f} {cy - 3.6:.1f}" stroke="{color}" stroke-width="1.7" '
            f'stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        )
    return (
        f'<line x1="{cx - 4.0:.1f}" y1="{cy:.1f}" x2="{cx + 4.0:.1f}" y2="{cy:.1f}" '
        f'stroke="{muted}" stroke-width="1.2" opacity="0.55"/>'
    )


def _render_ablation_table(spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    warnings: list[str] = []
    title = str(spec["title"])
    subtitle = str(spec.get("subtitle", ""))
    slug = sanitize_slug(str(spec.get("slug") or title))
    desc = str(spec.get("desc") or f"Booktabs statistical comparison and ablation table for {title}.")
    method_header = str(spec.get("method_header") or "Method / Variant")
    footnote = str(spec.get("footnote") or "")

    components: list[str] = [str(c) for c in (spec.get("components") or [])]
    rows: list[dict[str, Any]] = list(spec.get("rows") or [])
    if not rows:
        raise ValueError("ablation_table spec requires a non-empty 'rows' list.")

    # Normalize metrics & grouped headers
    flat_metrics: list[dict[str, Any]] = []
    group_spans: list[tuple[str, int, int]] = []  # (group_name, start_col_idx, end_col_idx_exclusive)

    raw_groups = list(spec.get("metric_groups") or [])
    if raw_groups:
        cursor = 0
        for grp in raw_groups:
            gname = str(grp.get("name") or "")
            gmetrics = list(grp.get("metrics") or [])
            if not gmetrics:
                continue
            start_i = cursor
            for m in gmetrics:
                flat_metrics.append(dict(m))
                cursor += 1
            group_spans.append((gname, start_i, cursor))
    else:
        for m in list(spec.get("metrics") or []):
            flat_metrics.append(dict(m))
        # Derive contiguous group spans if metrics carry optional "group" key
        if any(m.get("group") for m in flat_metrics):
            i = 0
            while i < len(flat_metrics):
                gname = str(flat_metrics[i].get("group") or "")
                j = i + 1
                while j < len(flat_metrics) and str(flat_metrics[j].get("group") or "") == gname:
                    j += 1
                if gname:
                    group_spans.append((gname, i, j))
                i = j

    if not flat_metrics:
        raise ValueError("ablation_table spec requires 'metric_groups' or 'metrics'.")

    focal_count = sum(1 for r in rows if r.get("focal"))
    _check_focal_budget(focal_count, warnings)

    highlight_best = bool(spec.get("highlight_best", True))
    underline_second = bool(spec.get("underline_second", True))
    baseline_idx = next((i for i, r in enumerate(rows) if r.get("baseline")), None)
    show_deltas = bool(spec.get("show_deltas", baseline_idx is not None))

    # Parse all cells into structured matrix
    parsed_cells: list[list[tuple[str, float | None, str | None, bool | None]]] = []
    for row in rows:
        raw_vals = row.get("values")
        row_cells: list[tuple[str, float | None, str | None, bool | None]] = []
        for mi, m in enumerate(flat_metrics):
            key = str(m.get("key") or m.get("label") or mi)
            prec = int(m["precision"]) if m.get("precision") is not None else None
            if isinstance(raw_vals, dict):
                cell_raw = raw_vals.get(key)
            elif isinstance(raw_vals, list) and mi < len(raw_vals):
                cell_raw = raw_vals[mi]
            else:
                cell_raw = None
            row_cells.append(_parse_cell_spec(cell_raw, prec))
        parsed_cells.append(row_cells)

    # Identify best & second-best per metric column
    best_rows: list[set[int]] = [set() for _ in flat_metrics]
    second_rows: list[set[int]] = [set() for _ in flat_metrics]

    for mi, m in enumerate(flat_metrics):
        higher_better = bool(m.get("higher_is_better", str(m.get("direction", "max")).lower() != "min"))
        explicit_bests = {ri for ri in range(len(rows)) if parsed_cells[ri][mi][3] is True}
        numeric_vals = [
            (ri, parsed_cells[ri][mi][1])
            for ri in range(len(rows))
            if parsed_cells[ri][mi][1] is not None and math.isfinite(float(parsed_cells[ri][mi][1]))
        ]
        if explicit_bests:
            best_rows[mi] = explicit_bests
        elif highlight_best and numeric_vals:
            sorted_unique = sorted({float(v) for _, v in numeric_vals}, reverse=higher_better)
            best_val = sorted_unique[0]
            best_rows[mi] = {ri for ri, v in numeric_vals if abs(float(v) - best_val) < 1e-9}
            if underline_second and len(sorted_unique) >= 2:
                sec_val = sorted_unique[1]
                second_rows[mi] = {ri for ri, v in numeric_vals if abs(float(v) - sec_val) < 1e-9}

    # Resolve delta badges (explicit per-cell delta OR auto-computed on focal row vs baseline row)
    cell_deltas: list[list[tuple[str, bool] | None]] = [[None] * len(flat_metrics) for _ in rows]
    for ri, row in enumerate(rows):
        for mi, m in enumerate(flat_metrics):
            higher_better = bool(m.get("higher_is_better", str(m.get("direction", "max")).lower() != "min"))
            prec = int(m["precision"]) if m.get("precision") is not None else 1
            _, num, exp_delta, _ = parsed_cells[ri][mi]
            if exp_delta:
                # Positive sign is good when higher_is_better, negative sign good when lower_is_better
                is_pos_num = exp_delta.startswith("+")
                is_neg_num = exp_delta.startswith("-")
                is_improved = (is_pos_num and higher_better) or (is_neg_num and not higher_better)
                cell_deltas[ri][mi] = (exp_delta, is_improved)
            elif (
                show_deltas
                and baseline_idx is not None
                and row.get("focal")
                and ri != baseline_idx
                and num is not None
                and parsed_cells[baseline_idx][mi][1] is not None
            ):
                base_num = float(parsed_cells[baseline_idx][mi][1])
                diff = num - base_num
                if abs(diff) >= 10 ** (-prec - 1):
                    sign = "+" if diff > 0 else ""
                    txt = f"{sign}{diff:.{prec}f}"
                    is_improved = (diff > 0 and higher_better) or (diff < 0 and not higher_better)
                    cell_deltas[ri][mi] = (txt, is_improved)

    # Compute column widths dynamically from real text budgets
    margin_x = 36
    method_texts = [method_header] + [str(r.get("name", "")) for r in rows]
    method_col_w = max(176, min(300, snap4(max(estimate_text_width(t, 12.5) for t in method_texts) + 32)))

    comp_ws: list[int] = []
    for cname in components:
        cc = contains_cjk(cname)
        cw = estimate_text_width(cname, 12.0 if cc else 9.5, is_mono=not cc) + 18.0
        comp_ws.append(max(52, min(104, snap4(cw))))

    metric_ws: list[int] = []
    for mi, m in enumerate(flat_metrics):
        lbl = str(m.get("label") or m.get("key") or f"M{mi + 1}")
        higher_better = bool(m.get("higher_is_better", str(m.get("direction", "max")).lower() != "min"))
        hdr_lbl = f"{lbl} {'↑' if higher_better else '↓'}"
        hc = contains_cjk(hdr_lbl)
        req_w = estimate_text_width(hdr_lbl, 12.0 if hc else 10.5, is_mono=not hc) + 22.0
        for ri in range(len(rows)):
            disp, _, _, _ = parsed_cells[ri][mi]
            val_w = estimate_text_width(disp, 11.5, is_mono=True)
            delta_info = cell_deltas[ri][mi]
            if delta_info:
                d_w = estimate_text_width(delta_info[0], 9.0, is_mono=True) + 16.0
                req_w = max(req_w, val_w + d_w + 26.0)
            else:
                req_w = max(req_w, val_w + 24.0)
        metric_ws.append(max(92, min(220, snap4(req_w))))

    # Ensure each group span is at least wide enough for its group title
    for gname, s_i, e_i in group_spans:
        gc = contains_cjk(gname)
        g_req = estimate_text_width(gname, 12.0 if gc else 10.5, is_mono=not gc) + 24.0
        span_w = sum(metric_ws[s_i:e_i])
        if g_req > span_w:
            extra_per = snap4((g_req - span_w) / max(1, e_i - s_i))
            for k in range(s_i, e_i):
                metric_ws[k] += extra_per

    table_w = method_col_w + sum(comp_ws) + sum(metric_ws)
    view_w = snap4(max(780, table_w + margin_x * 2))
    slack = view_w - margin_x * 2 - table_w
    if slack > 0:
        method_col_w += slack // 2
        per_m = (slack - slack // 2) // len(metric_ws)
        metric_ws = [w + per_m for w in metric_ws]
        metric_ws[-1] += (view_w - margin_x * 2 - method_col_w - sum(comp_ws) - sum(metric_ws))

    # Build row schedule including optional group section banners
    has_group_hdr = bool(group_spans)
    hdr_top = 88 if subtitle else 68
    grp_hdr_h = 30 if has_group_hdr else 0
    sub_hdr_h = 36
    header_total_h = grp_hdr_h + sub_hdr_h

    row_entries: list[tuple[str, Any]] = []  # ("section", str) | ("data", int)
    last_sec: str | None = None
    for ri, r in enumerate(rows):
        sec = str(r.get("group") or "").strip() or None
        if sec and sec != last_sec:
            row_entries.append(("section", sec))
            last_sec = sec
        row_entries.append(("data", ri))

    sec_h = 28
    row_h = 38
    body_h = sum(sec_h if kind == "section" else row_h for kind, _ in row_entries)
    table_bottom = hdr_top + header_total_h + body_h

    if not footnote:
        notes_auto: list[str] = []
        if highlight_best:
            notes_auto.append("Bold: best per metric")
        if underline_second:
            notes_auto.append("Underline: second-best")
        if show_deltas and baseline_idx is not None:
            notes_auto.append(f"Badges: Δ vs {rows[baseline_idx].get('name', 'baseline')}")
        footnote = " · ".join(notes_auto)

    fn_xml, fn_bottom = _render_footnote(view_w, table_bottom + 14, footnote, skin, margin_x=margin_x)
    view_h = snap4(fn_bottom + 20)

    # Column X coordinates
    table_end_x = margin_x + method_col_w + sum(comp_ws) + sum(metric_ws)
    comp_xs: list[int] = []
    cx = margin_x + method_col_w
    for cw in comp_ws:
        comp_xs.append(cx)
        cx += cw
    metric_xs: list[int] = []
    for mw in metric_ws:
        metric_xs.append(cx)
        cx += mw

    body_parts: list[str] = [_render_header(view_w, title, subtitle, skin, eyebrow="ABLATION TABLE")]

    # 1. Booktabs heavy top rule & mid rule
    body_parts.append(
        f'<line x1="{margin_x}" y1="{hdr_top}" x2="{table_end_x}" y2="{hdr_top}" stroke="{skin.ink}" stroke-width="1.6"/>'
    )
    body_parts.append(
        f'<line x1="{margin_x}" y1="{hdr_top + header_total_h}" x2="{table_end_x}" y2="{hdr_top + header_total_h}" '
        f'stroke="{skin.ink}" stroke-width="1.1"/>'
    )

    # 2. Group header row + trimmed cmidrules
    if has_group_hdr:
        if components:
            comp_span_x0 = comp_xs[0]
            comp_span_x1 = comp_xs[-1] + comp_ws[-1]
            body_parts.append(
                f'<text x="{(comp_span_x0 + comp_span_x1) / 2.0:.1f}" y="{hdr_top + 20:.1f}" fill="{skin.muted}" '
                f'font-size="10.0" font-weight="600" font-family="{xml_esc(FONT_MONO)}" letter-spacing="0.8" '
                f'text-anchor="middle">COMPONENTS</text>'
            )
            body_parts.append(
                f'<line x1="{comp_span_x0 + 6}" y1="{hdr_top + grp_hdr_h}" x2="{comp_span_x1 - 6}" '
                f'y2="{hdr_top + grp_hdr_h}" stroke="{skin.rule_solid}" stroke-width="0.9"/>'
            )
        for gname, s_i, e_i in group_spans:
            gx0 = metric_xs[s_i]
            gx1 = metric_xs[e_i - 1] + metric_ws[e_i - 1]
            gc = contains_cjk(gname)
            g_ls = "" if gc else ' letter-spacing="0.6"'
            body_parts.append(
                f'<text x="{(gx0 + gx1) / 2.0:.1f}" y="{hdr_top + 20:.1f}" fill="{skin.ink}" '
                f'font-size="{12.0 if gc else 10.5}" font-weight="600" '
                f'font-family="{xml_esc(FONT_SANS if gc else FONT_MONO)}"{g_ls} text-anchor="middle">'
                f"{xml_esc(gname)}</text>"
            )
            body_parts.append(
                f'<line x1="{gx0 + 6}" y1="{hdr_top + grp_hdr_h}" x2="{gx1 - 6}" y2="{hdr_top + grp_hdr_h}" '
                f'stroke="{skin.rule_solid}" stroke-width="0.9"/>'
            )

    # 3. Metric & component sub-header row
    sub_y_mid = hdr_top + grp_hdr_h + sub_hdr_h * 0.62
    mh_cjk = contains_cjk(method_header)
    mh_ls = "" if mh_cjk else ' letter-spacing="0.8"'
    body_parts.append(
        f'<text x="{margin_x + 12}" y="{hdr_top + header_total_h * 0.60:.1f}" fill="{skin.muted}" '
        f'font-size="{12.0 if mh_cjk else 10.0}" font-weight="600" '
        f'font-family="{xml_esc(FONT_SANS if mh_cjk else FONT_MONO)}"{mh_ls}>'
        f"{xml_esc(method_header if mh_cjk else method_header.upper())}</text>"
    )
    for x0, cw, cname in zip(comp_xs, comp_ws, components, strict=True):
        cc = contains_cjk(cname)
        body_parts.append(
            f'<text x="{x0 + cw / 2.0:.1f}" y="{sub_y_mid:.1f}" fill="{skin.muted}" '
            f'font-size="{12.0 if cc else 9.5}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS if cc else FONT_MONO)}" text-anchor="middle">'
            f"{xml_esc(cname)}</text>"
        )
    for x0, mw, m in zip(metric_xs, metric_ws, flat_metrics, strict=True):
        lbl = str(m.get("label") or m.get("key") or "")
        higher_better = bool(m.get("higher_is_better", str(m.get("direction", "max")).lower() != "min"))
        arrow = "↑" if higher_better else "↓"
        hdr_txt = f"{lbl} {arrow}"
        hc = contains_cjk(hdr_txt)
        body_parts.append(
            f'<text x="{x0 + mw / 2.0:.1f}" y="{sub_y_mid:.1f}" fill="{skin.ink}" '
            f'font-size="{12.0 if hc else 10.5}" font-weight="600" '
            f'font-family="{xml_esc(FONT_SANS if hc else FONT_MONO)}" text-anchor="middle">'
            f"{xml_esc(hdr_txt)}</text>"
        )

    # 4. Data & section rows
    y_cur = hdr_top + header_total_h
    for entry_idx, (kind, payload) in enumerate(row_entries):
        if kind == "section":
            sec_title = str(payload)
            if entry_idx > 0:
                body_parts.append(
                    f'<line x1="{margin_x}" y1="{y_cur}" x2="{table_end_x}" y2="{y_cur}" '
                    f'stroke="{skin.rule_solid}" stroke-width="0.9"/>'
                )
            body_parts.append(
                f'<rect x="{margin_x}" y="{y_cur}" width="{table_end_x - margin_x}" height="{sec_h}" '
                f'fill="{skin.paper_2}" fill-opacity="0.72"/>'
            )
            sc = contains_cjk(sec_title)
            s_ls = "" if sc else ' letter-spacing="0.9"'
            body_parts.append(
                f'<text x="{margin_x + 12}" y="{y_cur + sec_h * 0.68:.1f}" fill="{skin.muted}" '
                f'font-size="{12.0 if sc else 9.5}" font-weight="600" '
                f'font-family="{xml_esc(FONT_SANS if sc else FONT_MONO)}"{s_ls}>'
                f"{xml_esc(sec_title if sc else sec_title.upper())}</text>"
            )
            y_cur += sec_h
            continue

        ri = int(payload)
        row = rows[ri]
        is_focal = bool(row.get("focal"))
        ry_mid = y_cur + row_h / 2.0

        if is_focal:
            body_parts.append(
                f'<rect x="{margin_x}" y="{y_cur}" width="{table_end_x - margin_x}" height="{row_h}" '
                f'fill="{skin.accent_tint}"/>'
            )
            body_parts.append(
                f'<rect x="{margin_x}" y="{y_cur}" width="3.5" height="{row_h}" fill="{skin.accent}"/>'
            )

        # Method name
        rname = str(row.get("name", f"Row {ri + 1}"))
        r_fg = skin.accent if is_focal else skin.ink
        r_fw = "600" if is_focal else "500"
        body_parts.append(
            f'<text x="{margin_x + 12}" y="{ry_mid + 4.2:.1f}" fill="{r_fg}" font-size="12.5" '
            f'font-weight="{r_fw}" font-family="{xml_esc(FONT_SANS)}">{xml_esc(rname)}</text>'
        )

        # Component checkboxes
        row_comps = list(row.get("components") or [])
        for ci, (x0, cw) in enumerate(zip(comp_xs, comp_ws, strict=True)):
            active = bool(row_comps[ci]) if ci < len(row_comps) else False
            body_parts.append(
                _render_check_mark(x0 + cw / 2.0, ry_mid, active, skin.accent if is_focal else skin.ink, skin.muted)
            )

        # Metric values + bold best / underline 2nd / delta badges
        for mi, (x0, mw) in enumerate(zip(metric_xs, metric_ws, strict=True)):
            disp, _, _, _ = parsed_cells[ri][mi]
            is_best = ri in best_rows[mi]
            is_second = (ri in second_rows[mi]) and not is_best
            delta_info = cell_deltas[ri][mi]

            val_fs = 11.5
            val_w = estimate_text_width(disp, val_fs, is_mono=True)
            cell_fg = skin.accent if (is_best and is_focal) else (skin.ink if is_best else skin.soft)
            if is_focal and not is_best:
                cell_fg = skin.ink
            val_fw = "700" if is_best else ("500" if is_focal else "400")

            if delta_info:
                d_txt, is_imp = delta_info
                d_fs = 9.0
                d_tw = estimate_text_width(d_txt, d_fs, is_mono=True)
                pill_w = snap4(d_tw + 10.0)
                pill_h = 16.0
                gap_px = 6.0
                group_w = val_w + gap_px + pill_w
                gx_start = x0 + (mw - group_w) / 2.0
                val_cx = gx_start + val_w / 2.0
                pill_x = gx_start + val_w + gap_px
                pill_y = ry_mid - pill_h / 2.0
                pill_bg = skin.accent_tint if (is_imp and not is_focal) else (skin.surface if is_imp else skin.paper_2)
                pill_stroke = skin.accent if is_imp else skin.rule_solid
                pill_fg = skin.accent if is_imp else skin.muted

                body_parts.append(
                    f'<text x="{val_cx:.1f}" y="{ry_mid + 4.0:.1f}" fill="{cell_fg}" font-size="{val_fs:.1f}" '
                    f'font-weight="{val_fw}" font-family="{xml_esc(FONT_MONO)}" text-anchor="middle">'
                    f"{xml_esc(disp)}</text>"
                )
                if is_second:
                    body_parts.append(
                        f'<line x1="{val_cx - val_w / 2.0:.1f}" y1="{ry_mid + 6.5:.1f}" '
                        f'x2="{val_cx + val_w / 2.0:.1f}" y2="{ry_mid + 6.5:.1f}" '
                        f'stroke="{cell_fg}" stroke-width="0.9"/>'
                    )
                body_parts.append(
                    f'<rect x="{pill_x:.1f}" y="{pill_y:.1f}" width="{pill_w}" height="{pill_h:.1f}" rx="3" '
                    f'fill="{pill_bg}" stroke="{pill_stroke}" stroke-width="0.8"/>'
                )
                body_parts.append(
                    f'<text x="{pill_x + pill_w / 2.0:.1f}" y="{ry_mid + 3.2:.1f}" fill="{pill_fg}" '
                    f'font-size="{d_fs:.1f}" font-weight="600" font-family="{xml_esc(FONT_MONO)}" '
                    f'text-anchor="middle">{xml_esc(d_txt)}</text>'
                )
            else:
                val_cx = x0 + mw / 2.0
                body_parts.append(
                    f'<text x="{val_cx:.1f}" y="{ry_mid + 4.0:.1f}" fill="{cell_fg}" font-size="{val_fs:.1f}" '
                    f'font-weight="{val_fw}" font-family="{xml_esc(FONT_MONO)}" text-anchor="middle">'
                    f"{xml_esc(disp)}</text>"
                )
                if is_second:
                    body_parts.append(
                        f'<line x1="{val_cx - val_w / 2.0:.1f}" y1="{ry_mid + 6.5:.1f}" '
                        f'x2="{val_cx + val_w / 2.0:.1f}" y2="{ry_mid + 6.5:.1f}" '
                        f'stroke="{cell_fg}" stroke-width="0.9"/>'
                    )

        y_cur += row_h
        is_last = entry_idx == len(row_entries) - 1
        if not is_last:
            next_is_section = row_entries[entry_idx + 1][0] == "section"
            if not next_is_section:
                body_parts.append(
                    f'<line x1="{margin_x}" y1="{y_cur}" x2="{table_end_x}" y2="{y_cur}" '
                    f'stroke="{skin.rule}" stroke-width="0.8"/>'
                )

    # 5. Heavy booktabs bottom rule + footnote
    body_parts.append(
        f'<line x1="{margin_x}" y1="{table_bottom}" x2="{table_end_x}" y2="{table_bottom}" '
        f'stroke="{skin.ink}" stroke-width="1.6"/>'
    )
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
        diagram_type="ablation_table",
    )
    return svg, warnings


def render_academic_template(template_name: str, spec: dict[str, Any], skin: Skin) -> tuple[str, list[str]]:
    t = template_name.strip().lower()
    if t == "state_machine":
        return _render_state_machine(spec, skin)
    if t == "ablation_table":
        return _render_ablation_table(spec, skin)
    raise ValueError(f"Unknown academic template '{template_name}'.")
