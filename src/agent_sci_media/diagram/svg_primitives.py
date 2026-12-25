"""Accessible SVG primitives, orthogonal connectors, and geometry verification."""

from __future__ import annotations

import html
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

from agent_sci_media.diagram.themes import (
    FONT_MONO,
    FONT_SANS,
    Skin,
    contains_cjk,
    estimate_text_width,
    snap4,
)


def xml_esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def sanitize_slug(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip().lower()).strip("-")
    if not slug:
        return "fig"
    if slug[0].isdigit():
        slug = f"f-{slug}"
    return slug


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float
    label: str = ""

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def overlaps(self, other: Rect, *, pad: float = 0.0) -> bool:
        return (
            self.x < other.right - pad
            and self.right > other.x + pad
            and self.y < other.bottom - pad
            and self.bottom > other.y + pad
        )


def fan_positions(start: float, length: float, count: int) -> list[float]:
    """Spread N attach points evenly along an edge: offset = L * k / (N + 1)."""
    if count <= 0:
        return []
    return [start + length * (k + 1) / (count + 1) for k in range(count)]


def orthogonal_path_d(points: list[tuple[float, float]], radius: float = 8.0) -> str:
    """Build an SVG path through orthogonal waypoints with rounded quarter-arc corners."""
    if len(points) < 2:
        raise ValueError("orthogonal_path_d requires at least 2 points")

    # Drop consecutive duplicate or collinear intermediate points
    cleaned: list[tuple[float, float]] = [points[0]]
    for pt in points[1:]:
        if abs(pt[0] - cleaned[-1][0]) > 1e-6 or abs(pt[1] - cleaned[-1][1]) > 1e-6:
            cleaned.append(pt)
    if len(cleaned) < 2:
        x, y = cleaned[0]
        return f"M {x:.1f} {y:.1f}"

    simplified: list[tuple[float, float]] = [cleaned[0]]
    for i in range(1, len(cleaned) - 1):
        p0, p1, p2 = simplified[-1], cleaned[i], cleaned[i + 1]
        same_x = abs(p0[0] - p1[0]) < 1e-6 and abs(p1[0] - p2[0]) < 1e-6
        same_y = abs(p0[1] - p1[1]) < 1e-6 and abs(p1[1] - p2[1]) < 1e-6
        if not (same_x or same_y):
            simplified.append(p1)
    simplified.append(cleaned[-1])

    if len(simplified) == 2:
        x0, y0 = simplified[0]
        x1, y1 = simplified[1]
        return f"M {x0:.1f} {y0:.1f} L {x1:.1f} {y1:.1f}"

    cmds = [f"M {simplified[0][0]:.1f} {simplified[0][1]:.1f}"]
    for i in range(1, len(simplified) - 1):
        p_prev, p_curr, p_next = simplified[i - 1], simplified[i], simplified[i + 1]
        v1x, v1y = p_curr[0] - p_prev[0], p_curr[1] - p_prev[1]
        v2x, v2y = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
        len1 = math.hypot(v1x, v1y)
        len2 = math.hypot(v2x, v2y)
        r = min(radius, len1 * 0.45, len2 * 0.45)
        if r < 1.0:
            cmds.append(f"L {p_curr[0]:.1f} {p_curr[1]:.1f}")
            continue
        u1x, u1y = v1x / len1, v1y / len1
        u2x, u2y = v2x / len2, v2y / len2
        start_arc = (p_curr[0] - u1x * r, p_curr[1] - u1y * r)
        end_arc = (p_curr[0] + u2x * r, p_curr[1] + u2y * r)
        cmds.append(f"L {start_arc[0]:.1f} {start_arc[1]:.1f}")
        cmds.append(f"Q {p_curr[0]:.1f} {p_curr[1]:.1f} {end_arc[0]:.1f} {end_arc[1]:.1f}")
    cmds.append(f"L {simplified[-1][0]:.1f} {simplified[-1][1]:.1f}")
    return " ".join(cmds)


