"""Strictly read-only manuscript figure auditor (.docx / .tex) and safe isolated .docx replacer.

Never mutates the original manuscript file. Replacement always writes to a
separate output `.docx` path and verifies the source path is distinct.
"""

from __future__ import annotations

import hashlib
import io
import json
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from agent_sci_media.audit import PRINT_WIDTH_PRESETS_CM
from agent_sci_media.consistency import (
    analyze_figure_color_accessibility,
    compute_manuscript_consistency,
    render_audit_html,
)
from agent_sci_media.enhance import IMAGE_EXTENSIONS, compute_sharpness_metrics

EMU_PER_INCH = 914400.0
CM_PER_INCH = 2.54
PT_PER_INCH = 72.27
BP_PER_INCH = 72.0

VECTOR_MEDIA_EXTENSIONS = {".svg", ".eps", ".pdf", ".emf", ".wmf"}
LATEX_SEARCH_EXTENSIONS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".tif", ".tiff", ".webp")

CONTENT_TYPE_BY_EXT: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "emf": "image/x-emf",
    "wmf": "image/x-wmf",
}

NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
NS_V = "urn:schemas-microsoft-com:vml"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


@dataclass
class ManuscriptFigureFinding:
    figure_id: str
    source_ref: str
    media_path: str | None
    location: str
    referenced: bool
    exists: bool
    is_vector: bool
    width: int | None
    height: int | None
    format: str | None
    file_size_bytes: int | None
    metadata_dpi: tuple[float, float] | None
    display_width_cm: float | None
    display_height_cm: float | None
    effective_dpi_x: float | None
    effective_dpi_y: float | None
    effective_dpi: float | None
    natural_aspect: float | None
    display_aspect: float | None
    aspect_distortion_pct: float | None
    kind_guess: str | None
    laplacian_var: float | None
    edge_sharpness_p95: float | None
    severity: str  # "pass" | "warn" | "fail"
    issues: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    recommended_scale: float = 1.0
    recommended_action: str = "OK"
    colorblind_safe: bool = True
    fg_bg_contrast: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _bump_severity(current: str, candidate: str) -> str:
    order = {"pass": 0, "warn": 1, "fail": 2}
    return candidate if order[candidate] > order[current] else current


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_vml_length_in(raw: str) -> float | None:
    m = re.match(r"^\s*([0-9]*\.?[0-9]+)\s*(pt|in|cm|mm|px)?\s*$", raw, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "pt").lower()
    if unit == "in":
        return val
    if unit == "cm":
        return val / CM_PER_INCH
    if unit == "mm":
        return val / (CM_PER_INCH * 10.0)
    if unit == "px":
        return val / 96.0
    return val / BP_PER_INCH


def _resolve_ooxml_target(base_part: str, target: str) -> str:
    cleaned = target.replace("\\", "/")
    if cleaned.startswith("/"):
        return cleaned.lstrip("/")
    base_dir = posixpath.dirname(base_part)
    return posixpath.normpath(posixpath.join(base_dir, cleaned))


def _load_rels_map(zf: zipfile.ZipFile, part_path: str) -> dict[str, tuple[str, str]]:
    """Return {rId: (resolved_zip_path, target_mode)} for an OOXML part."""
    base_dir = posixpath.dirname(part_path)
    part_name = posixpath.basename(part_path)
    rels_path = posixpath.join(base_dir, "_rels", f"{part_name}.rels")
    if rels_path not in zf.namelist():
        return {}
    mapping: dict[str, tuple[str, str]] = {}
    root = ET.fromstring(zf.read(rels_path))
    for elem in root:
        if elem.tag.rsplit("}", 1)[-1] != "Relationship":
            continue
        rid = elem.attrib.get("Id")
        target = elem.attrib.get("Target")
        mode = elem.attrib.get("TargetMode", "Internal")
        if rid and target:
            resolved = target if mode.lower() == "external" else _resolve_ooxml_target(part_path, target)
            mapping[rid] = (resolved, mode)
    return mapping


def _extract_docx_placements(zf: zipfile.ZipFile) -> list[dict[str, Any]]:
    """Parse DrawingML and VML image placements from word/document.xml and headers/footers."""
    names = set(zf.namelist())
    xml_parts: list[str] = []
    if "word/document.xml" in names:
        xml_parts.append("word/document.xml")
    for name in sorted(names):
        if re.match(r"^word/(header|footer)\d*\.xml$", name):
            xml_parts.append(name)

    placements: list[dict[str, Any]] = []
    for part in xml_parts:
        rels = _load_rels_map(zf, part)
        root = ET.fromstring(zf.read(part))
        part_short = posixpath.basename(part)
        idx_in_part = 0

        # 1. DrawingML (<wp:inline> and <wp:anchor>)
        for elem in root.iter():
            local = elem.tag.rsplit("}", 1)[-1]
            if local not in ("inline", "anchor"):
                continue
            extent = elem.find(f"{{{NS_WP}}}extent")
            cx_emu = int(extent.attrib["cx"]) if (extent is not None and "cx" in extent.attrib) else None
            cy_emu = int(extent.attrib["cy"]) if (extent is not None and "cy" in extent.attrib) else None
            if cx_emu is None or cy_emu is None:
                xfrm_ext = elem.find(f".//{{{NS_A}}}xfrm/{{{NS_A}}}ext")
                if xfrm_ext is not None:
                    cx_emu = int(xfrm_ext.attrib.get("cx", 0)) or None
                    cy_emu = int(xfrm_ext.attrib.get("cy", 0)) or None

            doc_pr = elem.find(f"{{{NS_WP}}}docPr")
            label = ""
            if doc_pr is not None:
                label = doc_pr.attrib.get("name") or doc_pr.attrib.get("descr") or ""

            for blip in elem.iter(f"{{{NS_A}}}blip"):
                rid = blip.attrib.get(f"{{{NS_REL}}}embed") or blip.attrib.get(f"{{{NS_REL}}}link")
                if not rid:
                    continue
                idx_in_part += 1
                target_info = rels.get(rid)
                target_path = target_info[0] if target_info else None
                target_mode = target_info[1] if target_info else "MissingRel"
                placements.append(
                    {
                        "part": part_short,
                        "index": idx_in_part,
                        "rid": rid,
                        "label": label,
                        "media_path": target_path,
                        "target_mode": target_mode,
                        "disp_w_in": (cx_emu / EMU_PER_INCH) if cx_emu else None,
                        "disp_h_in": (cy_emu / EMU_PER_INCH) if cy_emu else None,
                    }
                )

        # 2. Legacy VML (<v:shape><v:imagedata r:id="..."/></v:shape>)
        for shape in root.iter(f"{{{NS_V}}}shape"):
            img_data = shape.find(f".//{{{NS_V}}}imagedata")
            if img_data is None:
                continue
            rid = img_data.attrib.get(f"{{{NS_REL}}}id") or img_data.attrib.get("id")
            if not rid:
                continue
            style = shape.attrib.get("style", "")
            w_m = re.search(r"(?:^|;)\s*width\s*:\s*([^;]+)", style, re.IGNORECASE)
            h_m = re.search(r"(?:^|;)\s*height\s*:\s*([^;]+)", style, re.IGNORECASE)
            disp_w_in = _parse_vml_length_in(w_m.group(1)) if w_m else None
            disp_h_in = _parse_vml_length_in(h_m.group(1)) if h_m else None
            idx_in_part += 1
            target_info = rels.get(rid)
            placements.append(
                {
                    "part": part_short,
                    "index": idx_in_part,
                    "rid": rid,
                    "label": shape.attrib.get("alt") or shape.attrib.get("id") or "",
                    "media_path": target_info[0] if target_info else None,
                    "target_mode": target_info[1] if target_info else "MissingRel",
                    "disp_w_in": disp_w_in,
                    "disp_h_in": disp_h_in,
                }
            )

    return placements