def render_defs(slug: str, skin: Skin, *, extra_css: str = "", extra_defs: str = "") -> str:
    """Emit standard accessible marker defs (all three roles) prefixed with diagram slug."""
    style_tag = f"<style>{extra_css}</style>" if extra_css else ""
    return (
        f"<defs>{style_tag}"
        f'<marker id="{slug}-arrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
        f'<polygon points="0 0, 8 3, 0 6" fill="{skin.muted}"/></marker>'
        f'<marker id="{slug}-arrow-accent" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
        f'<polygon points="0 0, 8 3, 0 6" fill="{skin.accent}"/></marker>'
        f'<marker id="{slug}-arrow-link" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
        f'<polygon points="0 0, 8 3, 0 6" fill="{skin.link}"/></marker>'
        f'<marker id="{slug}-arrow-start" markerWidth="8" markerHeight="6" refX="1" refY="3" orient="auto">'
        f'<polygon points="8 0, 0 3, 8 6" fill="{skin.muted}"/></marker>'
        f'<marker id="{slug}-arrow-accent-start" markerWidth="8" markerHeight="6" refX="1" refY="3" orient="auto">'
        f'<polygon points="8 0, 0 3, 8 6" fill="{skin.accent}"/></marker>'
        f'<marker id="{slug}-arrow-link-start" markerWidth="8" markerHeight="6" refX="1" refY="3" orient="auto">'
        f'<polygon points="8 0, 0 3, 8 6" fill="{skin.link}"/></marker>'
        f"{extra_defs}"
        f"</defs>"
    )


def render_arrow_label(
    x: float,
    y: float,
    text: str,
    skin: Skin,
    *,
    orientation: str = "above",  # "above" | "below" | "right" | "left"
    gap: float = 8.0,
) -> str:
    """Render an opaque-masked arrow label with mandatory 6-10px stroke gap."""
    if not text.strip():
        return ""
    is_cjk = contains_cjk(text)
    if is_cjk:
        font_size = 12.0
        font_family = FONT_SANS
        weight = "500"
        tracking = 0.0
        display = text.strip()
        box_h = 20
        pad_x = 8
        tw = estimate_text_width(display, font_size, is_mono=False)
    else:
        font_size = 9.5
        font_family = FONT_MONO
        weight = "500"
        tracking = 0.4
        display = text.strip().upper()
        box_h = 16
        pad_x = 6
        tw = estimate_text_width(display, font_size, is_mono=True, letter_spacing=tracking)

    box_w = snap4(tw + pad_x * 2)
    if orientation == "above":
        rx = x - box_w / 2.0
        ry = y - gap - box_h
    elif orientation == "below":
        rx = x - box_w / 2.0
        ry = y + gap
    elif orientation == "right":
        rx = x + gap
        ry = y - box_h / 2.0
    elif orientation == "left":
        rx = x - gap - box_w
        ry = y - box_h / 2.0
    else:
        rx = x - box_w / 2.0
        ry = y - gap - box_h

    cx = rx + box_w / 2.0
    ty = ry + box_h * 0.72 if is_cjk else ry + box_h * 0.74
    ls_attr = f' letter-spacing="{tracking}"' if tracking > 0 else ""
    return (
        f'<g class="arrow-label">'
        f'<rect x="{rx:.1f}" y="{ry:.1f}" width="{box_w}" height="{box_h}" rx="2" fill="{skin.paper}"/>'
        f'<text x="{cx:.1f}" y="{ty:.1f}" fill="{skin.soft}" font-size="{font_size:.1f}" '
        f'font-weight="{weight}" font-family="{xml_esc(font_family)}" text-anchor="middle"{ls_attr}>'
        f"{xml_esc(display)}</text></g>"
    )