def _evaluate_raster_figure(
    *,
    im: Image.Image,
    file_size_bytes: int,
    ext_lower: str,
    figure_id: str,
    source_ref: str,
    media_path: str | None,
    location: str,
    referenced: bool,
    disp_w_in: float | None,
    disp_h_in: float | None,
    target_dpi: int,
    default_print_width_cm: float,
    max_height_cm: float,
    max_aspect_distortion: float,
    min_photo_laplacian: float,
    min_diagram_edge_p95: float,
) -> ManuscriptFigureFinding:
    w, h = im.size
    fmt = (im.format or ext_lower.lstrip(".")).upper()
    has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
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
    cb_info = analyze_figure_color_accessibility(im, kind_guess=metrics.kind_guess)
    nat_aspect = w / max(1, h)

    issues: list[str] = []
    notes: list[str] = []
    severity = "pass"

    if not referenced:
        issues.append("UNREFERENCED_MEDIA")
        notes.append("Media asset exists inside archive but is not referenced by document XML.")
        severity = _bump_severity(severity, "warn")

    if disp_w_in is None and disp_h_in is None:
        fallback_w_cm = min(default_print_width_cm, max_height_cm * nat_aspect)
        if metrics.kind_guess == "icon_or_logo":
            fallback_w_cm = min(fallback_w_cm, 3.0)
        disp_w_in = fallback_w_cm / CM_PER_INCH
        disp_h_in = disp_w_in / nat_aspect
        notes.append(f"Display size not specified in markup; estimated at {fallback_w_cm:.2f} cm width.")
    elif disp_w_in is not None and disp_h_in is None:
        disp_h_in = disp_w_in / nat_aspect
    elif disp_h_in is not None and disp_w_in is None:
        disp_w_in = disp_h_in * nat_aspect

    assert disp_w_in is not None and disp_h_in is not None
    disp_w_in = max(disp_w_in, 1e-3)
    disp_h_in = max(disp_h_in, 1e-3)
    disp_w_cm = disp_w_in * CM_PER_INCH
    disp_h_cm = disp_h_in * CM_PER_INCH

    eff_x = w / disp_w_in
    eff_y = h / disp_h_in
    eff_dpi = min(eff_x, eff_y)

    disp_aspect = disp_w_in / disp_h_in
    dist_ratio = max(nat_aspect / disp_aspect, disp_aspect / nat_aspect) - 1.0
    dist_pct = round(dist_ratio * 100.0, 2)

    # 1. Effective print DPI check (only exempt tiny icons actually printed <= 3.0 cm)
    rec_scale = 1.0
    is_small_printed_icon = (
        metrics.kind_guess == "icon_or_logo" and disp_w_cm <= 3.0 and disp_h_cm <= 3.0
    )
    if not is_small_printed_icon and eff_dpi < target_dpi * 0.98:
        needed = target_dpi / max(eff_dpi, 1.0)
        rec_scale = 2.0 if needed <= 2.0 else 4.0
        issues.append("LOW_EFFECTIVE_DPI")
        if eff_dpi < target_dpi * 0.75:
            notes.append(
                f"Effective print resolution {eff_dpi:.1f} DPI ({eff_x:.0f}x{eff_y:.0f} DPI) at "
                f"{disp_w_cm:.2f}x{disp_h_cm:.2f} cm is below 75% of target {target_dpi} DPI."
            )
            severity = _bump_severity(severity, "fail")
        else:
            notes.append(
                f"Effective print resolution {eff_dpi:.1f} DPI at {disp_w_cm:.2f}x{disp_h_cm:.2f} cm "
                f"is below target {target_dpi} DPI."
            )
            severity = _bump_severity(severity, "warn")

    # 2. Aspect ratio distortion check
    if dist_ratio > max_aspect_distortion:
        issues.append("ASPECT_DISTORTION")
        notes.append(
            f"Display aspect {disp_aspect:.3f} deviates {dist_pct:.1f}% from natural aspect {nat_aspect:.3f} "
            f"(limit {max_aspect_distortion * 100:.1f}%)."
        )
        severity = _bump_severity(severity, "fail" if dist_ratio > max_aspect_distortion * 3.0 else "warn")

    # 3. Embedded DPI metadata
    if meta_dpi is None:
        issues.append("MISSING_DPI_META")
        notes.append("No embedded DPI metadata tag.")
        severity = _bump_severity(severity, "warn")
    elif min(meta_dpi) < target_dpi * 0.95:
        issues.append("LOW_DPI_META")
        notes.append(f"Embedded DPI tag ({meta_dpi[0]:.0f}x{meta_dpi[1]:.0f}) < {target_dpi}.")
        severity = _bump_severity(severity, "warn")

    # 4. Sharpness / lossy diagram checks
    if metrics.kind_guess == "photo":
        if metrics.laplacian_var < min_photo_laplacian:
            issues.append("BLURRY")
            notes.append(f"Low photo sharpness: Laplacian var={metrics.laplacian_var:.1f} < {min_photo_laplacian:.1f}.")
            severity = _bump_severity(
                severity, "fail" if metrics.laplacian_var < min_photo_laplacian * 0.45 else "warn"
            )
            rec_scale = max(rec_scale, 2.0)
    elif metrics.kind_guess == "diagram_or_ui":
        if metrics.edge_sharpness_p95 < min_diagram_edge_p95:
            issues.append("BLURRY")
            notes.append(f"Soft diagram/UI edges: p95 Sobel={metrics.edge_sharpness_p95:.1f} < {min_diagram_edge_p95:.1f}.")
            severity = _bump_severity(severity, "warn")
        if ext_lower in (".jpg", ".jpeg"):
            issues.append("LOSSY_DIAGRAM_JPEG")
            notes.append("Diagram/UI figure stored as lossy JPEG; prefer lossless PNG or vector SVG/PDF.")
            severity = _bump_severity(severity, "warn")

    # 5. Colorblind & contrast accessibility check (diagrams/charts)
    for cb_issue in cb_info["issues"]:
        issues.append(cb_issue)
        severity = _bump_severity(severity, "warn")
    notes.extend(cb_info["notes"])

    # Remediation summary
    actions: list[str] = []
    if "ASPECT_DISTORTION" in issues:
        actions.append("Lock aspect ratio in manuscript layout")
    if "LOW_EFFECTIVE_DPI" in issues or "BLURRY" in issues:
        actions.append(
            f"Enhance to {disp_w_cm:.2f} cm @ {target_dpi} DPI (~{int(rec_scale)}x) and export lossless PNG"
        )
    elif "LOSSY_DIAGRAM_JPEG" in issues:
        actions.append(f"Convert diagram to lossless PNG or SVG @ {target_dpi} DPI")
    elif "UNREFERENCED_MEDIA" in issues:
        actions.append("Remove orphan media or verify figure link")
    elif severity != "pass":
        actions.append(f"Stamp {target_dpi} DPI metadata")

    return ManuscriptFigureFinding(
        figure_id=figure_id,
        source_ref=source_ref,
        media_path=media_path,
        location=location,
        referenced=referenced,
        exists=True,
        is_vector=False,
        width=w,
        height=h,
        format=fmt,
        file_size_bytes=file_size_bytes,
        metadata_dpi=meta_dpi,
        display_width_cm=round(disp_w_cm, 2),
        display_height_cm=round(disp_h_cm, 2),
        effective_dpi_x=round(eff_x, 1),
        effective_dpi_y=round(eff_y, 1),
        effective_dpi=round(eff_dpi, 1),
        natural_aspect=round(nat_aspect, 3),
        display_aspect=round(disp_aspect, 3),
        aspect_distortion_pct=dist_pct,
        kind_guess=metrics.kind_guess,
        laplacian_var=metrics.laplacian_var,
        edge_sharpness_p95=metrics.edge_sharpness_p95,
        severity=severity,
        issues=issues,
        notes=notes,
        recommended_scale=rec_scale,
        recommended_action="; ".join(actions) if actions else "OK",
        colorblind_safe=bool(cb_info["colorblind_safe"]),
        fg_bg_contrast=cb_info["fg_bg_contrast"],
    )


def audit_docx(
    docx_path: str | Path,
    *,
    target_dpi: int = 300,
    default_print_width_cm: float = 15.0,
    max_height_cm: float = 22.0,
    max_aspect_distortion: float = 0.05,
    min_photo_laplacian: float = 80.0,
    min_diagram_edge_p95: float = 65.0,
) -> dict[str, Any]:
    """Strictly read-only audit of all embedded and unreferenced images inside a `.docx` file."""
    path = Path(docx_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"DOCX manuscript not found: {path}")

    findings: list[ManuscriptFigureFinding] = []
    referenced_media: set[str] = set()

    with zipfile.ZipFile(path, "r") as zf:
        all_names = set(zf.namelist())
        media_files = sorted(n for n in all_names if n.startswith("word/media/") and not n.endswith("/"))
        placements = _extract_docx_placements(zf)

        for p_idx, pl in enumerate(placements, start=1):
            media_path = pl["media_path"]
            fig_id = f"docx-fig-{p_idx:02d}"
            loc = f"{pl['part']}#{pl['index']} ({pl['rid']})"
            if pl["label"]:
                loc = f"{loc} [{pl['label']}]"

            if pl["target_mode"].lower() == "external":
                findings.append(
                    ManuscriptFigureFinding(
                        figure_id=fig_id,
                        source_ref=str(media_path or pl["rid"]),
                        media_path=None,
                        location=loc,
                        referenced=True,
                        exists=False,
                        is_vector=False,
                        width=None,
                        height=None,
                        format=None,
                        file_size_bytes=None,
                        metadata_dpi=None,
                        display_width_cm=round(pl["disp_w_in"] * CM_PER_INCH, 2) if pl["disp_w_in"] else None,
                        display_height_cm=round(pl["disp_h_in"] * CM_PER_INCH, 2) if pl["disp_h_in"] else None,
                        effective_dpi_x=None,
                        effective_dpi_y=None,
                        effective_dpi=None,
                        natural_aspect=None,
                        display_aspect=None,
                        aspect_distortion_pct=None,
                        kind_guess=None,
                        laplacian_var=None,
                        edge_sharpness_p95=None,
                        severity="warn",
                        issues=["EXTERNAL_LINK"],
                        notes=[f"Image references external link '{media_path}' instead of embedded word/media asset."],
                        recommended_action="Embed image into document before journal/thesis submission",
                    )
                )
                continue

            if not media_path or media_path not in all_names:
                findings.append(
                    ManuscriptFigureFinding(
                        figure_id=fig_id,
                        source_ref=str(media_path or pl["rid"]),
                        media_path=media_path,
                        location=loc,
                        referenced=True,
                        exists=False,
                        is_vector=False,
                        width=None,
                        height=None,
                        format=None,
                        file_size_bytes=None,
                        metadata_dpi=None,
                        display_width_cm=round(pl["disp_w_in"] * CM_PER_INCH, 2) if pl["disp_w_in"] else None,
                        display_height_cm=round(pl["disp_h_in"] * CM_PER_INCH, 2) if pl["disp_h_in"] else None,
                        effective_dpi_x=None,
                        effective_dpi_y=None,
                        effective_dpi=None,
                        natural_aspect=None,
                        display_aspect=None,
                        aspect_distortion_pct=None,
                        kind_guess=None,
                        laplacian_var=None,
                        edge_sharpness_p95=None,
                        severity="fail",
                        issues=["MISSING_FILE"],
                        notes=[f"Relationship {pl['rid']} points to missing zip entry '{media_path}'."],
                        recommended_action="Re-insert missing figure into manuscript",
                    )
                )
                continue

            referenced_media.add(media_path)
            ext_lower = Path(media_path).suffix.lower()
            raw_bytes = zf.read(media_path)

            if ext_lower in VECTOR_MEDIA_EXTENSIONS:
                findings.append(
                    ManuscriptFigureFinding(
                        figure_id=fig_id,
                        source_ref=media_path,
                        media_path=media_path,
                        location=loc,
                        referenced=True,
                        exists=True,
                        is_vector=True,
                        width=None,
                        height=None,
                        format=ext_lower.lstrip(".").upper(),
                        file_size_bytes=len(raw_bytes),
                        metadata_dpi=None,
                        display_width_cm=round(pl["disp_w_in"] * CM_PER_INCH, 2) if pl["disp_w_in"] else None,
                        display_height_cm=round(pl["disp_h_in"] * CM_PER_INCH, 2) if pl["disp_h_in"] else None,
                        effective_dpi_x=None,
                        effective_dpi_y=None,
                        effective_dpi=None,
                        natural_aspect=None,
                        display_aspect=None,
                        aspect_distortion_pct=None,
                        kind_guess="vector",
                        laplacian_var=None,
                        edge_sharpness_p95=None,
                        severity="pass",
                        issues=[],
                        notes=["Vector media asset (resolution-independent)."],
                        recommended_action="OK",
                    )
                )
                continue

            try:
                with Image.open(io.BytesIO(raw_bytes)) as im:
                    findings.append(
                        _evaluate_raster_figure(
                            im=im,
                            file_size_bytes=len(raw_bytes),
                            ext_lower=ext_lower,
                            figure_id=fig_id,
                            source_ref=media_path,
                            media_path=media_path,
                            location=loc,
                            referenced=True,
                            disp_w_in=pl["disp_w_in"],
                            disp_h_in=pl["disp_h_in"],
                            target_dpi=target_dpi,
                            default_print_width_cm=default_print_width_cm,
                            max_height_cm=max_height_cm,
                            max_aspect_distortion=max_aspect_distortion,
                            min_photo_laplacian=min_photo_laplacian,
                            min_diagram_edge_p95=min_diagram_edge_p95,
                        )
                    )
            except Exception as exc:
                findings.append(
                    ManuscriptFigureFinding(
                        figure_id=fig_id,
                        source_ref=media_path,
                        media_path=media_path,
                        location=loc,
                        referenced=True,
                        exists=True,
                        is_vector=False,
                        width=None,
                        height=None,
                        format=ext_lower.lstrip(".").upper() or None,
                        file_size_bytes=len(raw_bytes),
                        metadata_dpi=None,
                        display_width_cm=round(pl["disp_w_in"] * CM_PER_INCH, 2) if pl["disp_w_in"] else None,
                        display_height_cm=round(pl["disp_h_in"] * CM_PER_INCH, 2) if pl["disp_h_in"] else None,
                        effective_dpi_x=None,
                        effective_dpi_y=None,
                        effective_dpi=None,
                        natural_aspect=None,
                        display_aspect=None,
                        aspect_distortion_pct=None,
                        kind_guess=None,
                        laplacian_var=None,
                        edge_sharpness_p95=None,
                        severity="fail",
                        issues=["UNREADABLE_IMAGE"],
                        notes=[f"Could not decode image bytes: {exc}"],
                        recommended_action="Replace corrupted or unsupported embedded image",
                    )
                )

        # Unreferenced media entries left inside word/media/*
        orphan_idx = 0
        for mpath in media_files:
            if mpath in referenced_media:
                continue
            orphan_idx += 1
            fig_id = f"docx-orphan-{orphan_idx:02d}"
            ext_lower = Path(mpath).suffix.lower()
            raw_bytes = zf.read(mpath)
            if ext_lower in VECTOR_MEDIA_EXTENSIONS:
                findings.append(
                    ManuscriptFigureFinding(
                        figure_id=fig_id,
                        source_ref=mpath,
                        media_path=mpath,
                        location="word/media (unreferenced)",
                        referenced=False,
                        exists=True,
                        is_vector=True,
                        width=None,
                        height=None,
                        format=ext_lower.lstrip(".").upper(),
                        file_size_bytes=len(raw_bytes),
                        metadata_dpi=None,
                        display_width_cm=None,
                        display_height_cm=None,
                        effective_dpi_x=None,
                        effective_dpi_y=None,
                        effective_dpi=None,
                        natural_aspect=None,
                        display_aspect=None,
                        aspect_distortion_pct=None,
                        kind_guess="vector",
                        laplacian_var=None,
                        edge_sharpness_p95=None,
                        severity="warn",
                        issues=["UNREFERENCED_MEDIA"],
                        notes=["Vector asset present in word/media/ but unreferenced in document XML."],
                        recommended_action="Remove orphan media or verify figure link",
                    )
                )
                continue
            try:
                with Image.open(io.BytesIO(raw_bytes)) as im:
                    findings.append(
                        _evaluate_raster_figure(
                            im=im,
                            file_size_bytes=len(raw_bytes),
                            ext_lower=ext_lower,
                            figure_id=fig_id,
                            source_ref=mpath,
                            media_path=mpath,
                            location="word/media (unreferenced)",
                            referenced=False,
                            disp_w_in=None,
                            disp_h_in=None,
                            target_dpi=target_dpi,
                            default_print_width_cm=default_print_width_cm,
                            max_height_cm=max_height_cm,
                            max_aspect_distortion=max_aspect_distortion,
                            min_photo_laplacian=min_photo_laplacian,
                            min_diagram_edge_p95=min_diagram_edge_p95,
                        )
                    )
            except Exception as exc:
                findings.append(
                    ManuscriptFigureFinding(
                        figure_id=fig_id,
                        source_ref=mpath,
                        media_path=mpath,
                        location="word/media (unreferenced)",
                        referenced=False,
                        exists=True,
                        is_vector=False,
                        width=None,
                        height=None,
                        format=ext_lower.lstrip(".").upper() or None,
                        file_size_bytes=len(raw_bytes),
                        metadata_dpi=None,
                        display_width_cm=None,
                        display_height_cm=None,
                        effective_dpi_x=None,
                        effective_dpi_y=None,
                        effective_dpi=None,
                        natural_aspect=None,
                        display_aspect=None,
                        aspect_distortion_pct=None,
                        kind_guess=None,
                        laplacian_var=None,
                        edge_sharpness_p95=None,
                        severity="warn",
                        issues=["UNREFERENCED_MEDIA", "UNREADABLE_IMAGE"],
                        notes=[f"Unreferenced non-decodable media entry: {exc}"],
                        recommended_action="Inspect or prune orphan media",
                    )
                )

    return _build_manuscript_report(
        manuscript_path=path,
        manuscript_type="docx",
        findings=findings,
        target_dpi=target_dpi,
        default_print_width_cm=default_print_width_cm,
        max_height_cm=max_height_cm,
        max_aspect_distortion=max_aspect_distortion,
    )