def render_connector(
    points: list[tuple[float, float]],
    slug: str,
    skin: Skin,
    *,
    role: str = "default",  # "default" | "accent" | "link"
    dashed: bool = False,
    bidirectional: bool = False,
    label: str = "",
    label_pos: tuple[float, float] | None = None,
    label_orientation: str = "above",
    stroke_width: float = 1.25,
) -> str:
    """Draw an orthogonal rounded connector (straight line if collinear, else elbow path)."""
    if role == "accent":
        color = skin.accent
        marker_end = f"url(#{slug}-arrow-accent)"
        marker_start = f"url(#{slug}-arrow-accent-start)"
    elif role == "link":
        color = skin.link
        marker_end = f"url(#{slug}-arrow-link)"
        marker_start = f"url(#{slug}-arrow-link-start)"
    else:
        color = skin.muted
        marker_end = f"url(#{slug}-arrow)"
        marker_start = f"url(#{slug}-arrow-start)"

    dash_attr = ' stroke-dasharray="5,4"' if dashed else ""
    start_attr = f' marker-start="{marker_start}"' if bidirectional else ""
    d_attr = orthogonal_path_d(points, radius=8.0)

    if len(points) == 2 and (abs(points[0][0] - points[1][0]) < 1e-6 or abs(points[0][1] - points[1][1]) < 1e-6):
        x0, y0 = points[0]
        x1, y1 = points[1]
        geom = (
            f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
            f'stroke="{color}" stroke-width="{stroke_width}" fill="none"{dash_attr}'
            f'{start_attr} marker-end="{marker_end}"/>'
        )
    else:
        geom = (
            f'<path d="{d_attr}" stroke="{color}" stroke-width="{stroke_width}" '
            f'fill="none" stroke-linejoin="round"{dash_attr}{start_attr} marker-end="{marker_end}"/>'
        )

    if label:
        if label_pos is None:
            mx = (points[0][0] + points[-1][0]) / 2.0
            my = (points[0][1] + points[-1][1]) / 2.0
        else:
            mx, my = label_pos
        return geom + render_arrow_label(mx, my, label, skin, orientation=label_orientation)
    return geom


def wrap_lines(text: str, max_px: float, font_size: float, *, is_mono: bool = False) -> list[str]:
    """Simple deterministic line wrapper supporting both Latin words and CJK strings."""
    if not text:
        return []
    raw_lines = str(text).split("\n")
    out: list[str] = []
    for para in raw_lines:
        if not para.strip():
            continue
        if estimate_text_width(para, font_size, is_mono=is_mono) <= max_px:
            out.append(para)
            continue
        if contains_cjk(para):
            buf = ""
            for ch in para:
                if buf and estimate_text_width(buf + ch, font_size, is_mono=is_mono) > max_px:
                    out.append(buf)
                    buf = ch
                else:
                    buf += ch
            if buf:
                out.append(buf)
        else:
            words = para.split(" ")
            buf = ""
            for w in words:
                cand = f"{buf} {w}".strip()
                if buf and estimate_text_width(cand, font_size, is_mono=is_mono) > max_px:
                    out.append(buf)
                    buf = w
                else:
                    buf = cand
            if buf:
                out.append(buf)
    return out


def render_node_box(
    rect: Rect,
    title: str,
    skin: Skin,
    *,
    subtitle: str = "",
    tag: str = "",
    treatment: str = "backend",  # "focal"|"backend"|"store"|"external"|"input"|"optional"|"security"
    radius: int = 6,
) -> str:
    """Render an editorial node box: opaque paper mask, styled rect, optional tag, title, subtitle."""
    if treatment == "focal":
        fill, stroke, sw, dash = skin.accent_tint, skin.accent, 1.4, ""
        tag_stroke = skin.accent
    elif treatment == "external":
        fill, stroke, sw, dash = skin.paper_2, skin.rule_solid, 1.0, ""
        tag_stroke = skin.muted
    elif treatment == "store":
        fill, stroke, sw, dash = skin.paper_2, skin.muted, 1.0, ""
        tag_stroke = skin.muted
    elif treatment == "input":
        fill, stroke, sw, dash = skin.surface, skin.soft, 1.0, ""
        tag_stroke = skin.soft
    elif treatment == "optional":
        fill, stroke, sw, dash = skin.paper, skin.rule_solid, 1.0, ' stroke-dasharray="4,3"'
        tag_stroke = skin.soft
    elif treatment == "security":
        fill, stroke, sw, dash = skin.accent_tint, skin.accent, 1.0, ' stroke-dasharray="4,4"'
        tag_stroke = skin.accent
    else:  # backend / default
        fill, stroke, sw, dash = skin.surface, skin.ink, 1.1, ""
        tag_stroke = skin.muted

    parts = [
        f'<g class="node-box" data-node-label="{xml_esc(title)}">',
        # Opaque paper mask prevents connector bleed-through
        f'<rect x="{rect.x:.1f}" y="{rect.y:.1f}" width="{rect.w:.1f}" height="{rect.h:.1f}" rx="{radius}" fill="{skin.paper}"/>',
        f'<rect x="{rect.x:.1f}" y="{rect.y:.1f}" width="{rect.w:.1f}" height="{rect.h:.1f}" rx="{radius}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash}/>',
    ]

    top_offset = 0.0
    if tag:
        tag_is_cjk = contains_cjk(tag)
        tag_fs = 12.0 if tag_is_cjk else 8.5
        tag_font = FONT_SANS if tag_is_cjk else FONT_MONO
        tag_disp = tag if tag_is_cjk else tag.upper()
        tw = estimate_text_width(tag_disp, tag_fs, is_mono=not tag_is_cjk, letter_spacing=0.0 if tag_is_cjk else 0.45)
        tag_w = max(32, snap4(tw + 12))
        tag_h = 18 if tag_is_cjk else 15
        tx, ty = rect.x + 10, rect.y + 8
        parts.append(
            f'<rect x="{tx:.1f}" y="{ty:.1f}" width="{tag_w}" height="{tag_h}" rx="2" '
            f'fill="none" stroke="{tag_stroke}" stroke-width="0.8" stroke-opacity="0.7"/>'
        )
        tag_ls = "" if tag_is_cjk else ' letter-spacing="0.45"'
        parts.append(
            f'<text x="{tx + tag_w / 2:.1f}" y="{ty + tag_h * 0.74:.1f}" fill="{tag_stroke}" '
            f'font-size="{tag_fs:.1f}" font-family="{xml_esc(tag_font)}" font-weight="500" '
            f'text-anchor="middle"{tag_ls}>{xml_esc(tag_disp)}</text>'
        )
        top_offset = tag_h + 4

    inner_w = max(48.0, rect.w - 20.0)
    title_fs = 13.0 if contains_cjk(title) else 12.5
    title_lines = wrap_lines(title, inner_w, title_fs, is_mono=False)

    sub_is_cjk = contains_cjk(subtitle)
    sub_fs = 12.0 if sub_is_cjk else 10.0
    sub_font = FONT_SANS if sub_is_cjk else FONT_MONO
    sub_lines = wrap_lines(subtitle, inner_w, sub_fs, is_mono=not sub_is_cjk) if subtitle else []

    title_lh = title_fs * 1.32
    sub_lh = sub_fs * 1.35
    gap_ts = 5.0 if sub_lines else 0.0
    total_h = len(title_lines) * title_lh + gap_ts + len(sub_lines) * sub_lh
    usable_top = rect.y + (top_offset + 6 if top_offset else 8)
    usable_bottom = rect.bottom - 8
    usable_h = max(total_h, usable_bottom - usable_top)
    y_cursor = usable_top + (usable_h - total_h) / 2.0 + title_fs * 0.85

    for line in title_lines:
        parts.append(
            f'<text x="{rect.cx:.1f}" y="{y_cursor:.1f}" fill="{skin.ink}" font-size="{title_fs:.1f}" '
            f'font-weight="600" font-family="{xml_esc(FONT_SANS)}" text-anchor="middle">{xml_esc(line)}</text>'
        )
        y_cursor += title_lh

    if sub_lines:
        y_cursor += gap_ts - (title_lh - sub_lh) * 0.35
        for line in sub_lines:
            parts.append(
                f'<text x="{rect.cx:.1f}" y="{y_cursor:.1f}" fill="{skin.muted}" font-size="{sub_fs:.1f}" '
                f'font-weight="400" font-family="{xml_esc(sub_font)}" text-anchor="middle">{xml_esc(line)}</text>'
            )
            y_cursor += sub_lh

    parts.append("</g>")
    return "\n".join(parts)