def _strip_tex_comment(line: str) -> str:
    """Remove unescaped LaTeX `%` comments from a single line."""
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == "%":
            return line[:idx]
    return line


def _parse_tex_length_cm(
    expr: str,
    *,
    text_width_cm: float,
    column_width_cm: float,
    text_height_cm: float,
) -> float | None:
    s = expr.strip()
    if not s:
        return None
    # Symbolic macros like 0.8\textwidth, \linewidth, .5\columnwidth
    m_sym = re.match(
        r"^([0-9]*\.?[0-9]+)?\s*\\(textwidth|linewidth|columnwidth|hsize|textheight)\s*$",
        s,
    )
    if m_sym:
        factor = float(m_sym.group(1)) if m_sym.group(1) else 1.0
        macro = m_sym.group(2)
        if macro == "columnwidth":
            return factor * column_width_cm
        if macro == "textheight":
            return factor * text_height_cm
        return factor * text_width_cm

    m_unit = re.match(r"^([0-9]*\.?[0-9]+)\s*(cm|mm|in|pt|bp)\s*$", s, re.IGNORECASE)
    if m_unit:
        val = float(m_unit.group(1))
        unit = m_unit.group(2).lower()
        if unit == "cm":
            return val
        if unit == "mm":
            return val / 10.0
        if unit == "in":
            return val * CM_PER_INCH
        if unit == "pt":
            return val * CM_PER_INCH / PT_PER_INCH
        if unit == "bp":
            return val * CM_PER_INCH / BP_PER_INCH
    return None


def _parse_includegraphics_options(raw_opts: str) -> dict[str, str]:
    opts: dict[str, str] = {}
    if not raw_opts.strip():
        return opts
    for token in raw_opts.split(","):
        piece = token.strip()
        if not piece:
            continue
        if "=" in piece:
            k, v = piece.split("=", 1)
            opts[k.strip().lower()] = v.strip()
        else:
            opts[piece.lower()] = "true"
    return opts


def _resolve_tex_figure_path(ref: str, tex_dir: Path, graphics_dirs: list[Path]) -> Path | None:
    clean_ref = ref.strip().strip('"').strip("'")
    if not clean_ref:
        return None
    cand_bases = [tex_dir, *graphics_dirs]
    raw_p = Path(clean_ref)
    if raw_p.is_absolute():
        if raw_p.is_file():
            return raw_p.resolve()
        if not raw_p.suffix:
            for ext in LATEX_SEARCH_EXTENSIONS:
                p2 = raw_p.with_suffix(ext)
                if p2.is_file():
                    return p2.resolve()
        return None

    for base in cand_bases:
        p = (base / raw_p)
        if p.is_file():
            return p.resolve()
        if not p.suffix:
            for ext in LATEX_SEARCH_EXTENSIONS:
                p2 = base / f"{clean_ref}{ext}"
                if p2.is_file():
                    return p2.resolve()
    return None