def render_legend(
    view_w: int,
    legend_y: float,
    items: list[tuple[str, str, str]],  # (kind: "box"|"focal"|"line"|"accent-line"|"link-line"|"dashed", color, label)
    skin: Skin,
) -> str:
    """Render a clean horizontal bottom legend bar separated by a hairline rule."""
    if not items:
        return ""
    parts = [
        f'<line x1="36" y1="{legend_y:.1f}" x2="{view_w - 36}" y2="{legend_y:.1f}" '
        f'stroke="{skin.rule}" stroke-width="1"/>',
        f'<text x="36" y="{legend_y + 24:.1f}" fill="{skin.muted}" font-size="9" '
        f'font-family="{xml_esc(FONT_MONO)}" font-weight="500" letter-spacing="1.4">LEGEND</text>',
    ]
    x = 112.0
    cy = legend_y + 21.0
    for kind, color, label in items:
        if kind in ("box", "focal"):
            fill = skin.accent_tint if kind == "focal" else skin.surface
            parts.append(
                f'<rect x="{x:.1f}" y="{cy - 6:.1f}" width="16" height="12" rx="2" '
                f'fill="{fill}" stroke="{color}" stroke-width="1.1"/>'
            )
        elif kind == "dashed":
            parts.append(
                f'<line x1="{x:.1f}" y1="{cy:.1f}" x2="{x + 20:.1f}" y2="{cy:.1f}" '
                f'stroke="{color}" stroke-width="1.4" stroke-dasharray="4,3"/>'
            )
        else:
            parts.append(
                f'<line x1="{x:.1f}" y1="{cy:.1f}" x2="{x + 20:.1f}" y2="{cy:.1f}" '
                f'stroke="{color}" stroke-width="1.5"/>'
            )
            parts.append(f'<polygon points="{x + 20:.1f},{cy - 3:.1f} {x + 26:.1f},{cy:.1f} {x + 20:.1f},{cy + 3:.1f}" fill="{color}"/>')

        is_cjk = contains_cjk(label)
        fs = 12.0 if is_cjk else 10.0
        ff = FONT_SANS if is_cjk else FONT_MONO
        tx = x + (24 if kind in ("box", "focal") else 32)
        parts.append(
            f'<text x="{tx:.1f}" y="{cy + (4.2 if is_cjk else 3.4):.1f}" fill="{skin.soft}" '
            f'font-size="{fs:.1f}" font-family="{xml_esc(ff)}">{xml_esc(label)}</text>'
        )
        lw = estimate_text_width(label, fs, is_mono=not is_cjk)
        x = tx + lw + 28
    return "\n".join(parts)


def build_accessible_svg(
    *,
    slug: str,
    title: str,
    desc: str,
    width: int,
    height: int,
    skin: Skin,
    body_xml: str,
    extra_css: str = "",
    extra_defs: str = "",
    diagram_type: str = "",
) -> str:
    """Wrap rendered body XML in a strict accessible standalone SVG root."""
    safe_slug = sanitize_slug(slug)
    dtype_attr = f' data-diagram-type="{xml_esc(diagram_type)}"' if diagram_type else ""
    return (
        f'<svg id="{safe_slug}-root" xmlns="http://www.w3.org/2000/svg" '
        f'width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'role="img" aria-labelledby="{safe_slug}-title {safe_slug}-desc"{dtype_attr}>\n'
        f'<title id="{safe_slug}-title">{xml_esc(title[:60])}</title>\n'
        f'<desc id="{safe_slug}-desc">{xml_esc(desc)}</desc>\n'
        f"{render_defs(safe_slug, skin, extra_css=extra_css, extra_defs=extra_defs)}\n"
        f'<rect width="{width}" height="{height}" fill="{skin.paper}"/>\n'
        f"{body_xml}\n"
        f"</svg>\n"
    )