def audit_tex(
    tex_path: str | Path,
    *,
    target_dpi: int = 300,
    default_print_width_cm: float = 15.0,
    column_width_cm: float | None = None,
    max_height_cm: float = 22.0,
    max_aspect_distortion: float = 0.05,
    min_photo_laplacian: float = 80.0,
    min_diagram_edge_p95: float = 65.0,
) -> dict[str, Any]:
    """Strictly read-only audit of all `\\includegraphics` references in a `.tex` manuscript."""
    path = Path(tex_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"LaTeX manuscript not found: {path}")

    tex_dir = path.parent
    col_w_cm = column_width_cm if column_width_cm is not None else default_print_width_cm
    raw_lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    cleaned_lines = [_strip_tex_comment(ln) for ln in raw_lines]
    full_text = "\n".join(cleaned_lines)

    # Parse \graphicspath{{figs/}{images/}}
    graphics_dirs: list[Path] = []
    for gp_m in re.finditer(r"\\graphicspath\s*\{((?:\s*\{[^{}]+\}\s*)+)\}", full_text, re.DOTALL):
        for inner in re.findall(r"\{([^{}]+)\}", gp_m.group(1)):
            d = (tex_dir / inner.strip()).resolve()
            if d not in graphics_dirs:
                graphics_dirs.append(d)

    # Locate every \includegraphics[*][opts]{path} with 1-based line numbers
    inc_re = re.compile(r"\\includegraphics\*?\s*(?:\[([^\]]*)\])?\s*\{([^{}]+)\}", re.DOTALL)
    findings: list[ManuscriptFigureFinding] = []

    for idx, match in enumerate(inc_re.finditer(full_text), start=1):
        line_no = full_text.count("\n", 0, match.start()) + 1
        opts = _parse_includegraphics_options(match.group(1) or "")
        raw_ref = match.group(2).strip()
        fig_id = f"tex-fig-{idx:02d}"
        loc = f"{path.name}:L{line_no}"

        w_cm = (
            _parse_tex_length_cm(
                opts["width"],
                text_width_cm=default_print_width_cm,
                column_width_cm=col_w_cm,
                text_height_cm=max_height_cm,
            )
            if "width" in opts
            else None
        )
        h_cm = (
            _parse_tex_length_cm(
                opts["height"],
                text_width_cm=default_print_width_cm,
                column_width_cm=col_w_cm,
                text_height_cm=max_height_cm,
            )
            if "height" in opts
            else None
        )
        scale_val: float | None = None
        if "scale" in opts:
            try:
                scale_val = float(opts["scale"])
            except ValueError:
                scale_val = None
        keep_ar = opts.get("keepaspectratio", "false").lower() in ("true", "1", "yes")

        resolved = _resolve_tex_figure_path(raw_ref, tex_dir, graphics_dirs)
        if resolved is None:
            findings.append(
                ManuscriptFigureFinding(
                    figure_id=fig_id,
                    source_ref=raw_ref,
                    media_path=None,
                    location=loc,
                    referenced=True,
                    exists=False,
                    is_vector=False,
                    width=None,
                    height=None,
                    format=None,
                    file_size_bytes=None,
                    metadata_dpi=None,
                    display_width_cm=round(w_cm, 2) if w_cm is not None else None,
                    display_height_cm=round(h_cm, 2) if h_cm is not None else None,
                    effective_dpi_x=None,
                    effective_dpi_y=None,
                    effective_dpi=None,
                    natural_aspect=None,
                    display_aspect=None,
                    aspect_distortion_pct=None,
                    kind_guess=None,
                    laplacian_var=None,
                    edge_sharpness_p95=None,
                    severity="fail",
                    issues=["MISSING_FILE"],
                    notes=[f"Could not resolve \\includegraphics{{{raw_ref}}} relative to '{tex_dir}'."],
                    recommended_action="Fix figure path, add \\graphicspath, or restore missing figure file",
                )
            )
            continue

        ext_lower = resolved.suffix.lower()
        try:
            rel_media = str(resolved.relative_to(tex_dir)).replace("\\", "/")
        except ValueError:
            rel_media = str(resolved)

        if ext_lower in VECTOR_MEDIA_EXTENSIONS:
            findings.append(
                ManuscriptFigureFinding(
                    figure_id=fig_id,
                    source_ref=raw_ref,
                    media_path=rel_media,
                    location=loc,
                    referenced=True,
                    exists=True,
                    is_vector=True,
                    width=None,
                    height=None,
                    format=ext_lower.lstrip(".").upper(),
                    file_size_bytes=resolved.stat().st_size,
                    metadata_dpi=None,
                    display_width_cm=round(w_cm, 2) if w_cm is not None else None,
                    display_height_cm=round(h_cm, 2) if h_cm is not None else None,
                    effective_dpi_x=None,
                    effective_dpi_y=None,
                    effective_dpi=None,
                    natural_aspect=None,
                    display_aspect=None,
                    aspect_distortion_pct=None,
                    kind_guess="vector",
                    laplacian_var=None,
                    edge_sharpness_p95=None,
                    severity="pass",
                    issues=[],
                    notes=["Vector graphic referenced in LaTeX (resolution-independent)."],
                    recommended_action="OK",
                )
            )
            continue

        try:
            with Image.open(resolved) as im:
                iw, ih = im.size
                nat_aspect = iw / max(1, ih)
                disp_w_in = (w_cm / CM_PER_INCH) if w_cm is not None else None
                disp_h_in = (h_cm / CM_PER_INCH) if h_cm is not None else None

                # If both width & height given WITH keepaspectratio=true, LaTeX fits inside box preserving aspect
                if disp_w_in is not None and disp_h_in is not None and keep_ar:
                    if (disp_w_in / disp_h_in) > nat_aspect:
                        disp_w_in = disp_h_in * nat_aspect
                    else:
                        disp_h_in = disp_w_in / nat_aspect
                elif disp_w_in is None and disp_h_in is None and scale_val is not None:
                    raw_dpi = im.info.get("dpi")
                    dx = float(raw_dpi[0]) if (isinstance(raw_dpi, tuple) and len(raw_dpi) >= 2 and raw_dpi[0] > 0) else 72.0
                    dy = float(raw_dpi[1]) if (isinstance(raw_dpi, tuple) and len(raw_dpi) >= 2 and raw_dpi[1] > 0) else 72.0
                    disp_w_in = (iw / dx) * scale_val
                    disp_h_in = (ih / dy) * scale_val

                findings.append(
                    _evaluate_raster_figure(
                        im=im,
                        file_size_bytes=resolved.stat().st_size,
                        ext_lower=ext_lower,
                        figure_id=fig_id,
                        source_ref=raw_ref,
                        media_path=rel_media,
                        location=loc,
                        referenced=True,
                        disp_w_in=disp_w_in,
                        disp_h_in=disp_h_in,
                        target_dpi=target_dpi,
                        default_print_width_cm=default_print_width_cm,
                        max_height_cm=max_height_cm,
                        max_aspect_distortion=max_aspect_distortion,
                        min_photo_laplacian=min_photo_laplacian,
                        min_diagram_edge_p95=min_diagram_edge_p95,
                    )
                )
        except Exception as exc:
            findings.append(
                ManuscriptFigureFinding(
                    figure_id=fig_id,
                    source_ref=raw_ref,
                    media_path=rel_media,
                    location=loc,
                    referenced=True,
                    exists=True,
                    is_vector=False,
                    width=None,
                    height=None,
                    format=ext_lower.lstrip(".").upper() or None,
                    file_size_bytes=resolved.stat().st_size,
                    metadata_dpi=None,
                    display_width_cm=round(w_cm, 2) if w_cm is not None else None,
                    display_height_cm=round(h_cm, 2) if h_cm is not None else None,
                    effective_dpi_x=None,
                    effective_dpi_y=None,
                    effective_dpi=None,
                    natural_aspect=None,
                    display_aspect=None,
                    aspect_distortion_pct=None,
                    kind_guess=None,
                    laplacian_var=None,
                    edge_sharpness_p95=None,
                    severity="fail",
                    issues=["UNREADABLE_IMAGE"],
                    notes=[f"Could not decode referenced image '{resolved}': {exc}"],
                    recommended_action="Replace corrupted or unsupported figure file",
                )
            )

    return _build_manuscript_report(
        manuscript_path=path,
        manuscript_type="tex",
        findings=findings,
        target_dpi=target_dpi,
        default_print_width_cm=default_print_width_cm,
        max_height_cm=max_height_cm,
        max_aspect_distortion=max_aspect_distortion,
    )


def audit_manuscript(
    manuscript_path: str | Path,
    *,
    target_dpi: int = 300,
    print_width_cm: float = 15.0,
    column_width_cm: float | None = None,
    max_height_cm: float = 22.0,
    max_aspect_distortion: float = 0.05,
    min_photo_laplacian: float = 80.0,
    min_diagram_edge_p95: float = 65.0,
) -> dict[str, Any]:
    """Dispatch read-only manuscript figure audit by extension (`.docx` or `.tex`)."""
    path = Path(manuscript_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Manuscript file not found: {path}")
    ext = path.suffix.lower()
    if ext == ".docx":
        return audit_docx(
            path,
            target_dpi=target_dpi,
            default_print_width_cm=print_width_cm,
            max_height_cm=max_height_cm,
            max_aspect_distortion=max_aspect_distortion,
            min_photo_laplacian=min_photo_laplacian,
            min_diagram_edge_p95=min_diagram_edge_p95,
        )
    if ext in (".tex", ".ltx"):
        return audit_tex(
            path,
            target_dpi=target_dpi,
            default_print_width_cm=print_width_cm,
            column_width_cm=column_width_cm,
            max_height_cm=max_height_cm,
            max_aspect_distortion=max_aspect_distortion,
            min_photo_laplacian=min_photo_laplacian,
            min_diagram_edge_p95=min_diagram_edge_p95,
        )
    raise ValueError(f"Unsupported manuscript format '{ext}'. Expected '.docx' or '.tex'.")


def _build_manuscript_report(
    *,
    manuscript_path: Path,
    manuscript_type: str,
    findings: list[ManuscriptFigureFinding],
    target_dpi: int,
    default_print_width_cm: float,
    max_height_cm: float,
    max_aspect_distortion: float,
) -> dict[str, Any]:
    summary = {
        "total_figures": len(findings),
        "total_raster": sum(1 for f in findings if f.exists and not f.is_vector),
        "total_vector": sum(1 for f in findings if f.is_vector),
        "missing": sum(1 for f in findings if "MISSING_FILE" in f.issues),
        "distorted": sum(1 for f in findings if "ASPECT_DISTORTION" in f.issues),
        "unreferenced": sum(1 for f in findings if not f.referenced),
        "pass": sum(1 for f in findings if f.severity == "pass"),
        "warn": sum(1 for f in findings if f.severity == "warn"),
        "fail": sum(1 for f in findings if f.severity == "fail"),
    }
    findings_dicts = [f.to_dict() for f in findings]
    consistency = compute_manuscript_consistency(findings_dicts, target_dpi=target_dpi)
    return {
        "manuscript": str(manuscript_path),
        "manuscript_type": manuscript_type,
        "read_only": True,
        "parameters": {
            "target_dpi": target_dpi,
            "print_width_cm": default_print_width_cm,
            "max_height_cm": max_height_cm,
            "max_aspect_distortion": max_aspect_distortion,
        },
        "summary": summary,
        "consistency": consistency,
        "findings": findings_dicts,
    }


def render_manuscript_audit_markdown(report: dict[str, Any]) -> str:
    """Render manuscript figure audit report as concise publication-ready Markdown."""
    s = report["summary"]
    p = report["parameters"]
    lines = [
        "# Manuscript Figure Audit Report",
        "",
        f"- **Manuscript (read-only)**: `{report['manuscript']}` (`{report['manuscript_type']}`)",
        f"- **Target**: `{p['target_dpi']} DPI` | default width `{p['print_width_cm']} cm` | "
        f"max aspect distortion `{p['max_aspect_distortion'] * 100:.1f}%`",
        f"- **Summary**: `{s['total_figures']}` total (`{s['total_raster']}` raster, `{s['total_vector']}` vector) | "
        f"`{s['missing']}` missing | `{s['distorted']}` distorted | "
        f"`{s['pass']}` pass | `{s['warn']}` warn | `{s['fail']}` fail",
        "",
        "| ID | Location | Source Ref | Pixels | Display (cm) | Eff DPI | Distort | Status | Issues | Recommendation |",
        "| :--- | :--- | :--- | :--- | :--- | ---: | ---: | :--- | :--- | :--- |",
    ]
    for f in report["findings"]:
        px = f"{f['width']}×{f['height']}" if f["width"] and f["height"] else ("vector" if f["is_vector"] else "-")
        disp = (
            f"{f['display_width_cm']:.2f}×{f['display_height_cm']:.2f}"
            if f["display_width_cm"] is not None and f["display_height_cm"] is not None
            else "-"
        )
        dpi_str = f"{f['effective_dpi']:.1f}" if f["effective_dpi"] is not None else "-"
        dist_str = f"{f['aspect_distortion_pct']:.1f}%" if f["aspect_distortion_pct"] is not None else "-"
        issues = ", ".join(f["issues"]) if f["issues"] else "-"
        lines.append(
            f"| `{f['figure_id']}` | {f['location']} | `{f['source_ref']}` | {px} | {disp} | "
            f"{dpi_str} | {dist_str} | **{f['severity'].upper()}** | {issues} | {f['recommended_action']} |"
        )
    consistency = report.get("consistency") or {}
    if consistency:
        lines.extend(
            [
                "",
                f"## Cross-Figure Style Consistency (`{consistency.get('consistency_score', 100)}/100`)",
                "",
            ]
        )
        c_warns = consistency.get("warnings") or []
        if c_warns:
            for w in c_warns:
                lines.append(f"- **{w['code']}**: {w['message']} — *{w['recommendation']}*")
        else:
            lines.append("- All cross-figure style consistency checks passed.")
    return "\n".join(lines) + "\n"


def write_manuscript_audit_reports(
    report: dict[str, Any],
    *,
    out_json: str | Path | None = None,
    out_md: str | Path | None = None,
    out_html: str | Path | None = None,
) -> dict[str, str]:
    """Write manuscript audit reports without ever overwriting the audited manuscript."""
    src = Path(report["manuscript"]).resolve()
    written: dict[str, str] = {}
    for key, target in (("json", out_json), ("markdown", out_md), ("html", out_html)):
        if target is None:
            continue
        dst = Path(target).resolve()
        if dst == src:
            raise ValueError(f"Refusing to overwrite audited manuscript '{src}' with {key} report.")
        if key == "json":
            content = json.dumps(report, ensure_ascii=False, indent=2)
        elif key == "markdown":
            content = render_manuscript_audit_markdown(report)
        else:
            content = render_audit_html(report)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
        written[key] = str(dst)
    return written


def _ensure_content_type_xml(xml_bytes: bytes, extensions: set[str]) -> bytes:
    """Ensure `[Content_Types].xml` registers `<Default Extension=... ContentType=.../>` for all needed extensions."""
    ET.register_namespace("", NS_CT)
    root = ET.fromstring(xml_bytes)
    existing: set[str] = set()
    for elem in root:
        if elem.tag.rsplit("}", 1)[-1] == "Default":
            ext = elem.attrib.get("Extension", "").lower()
            if ext:
                existing.add(ext)
    changed = False
    for ext in sorted(extensions):
        clean_ext = ext.lstrip(".").lower()
        if clean_ext and clean_ext not in existing and clean_ext in CONTENT_TYPE_BY_EXT:
            ET.SubElement(
                root,
                f"{{{NS_CT}}}Default",
                {"Extension": clean_ext, "ContentType": CONTENT_TYPE_BY_EXT[clean_ext]},
            )
            existing.add(clean_ext)
            changed = True
    if not changed:
        return xml_bytes
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _rewrite_rels_xml(rels_path: str, xml_bytes: bytes, renamed_media: dict[str, str]) -> bytes:
    """Update relationship Targets in `word/_rels/*.rels` when a media extension changes."""
    if not renamed_media:
        return xml_bytes
    ET.register_namespace("", NS_PKG_REL)
    root = ET.fromstring(xml_bytes)
    # Derive the owning part path (e.g. word/_rels/document.xml.rels -> word/document.xml)
    part_dir = posixpath.dirname(posixpath.dirname(rels_path))
    part_name = posixpath.basename(rels_path).removesuffix(".rels")
    owner_part = posixpath.join(part_dir, part_name) if part_dir else part_name

    changed = False
    for elem in root:
        if elem.tag.rsplit("}", 1)[-1] != "Relationship":
            continue
        if elem.attrib.get("TargetMode", "Internal").lower() == "external":
            continue
        raw_target = elem.attrib.get("Target", "")
        if not raw_target:
            continue
        resolved = _resolve_ooxml_target(owner_part, raw_target)
        if resolved in renamed_media:
            new_full = renamed_media[resolved]
            if raw_target.startswith("/"):
                new_target = "/" + new_full
            else:
                new_target = posixpath.relpath(new_full, posixpath.dirname(owner_part) or ".")
            elem.attrib["Target"] = new_target
            changed = True
    if not changed:
        return xml_bytes
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _image_dims_from_bytes(data: bytes) -> list[int] | None:
    try:
        with Image.open(io.BytesIO(data)) as im:
            return [int(im.width), int(im.height)]
    except Exception:
        return None


def replace_docx_figures(
    source_docx: str | Path,
    output_docx: str | Path,
    replacements: dict[str, str | Path] | None = None,
    *,
    from_dir: str | Path | None = None,
    allow_overwrite: bool = False,
) -> dict[str, Any]:
    """Copy `source_docx` to `output_docx` and swap specified `word/media/*` entries safely.

    The original `.docx` is strictly read-only and NEVER mutated in place.
    """
    src = Path(source_docx).resolve()
    dst = Path(output_docx).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Source DOCX not found: {src}")
    if src == dst:
        raise ValueError(
            f"Refusing to mutate original manuscript in place ('{src}'). Provide a distinct --out path."
        )
    if dst.exists() and not allow_overwrite:
        raise FileExistsError(f"Output DOCX already exists: '{dst}'. Pass allow_overwrite=True to replace.")

    src_sha256_before = _sha256_file(src)

    with zipfile.ZipFile(src, "r") as zf_in:
        entries = zf_in.infolist()
        media_entries = sorted(
            info.filename
            for info in entries
            if info.filename.startswith("word/media/") and not info.filename.endswith("/")
        )
        by_basename: dict[str, str] = {posixpath.basename(m): m for m in media_entries}
        by_stem: dict[str, list[str]] = {}
        for m in media_entries:
            stem = Path(posixpath.basename(m)).stem
            by_stem.setdefault(stem, []).append(m)

        resolved_swaps: dict[str, Path] = {}

        # Optional directory auto-match (by exact basename first, then unique stem match)
        if from_dir is not None:
            fdir = Path(from_dir).resolve()
            if not fdir.is_dir():
                raise FileNotFoundError(f"Replacement directory not found: {fdir}")
            for cand in sorted(p for p in fdir.iterdir() if p.is_file()):
                if cand.suffix.lower() not in (IMAGE_EXTENSIONS | VECTOR_MEDIA_EXTENSIONS):
                    continue
                if cand.name in by_basename:
                    resolved_swaps[by_basename[cand.name]] = cand
                elif cand.stem in by_stem and len(by_stem[cand.stem]) == 1:
                    resolved_swaps[by_stem[cand.stem][0]] = cand

        # Explicit replacements override directory auto-match
        for raw_key, raw_path in (replacements or {}).items():
            key_norm = raw_key.replace("\\", "/").lstrip("/")
            if key_norm in media_entries:
                target_media = key_norm
            elif key_norm in by_basename:
                target_media = by_basename[key_norm]
            elif key_norm in by_stem and len(by_stem[key_norm]) == 1:
                target_media = by_stem[key_norm][0]
            else:
                raise KeyError(
                    f"Media entry '{raw_key}' not found in '{src.name}'. Available: {', '.join(media_entries)}"
                )
            rep_path = Path(raw_path).resolve()
            if not rep_path.is_file():
                raise FileNotFoundError(f"Replacement image not found: {rep_path}")
            resolved_swaps[target_media] = rep_path

        if not resolved_swaps:
            raise ValueError("No matching word/media/* replacements were provided or discovered.")

        # Determine final archive names (handling cross-extension swaps like .jpg -> .png cleanly)
        renamed_media: dict[str, str] = {}
        new_extensions: set[str] = set()
        used_targets = set(media_entries) - set(resolved_swaps.keys())
        for old_media, rep_path in resolved_swaps.items():
            old_ext = Path(old_media).suffix.lower()
            new_ext = rep_path.suffix.lower()
            if new_ext and new_ext != old_ext:
                cand_name = posixpath.join(posixpath.dirname(old_media), Path(old_media).stem + new_ext)
                if cand_name in used_targets:
                    raise ValueError(
                        f"Cross-extension rename collision: '{old_media}' -> '{cand_name}' already exists in archive."
                    )
                renamed_media[old_media] = cand_name
                used_targets.add(cand_name)
                new_extensions.add(new_ext)
            else:
                used_targets.add(old_media)

        dst.parent.mkdir(parents=True, exist_ok=True)
        replaced_items: list[dict[str, Any]] = []

        with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zf_out:
            for info in entries:
                fname = info.filename
                raw_orig = zf_in.read(fname)

                if fname in resolved_swaps:
                    rep_path = resolved_swaps[fname]
                    rep_bytes = rep_path.read_bytes()
                    new_name = renamed_media.get(fname, fname)
                    out_info = zipfile.ZipInfo(filename=new_name, date_time=info.date_time)
                    out_info.compress_type = info.compress_type
                    zf_out.writestr(out_info, rep_bytes)
                    replaced_items.append(
                        {
                            "old_media_path": fname,
                            "new_media_path": new_name,
                            "replacement_source": str(rep_path),
                            "old_size_bytes": len(raw_orig),
                            "new_size_bytes": len(rep_bytes),
                            "old_dimensions": _image_dims_from_bytes(raw_orig),
                            "new_dimensions": _image_dims_from_bytes(rep_bytes),
                            "extension_changed": new_name != fname,
                        }
                    )
                elif fname == "[Content_Types].xml" and new_extensions:
                    updated_ct = _ensure_content_type_xml(raw_orig, new_extensions)
                    zf_out.writestr(info, updated_ct)
                elif fname.startswith("word/_rels/") and fname.endswith(".rels") and renamed_media:
                    updated_rels = _rewrite_rels_xml(fname, raw_orig, renamed_media)
                    zf_out.writestr(info, updated_rels)
                else:
                    zf_out.writestr(info, raw_orig)

    src_sha256_after = _sha256_file(src)
    return {
        "source_path": str(src),
        "output_path": str(dst),
        "source_sha256": src_sha256_before,
        "source_unchanged": src_sha256_before == src_sha256_after,
        "replaced_count": len(replaced_items),
        "unchanged_media_count": len(media_entries) - len(replaced_items),
        "replaced_items": replaced_items,
    }


__all__ = [
    "PRINT_WIDTH_PRESETS_CM",
    "ManuscriptFigureFinding",
    "audit_docx",
    "audit_manuscript",
    "audit_tex",
    "render_manuscript_audit_markdown",
    "replace_docx_figures",
    "write_manuscript_audit_reports",
]