def check_svg_geometry(svg_text: str) -> dict[str, Any]:
    """Verify XML validity, accessibility contract, zero diagonal lines, and node bounds."""
    issues: list[str] = []
    root = ET.fromstring(svg_text)
    ns_strip = lambda t: t.split("}", 1)[-1]  # noqa: E731

    if ns_strip(root.tag) != "svg":
        issues.append("Root element is not <svg>.")
    if root.attrib.get("role") != "img":
        issues.append("Missing role='img' on <svg>.")
    if not root.attrib.get("aria-labelledby"):
        issues.append("Missing aria-labelledby on <svg>.")

    children = list(root)
    if not children or ns_strip(children[0].tag) != "title":
        issues.append("<title> must be the first child of <svg>.")
    if not any(ns_strip(c.tag) == "desc" for c in children):
        issues.append("Missing <desc> child on <svg>.")

    vb = root.attrib.get("viewBox", "").replace(",", " ").split()
    if len(vb) != 4:
        issues.append("Missing or invalid viewBox.")
        vb_w, vb_h = 0.0, 0.0
    else:
        vb_w, vb_h = float(vb[2]), float(vb[3])

    diagonal_lines = 0
    out_of_bounds: list[str] = []
    node_rects: list[Rect] = []
    text_count = 0
    min_font_size: float | None = None
    font_warnings: list[str] = []

    for elem in root.iter():
        tag = ns_strip(elem.tag)
        if tag == "text":
            text_count += 1
            raw_fs = elem.attrib.get("font-size", "").strip()
            txt_content = "".join(elem.itertext()).strip()
            if raw_fs:
                try:
                    fs_val = float(raw_fs.replace("px", ""))
                    if min_font_size is None or fs_val < min_font_size:
                        min_font_size = fs_val
                    if contains_cjk(txt_content) and fs_val < 12.0:
                        font_warnings.append(f"CJK text '{txt_content[:18]}' font-size {fs_val}px < 12px floor.")
                    elif not contains_cjk(txt_content) and fs_val < 8.0:
                        font_warnings.append(f"Latin text '{txt_content[:18]}' font-size {fs_val}px < 8px floor.")
                except ValueError:
                    pass
        elif tag == "line":
            x1 = float(elem.attrib.get("x1", 0))
            y1 = float(elem.attrib.get("y1", 0))
            x2 = float(elem.attrib.get("x2", 0))
            y2 = float(elem.attrib.get("y2", 0))
            if abs(x1 - x2) > 0.5 and abs(y1 - y2) > 0.5:
                diagonal_lines += 1
                issues.append(f"Diagonal <line> detected ({x1},{y1})->({x2},{y2}).")
        elif tag == "g" and elem.attrib.get("class") == "node-box":
            first_rect = next((c for c in elem if ns_strip(c.tag) == "rect"), None)
            if first_rect is not None:
                r = Rect(
                    x=float(first_rect.attrib["x"]),
                    y=float(first_rect.attrib["y"]),
                    w=float(first_rect.attrib["width"]),
                    h=float(first_rect.attrib["height"]),
                    label=elem.attrib.get("data-node-label", ""),
                )
                node_rects.append(r)
                if vb_w > 0 and (r.x < 0 or r.y < 0 or r.right > vb_w or r.bottom > vb_h):
                    out_of_bounds.append(r.label or f"rect@{r.x},{r.y}")

    overlaps: list[str] = []
    for i in range(len(node_rects)):
        for j in range(i + 1, len(node_rects)):
            if node_rects[i].overlaps(node_rects[j], pad=1.0):
                overlaps.append(f"{node_rects[i].label} <-> {node_rects[j].label}")

    if out_of_bounds:
        issues.append(f"Out-of-bounds node(s): {', '.join(out_of_bounds)}")
    if overlaps:
        issues.append(f"Overlapping node(s): {', '.join(overlaps)}")

    return {
        "valid_xml": True,
        "passed": len(issues) == 0,
        "viewbox": [vb_w, vb_h],
        "node_count": len(node_rects),
        "text_count": text_count,
        "min_font_size": min_font_size,
        "font_warnings": font_warnings,
        "diagonal_lines": diagonal_lines,
        "overlaps": overlaps,
        "out_of_bounds": out_of_bounds,
        "issues": issues,
    }
