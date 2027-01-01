"""Cross-figure manuscript style consistency auditor and interactive Zero-CDN HTML report.

Detects manuscript-wide visual inconsistencies (mismatched aspect ratios, mixed DPI
tiers, conflicting diagram formats, colorblind red-green / low-contrast diagram risks)
and generates a self-contained visual triage HTML report with embedded base64 thumbnail
previews and one-click copy-paste fix commands — strictly read-only.
"""

from __future__ import annotations

import base64
import html
import io
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from agent_sci_media.diagram.themes import FONT_MONO, FONT_SANS, FONT_TITLE, get_skin


def _relative_luma_rgb(rgb: np.ndarray) -> np.ndarray:
    """Vectorized WCAG 2.x relative luminance for RGB arrays in [0..255]."""
    c = np.clip(rgb.astype(np.float64) / 255.0, 0.0, 1.0)
    lin = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]


def analyze_figure_color_accessibility(im: Image.Image, *, kind_guess: str) -> dict[str, Any]:
    """Detect colorblind red-green clashes and low foreground/background contrast on diagrams/charts.

    Skips natural photos and tiny icons to avoid noisy false positives.
    """
    if kind_guess != "diagram_or_ui":
        return {
            "checked": False,
            "colorblind_safe": True,
            "red_green_risk": False,
            "fg_bg_contrast": None,
            "issues": [],
            "notes": [],
        }

    rgb_im = im.convert("RGB")
    arr_full = np.asarray(rgb_im, dtype=np.float64)
    h, w = arr_full.shape[:2]
    # Stride-sample without bilinear blending so thin 1-2px diagram strokes keep true RGB ink values
    step = max(1, max(h, w) // 320)
    arr = arr_full[::step, ::step]
    # Estimate canvas background from outer border pixels
    border = np.concatenate([arr[0, :, :], arr[-1, :, :], arr[:, 0, :], arr[:, -1, :]], axis=0)
    bg_rgb = np.median(border, axis=0)
    diff = np.linalg.norm(arr - bg_rgb[None, None, :], axis=2)
    fg_mask = diff > 32.0
    fg_pixels = arr[fg_mask]

    issues: list[str] = []
    notes: list[str] = []
    red_green_risk = False
    fg_bg_contrast: float | None = None

    if len(fg_pixels) >= 24:
        r = fg_pixels[:, 0]
        g = fg_pixels[:, 1]
        b = fg_pixels[:, 2]
        # Saturated pure red & pure green co-occurring on same diagram (deuteranopia/protanopia hazard)
        red_mask = (r >= 165) & ((r - g) >= 58) & ((r - b) >= 55)
        green_mask = (g >= 130) & ((g - r) >= 42) & ((g - b) >= 35)
        n_fg = float(len(fg_pixels))
        red_frac = float(np.sum(red_mask)) / n_fg
        green_frac = float(np.sum(green_mask)) / n_fg
        if int(np.sum(red_mask)) >= 12 and int(np.sum(green_mask)) >= 12 and red_frac >= 0.012 and green_frac >= 0.012:
            red_green_risk = True
            issues.append("COLORBLIND_RED_GREEN_RISK")
            notes.append(
                f"Diagram uses simultaneous saturated red ({red_frac * 100:.1f}% fg) and green ({green_frac * 100:.1f}% fg); "
                "switch to Okabe-Ito or IEEE colorblind-safe palette."
            )

        bg_lum = float(_relative_luma_rgb(bg_rgb))
        fg_lums = _relative_luma_rgb(fg_pixels)
        hi = np.maximum(bg_lum, fg_lums)
        lo = np.minimum(bg_lum, fg_lums)
        pixel_contrasts = (hi + 0.05) / (lo + 0.05)
        # Use 80th percentile contrast to evaluate primary ink/strokes (ignoring soft fills/gridlines)
        fg_bg_contrast = round(float(np.percentile(pixel_contrasts, 80)), 2)
        if fg_bg_contrast < 2.5:
            issues.append("LOW_CONTRAST_DIAGRAM")
            notes.append(
                f"Low primary ink/background luminance contrast (p80={fg_bg_contrast:.2f}:1 < 2.5:1); darken ink or strokes for print."
            )

    return {
        "checked": True,
        "colorblind_safe": len(issues) == 0,
        "red_green_risk": red_green_risk,
        "fg_bg_contrast": fg_bg_contrast,
        "issues": issues,
        "notes": notes,
    }


def _figure_label(f: dict[str, Any]) -> str:
    return str(f.get("relative_path") or f.get("source_ref") or f.get("figure_id") or "figure")


def compute_manuscript_consistency(
    findings: list[dict[str, Any]],
    *,
    vector_files: list[str] | None = None,
    target_dpi: int = 300,
) -> dict[str, Any]:
    """Compute cross-figure manuscript-wide style consistency diagnostics and score (0..100)."""
    warnings: list[dict[str, Any]] = []
    score = 100

    raster_figs = [
        f for f in findings
        if f.get("width") and f.get("height") and not f.get("is_vector", False)
    ]

    # 1. DPI tier consistency
    dpi_tiers: dict[str, list[str]] = {"<150": [], "150-299": [], "300-599": [], ">=600": []}
    meta_dpi_buckets: dict[str, list[str]] = {}
    for f in raster_figs:
        if f.get("kind_guess") == "icon_or_logo":
            continue
        lbl = _figure_label(f)
        eff = f.get("effective_dpi")
        if eff is not None:
            if eff < 150:
                dpi_tiers["<150"].append(lbl)
            elif eff < 300:
                dpi_tiers["150-299"].append(lbl)
            elif eff < 600:
                dpi_tiers["300-599"].append(lbl)
            else:
                dpi_tiers[">=600"].append(lbl)
        md = f.get("metadata_dpi")
        if md and isinstance(md, (list, tuple)) and len(md) >= 2:
            tag = f"{int(round(min(md[0], md[1])))} DPI"
        else:
            tag = "missing"
        meta_dpi_buckets.setdefault(tag, []).append(lbl)

    populated_tiers = [k for k, v in dpi_tiers.items() if v]
    if len(populated_tiers) >= 2 and (dpi_tiers["<150"] or dpi_tiers["150-299"]) and (dpi_tiers["300-599"] or dpi_tiers[">=600"]):
        affected = dpi_tiers["<150"] + dpi_tiers["150-299"]
        warnings.append(
            {
                "code": "INCONSISTENT_DPI_TIERS",
                "severity": "warn",
                "message": (
                    f"Manuscript mixes print-ready ({len(dpi_tiers['300-599']) + len(dpi_tiers['>=600'])} figs >=300 DPI) "
                    f"with sub-print ({len(affected)} figs <{target_dpi} DPI) resolution tiers."
                ),
                "affected_figures": affected,
                "recommendation": f"Normalize all sub-{target_dpi} DPI figures via `agent-sci-media batch-enhance --dpi {target_dpi}`.",
            }
        )
        score -= 15

    if len(meta_dpi_buckets) >= 3 or ("missing" in meta_dpi_buckets and len(meta_dpi_buckets) >= 2):
        warnings.append(
            {
                "code": "INCONSISTENT_DPI_METADATA",
                "severity": "warn",
                "message": f"Embedded DPI metadata tags disagree across figures: {', '.join(f'{k} ({len(v)})' for k, v in sorted(meta_dpi_buckets.items()))}.",
                "affected_figures": meta_dpi_buckets.get("missing", [])[:8],
                "recommendation": f"Stamp uniform {target_dpi} DPI metadata across every raster figure.",
            }
        )
        score -= 8

    # 2. Aspect ratio spread across non-icon figures
    aspects: list[tuple[str, float]] = []
    for f in raster_figs:
        if f.get("kind_guess") == "icon_or_logo":
            continue
        ar = f.get("display_aspect") or f.get("aspect_ratio") or f.get("natural_aspect")
        if ar is not None and float(ar) > 0:
            aspects.append((_figure_label(f), float(ar)))

    aspect_summary: dict[str, Any] | None = None
    if len(aspects) >= 2:
        ar_vals = [a for _, a in aspects]
        min_ar, max_ar = min(ar_vals), max(ar_vals)
        spread = round(max_ar / max(1e-6, min_ar), 2)
        aspect_summary = {"min": round(min_ar, 3), "max": round(max_ar, 3), "spread_ratio": spread}
        if spread >= 2.2:
            outliers = [lbl for lbl, a in aspects if a == min_ar or a == max_ar]
            warnings.append(
                {
                    "code": "MISMATCHED_ASPECT_RATIOS",
                    "severity": "warn",
                    "message": f"Wide figure aspect-ratio spread across manuscript ({min_ar:.2f}:1 to {max_ar:.2f}:1, {spread:.2f}x spread).",
                    "affected_figures": outliers,
                    "recommendation": "Standardize multi-panel plots to 4:3 or 16:10 canvas geometry for visual harmony.",
                }
            )
            score -= 12

    # 3. Mixed diagram formats (lossy JPEG diagrams vs PNG/vector diagrams)
    diag_formats: Counter[str] = Counter()
    jpeg_diagrams: list[str] = []
    for f in findings:
        lbl = _figure_label(f)
        if f.get("is_vector"):
            diag_formats[str(f.get("format") or "VECTOR").upper()] += 1
        elif f.get("kind_guess") == "diagram_or_ui":
            fmt = str(f.get("format") or "UNKNOWN").upper()
            if fmt == "JPG":
                fmt = "JPEG"
            diag_formats[fmt] += 1
            if fmt == "JPEG":
                jpeg_diagrams.append(lbl)
    for vf in vector_files or []:
        ext = Path(vf).suffix.lstrip(".").upper() or "SVG"
        diag_formats[ext] += 1

    if jpeg_diagrams and len(diag_formats) >= 2:
        warnings.append(
            {
                "code": "MIXED_DIAGRAM_FORMATS",
                "severity": "warn",
                "message": (
                    f"Diagrams/charts mix lossy JPEG ({len(jpeg_diagrams)}) with lossless/vector formats "
                    f"({', '.join(f'{k}:{v}' for k, v in sorted(diag_formats.items()))})."
                ),
                "affected_figures": jpeg_diagrams,
                "recommendation": "Re-export JPEG diagrams as crisp SVG (via `plot-csv` / `diagram`) or lossless 300-DPI PNG.",
            }
        )
        score -= 14

    # 4. Colorblind & contrast warnings aggregated across manuscript
    cb_flagged = [
        _figure_label(f)
        for f in findings
        if "COLORBLIND_RED_GREEN_RISK" in (f.get("issues") or [])
        or "LOW_CONTRAST_DIAGRAM" in (f.get("issues") or [])
    ]
    if cb_flagged:
        warnings.append(
            {
                "code": "COLORBLIND_CONTRAST_RISK",
                "severity": "warn",
                "message": f"{len(cb_flagged)} diagram(s) triggered colorblind red-green or low-contrast warnings.",
                "affected_figures": cb_flagged,
                "recommendation": "Regenerate plots with `agent-sci-media plot-csv --palette okabe-ito` or `--palette ieee`.",
            }
        )
        score -= min(20, 10 * len(cb_flagged))

    return {
        "consistency_score": max(0, min(100, score)),
        "checked_figures": len(raster_figs),
        "dpi_tiers": {k: len(v) for k, v in dpi_tiers.items()},
        "metadata_dpi_groups": {k: len(v) for k, v in sorted(meta_dpi_buckets.items())},
        "aspect_ratio_spread": aspect_summary,
        "diagram_formats": dict(sorted(diag_formats.items())),
        "colorblind_flagged": cb_flagged,
        "warnings": warnings,
    }


def _make_thumbnail_data_uri(im: Image.Image, *, max_w: int = 320, max_h: int = 210) -> str:
    """Create a lightweight base64 data URI preview thumbnail without touching disk."""
    thumb = im.copy()
    thumb.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    if thumb.mode not in ("RGB", "RGBA"):
        thumb = thumb.convert("RGB")
    buf = io.BytesIO()
    if thumb.mode == "RGBA":
        bg = Image.new("RGB", thumb.size, (255, 255, 255))
        bg.paste(thumb, mask=thumb.split()[-1])
        thumb = bg
    thumb.save(buf, format="JPEG", quality=80, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _load_thumbnails_for_report(report: dict[str, Any]) -> dict[str, str]:
    """Read-only thumbnail extraction for directory, .docx, or .tex audit reports."""
    thumbs: dict[str, str] = {}
    if "directory" in report:
        root = Path(report["directory"]).resolve()
        for f in report.get("findings") or []:
            rel = f.get("relative_path")
            if not rel:
                continue
            p = (root / rel).resolve()
            if p.is_file():
                try:
                    with Image.open(p) as im:
                        thumbs[rel] = _make_thumbnail_data_uri(im)
                except Exception:
                    pass
    elif "manuscript" in report:
        m_path = Path(report["manuscript"]).resolve()
        m_type = report.get("manuscript_type")
        if m_type == "docx" and m_path.is_file():
            try:
                with zipfile.ZipFile(m_path, "r") as zf:
                    names = set(zf.namelist())
                    for f in report.get("findings") or []:
                        mp = f.get("media_path")
                        fid = f.get("figure_id")
                        if not fid or not mp or mp not in names or f.get("is_vector"):
                            continue
                        try:
                            with Image.open(io.BytesIO(zf.read(mp))) as im:
                                thumbs[fid] = _make_thumbnail_data_uri(im)
                        except Exception:
                            pass
            except Exception:
                pass
        elif m_type == "tex" and m_path.is_file():
            tex_dir = m_path.parent
            for f in report.get("findings") or []:
                mp = f.get("media_path")
                fid = f.get("figure_id")
                if not fid or not mp or f.get("is_vector"):
                    continue
                cand = Path(mp) if Path(mp).is_absolute() else (tex_dir / mp)
                if cand.is_file():
                    try:
                        with Image.open(cand) as im:
                            thumbs[fid] = _make_thumbnail_data_uri(im)
                    except Exception:
                        pass
    return thumbs


def render_audit_html(report: dict[str, Any], *, embed_thumbnails: bool = True) -> str:
    """Render an interactive, zero-CDN HTML visual triage report for `audit` or `audit-doc`."""
    skin = get_skin("academic")
    is_manuscript = "manuscript" in report
    title_target = report.get("manuscript") if is_manuscript else report.get("directory", "Figures")
    summary = report.get("summary") or {}
    params = report.get("parameters") or {}
    consistency = report.get("consistency") or {}
    c_score = consistency.get("consistency_score", 100)
    c_warnings = consistency.get("warnings") or []
    thumbs = _load_thumbnails_for_report(report) if embed_thumbnails else {}

    # Build consistency warning rows
    cons_cards: list[str] = []
    if c_warnings:
        for w in c_warnings:
            affected = ", ".join(str(a) for a in (w.get("affected_figures") or [])[:6])
            cons_cards.append(
                f"""<div class="cons-item">
                  <div class="cons-top">
                    <span class="tag tag-warn">{html.escape(str(w.get('code', 'WARN')))}</span>
                    <strong>{html.escape(str(w.get('message', '')))}</strong>
                  </div>
                  <div class="cons-meta">Fix: {html.escape(str(w.get('recommendation', '')))}</div>
                  {f'<div class="cons-affected">Affected: <code>{html.escape(affected)}</code></div>' if affected else ''}
                </div>"""
            )
    else:
        cons_cards.append(
            '<div class="cons-ok">All cross-figure consistency checks passed (uniform DPI tier, aspect harmony, lossless diagram hygiene, and colorblind-safe contrast).</div>'
        )

    # Build figure cards
    fig_cards: list[str] = []
    for f in report.get("findings") or []:
        sev = str(f.get("severity", "pass")).lower()
        key = str(f.get("figure_id") or f.get("relative_path") or "figure")
        name = str(f.get("relative_path") or f.get("source_ref") or key)
        loc = str(f.get("location") or "")
        issues = [str(x) for x in (f.get("issues") or [])]
        notes = [str(x) for x in (f.get("notes") or [])]
        has_cb = any(i in ("COLORBLIND_RED_GREEN_RISK", "LOW_CONTRAST_DIAGRAM") for i in issues)

        thumb_uri = thumbs.get(key) or thumbs.get(name)
        if thumb_uri:
            preview_html = f'<img src="{thumb_uri}" alt="{html.escape(name)}" loading="lazy">'
        elif f.get("is_vector"):
            preview_html = f'<div class="thumb-placeholder">VECTOR<br><span>{html.escape(str(f.get("format") or "SVG"))}</span></div>'
        else:
            preview_html = '<div class="thumb-placeholder">NO PREVIEW</div>'

        px_str = f"{f['width']}×{f['height']} px" if f.get("width") and f.get("height") else ("Vector" if f.get("is_vector") else "Missing")
        eff_dpi = f"{f['effective_dpi']:.1f} DPI" if f.get("effective_dpi") is not None else "—"
        md = f.get("metadata_dpi")
        meta_dpi = f"{md[0]:.0f}×{md[1]:.0f}" if isinstance(md, (list, tuple)) and len(md) >= 2 else "missing"
        kind_s = str(f.get("kind_guess") or "—")
        fix_cmd = f.get("fix_command") or ""
        if not fix_cmd and is_manuscript and sev != "pass" and f.get("media_path"):
            sc = int(f.get("recommended_scale") or 2)
            fix_cmd = (
                f'agent-sci-media enhance "{f["media_path"]}" --out "enhanced/{Path(str(f["media_path"])).stem}.png" '
                f'--scale {sc} --dpi {params.get("target_dpi", 300)} --format png'
            )

        issue_tags = "".join(
            f'<span class="tag {"tag-fail" if "MISSING" in i or "LOW_EFFECTIVE" in i else "tag-warn"}">{html.escape(i)}</span>'
            for i in issues
        ) or '<span class="tag tag-pass">CLEAN</span>'

        notes_html = "".join(f"<li>{html.escape(n)}</li>" for n in notes)
        cmd_block = ""
        if fix_cmd:
            cmd_block = f"""<div class="cmd-box">
              <code>{html.escape(fix_cmd)}</code>
              <button class="copy-btn" type="button" data-copy="{html.escape(fix_cmd)}">Copy</button>
            </div>"""

        search_blob = f"{name} {loc} {kind_s} {' '.join(issues)}".lower()
        fig_cards.append(
            f"""<article class="fig-card sev-{sev}" data-sev="{sev}" data-cb="{str(has_cb).lower()}" data-search="{html.escape(search_blob)}">
              <div class="thumb-wrap">{preview_html}</div>
              <div class="fig-body">
                <div class="fig-head">
                  <div>
                    <div class="fig-title"><code>{html.escape(name)}</code></div>
                    {f'<div class="fig-loc">{html.escape(loc)}</div>' if loc else ''}
                  </div>
                  <span class="sev-badge sev-{sev}">{sev.upper()}</span>
                </div>
                <div class="metrics-row">
                  <span><strong>Size:</strong> {html.escape(px_str)}</span>
                  <span><strong>Eff DPI:</strong> {html.escape(eff_dpi)}</span>
                  <span><strong>Meta DPI:</strong> {html.escape(meta_dpi)}</span>
                  <span><strong>Kind:</strong> {html.escape(kind_s)}</span>
                </div>
                <div class="tags-row">{issue_tags}</div>
                {f'<ul class="notes-list">{notes_html}</ul>' if notes_html else ''}
                <div class="rec-line"><strong>Action:</strong> {html.escape(str(f.get("recommended_action", "OK")))}</div>
                {cmd_block}
              </div>
            </article>"""
        )

    batch_cmd = report.get("batch_fix_command") or ""
    batch_block = ""
    if batch_cmd:
        batch_block = f"""<section class="panel">
          <div class="panel-title">Batch Fix Shortcut (Writes to Separate Output Directory)</div>
          <div class="cmd-box">
            <code>{html.escape(batch_cmd)}</code>
            <button class="copy-btn" type="button" data-copy="{html.escape(batch_cmd)}">Copy</button>
          </div>
        </section>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Scientific Figure Audit Report — agent-sci-media</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    :root {{
      --paper: {skin.paper};
      --paper-2: {skin.paper_2};
      --surface: {skin.surface};
      --ink: {skin.ink};
      --muted: {skin.muted};
      --rule: {skin.rule};
      --accent: {skin.accent};
      --accent-tint: {skin.accent_tint};
      --pass: #0F766E; --pass-bg: #E6F4F2;
      --warn: #B45309; --warn-bg: #FEF3C7;
      --fail: #B91C1C; --fail-bg: #FEE2E2;
      --font-sans: {FONT_SANS};
      --font-serif: {FONT_TITLE};
      --font-mono: {FONT_MONO};
    }}
    body {{
      font-family: var(--font-sans);
      background: var(--paper);
      color: var(--ink);
      line-height: 1.5;
      padding: 1.75rem 1.25rem 3.5rem;
    }}
    .wrap {{ max-width: 1180px; margin: 0 auto; }}
    header {{
      border-bottom: 2px solid var(--ink);
      padding-bottom: 1.15rem;
      margin-bottom: 1.25rem;
    }}
    .eyebrow {{
      font-family: var(--font-mono); font-size: 0.75rem; font-weight: 600;
      letter-spacing: 0.12em; text-transform: uppercase; color: var(--accent); margin-bottom: 0.35rem;
    }}
    h1 {{ font-family: var(--font-serif); font-size: 1.85rem; font-weight: 600; margin-bottom: 0.4rem; }}
    .sub {{ font-size: 0.88rem; color: var(--muted); word-break: break-all; }}
    .kpi-grid {{
      display: grid; grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 0.65rem; margin: 1.1rem 0 1.4rem;
    }}
    .kpi {{
      background: var(--surface); border: 1px solid var(--rule); border-radius: 6px; padding: 0.75rem 0.9rem;
    }}
    .kpi-v {{ font-family: var(--font-mono); font-size: 1.35rem; font-weight: 700; font-variant-numeric: tabular-nums; }}
    .kpi-v.pass {{ color: var(--pass); }}
    .kpi-v.warn {{ color: var(--warn); }}
    .kpi-v.fail {{ color: var(--fail); }}
    .kpi-k {{ font-size: 0.76rem; color: var(--muted); margin-top: 0.15rem; }}
    .panel {{
      background: var(--surface); border: 1px solid var(--rule); border-radius: 8px;
      padding: 1rem 1.15rem; margin-bottom: 1.2rem;
    }}
    .panel-title {{
      font-family: var(--font-mono); font-size: 0.78rem; font-weight: 700;
      letter-spacing: 0.08em; text-transform: uppercase; color: var(--muted); margin-bottom: 0.7rem;
    }}
    .cons-item {{
      border: 1px solid var(--rule); border-radius: 6px; padding: 0.65rem 0.85rem;
      background: var(--paper-2); margin-bottom: 0.55rem;
    }}
    .cons-item:last-child {{ margin-bottom: 0; }}
    .cons-top {{ display: flex; align-items: center; gap: 0.55rem; flex-wrap: wrap; font-size: 0.88rem; }}
    .cons-meta, .cons-affected {{ font-size: 0.8rem; color: var(--muted); margin-top: 0.25rem; }}
    .cons-ok {{
      background: var(--pass-bg); color: var(--pass); border: 1px solid #99D8D0;
      border-radius: 6px; padding: 0.65rem 0.9rem; font-size: 0.88rem; font-weight: 600;
    }}
    .toolbar {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 0.65rem; margin-bottom: 1rem;
    }}
    .filters {{ display: flex; gap: 0.45rem; flex-wrap: wrap; }}
    .f-btn {{
      border: 1px solid var(--rule); background: var(--surface); color: var(--ink);
      border-radius: 5px; padding: 0.35rem 0.75rem; font-family: var(--font-mono);
      font-size: 0.78rem; cursor: pointer;
    }}
    .f-btn.active {{ background: var(--ink); color: #fff; border-color: var(--ink); }}
    .search {{
      border: 1px solid var(--rule); background: var(--surface); color: var(--ink);
      border-radius: 5px; padding: 0.38rem 0.75rem; font-size: 0.85rem; width: 260px; max-width: 100%;
    }}
    .fig-list {{ display: flex; flex-direction: column; gap: 0.9rem; }}
    .fig-card {{
      display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 1rem;
      background: var(--surface); border: 1px solid var(--rule); border-radius: 8px;
      padding: 0.9rem; align-items: start;
    }}
    .fig-card.sev-fail {{ border-left: 4px solid var(--fail); }}
    .fig-card.sev-warn {{ border-left: 4px solid var(--warn); }}
    .fig-card.sev-pass {{ border-left: 4px solid var(--pass); }}
    .fig-card.hidden {{ display: none; }}
    .thumb-wrap {{
      background: var(--paper-2); border: 1px solid var(--rule); border-radius: 6px;
      height: 158px; display: flex; align-items: center; justify-content: center; overflow: hidden;
    }}
    .thumb-wrap img {{ max-width: 100%; max-height: 100%; object-fit: contain; display: block; }}
    .thumb-placeholder {{
      font-family: var(--font-mono); font-size: 0.76rem; color: var(--muted);
      text-align: center; font-weight: 600;
    }}
    .fig-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 0.75rem; margin-bottom: 0.45rem; }}
    .fig-title code {{ font-family: var(--font-mono); font-size: 0.9rem; font-weight: 700; word-break: break-all; }}
    .fig-loc {{ font-size: 0.78rem; color: var(--muted); }}
    .sev-badge {{
      font-family: var(--font-mono); font-size: 0.72rem; font-weight: 700;
      padding: 0.18rem 0.55rem; border-radius: 4px; flex-shrink: 0;
    }}
    .sev-badge.sev-pass {{ background: var(--pass-bg); color: var(--pass); }}
    .sev-badge.sev-warn {{ background: var(--warn-bg); color: var(--warn); }}
    .sev-badge.sev-fail {{ background: var(--fail-bg); color: var(--fail); }}
    .metrics-row {{
      display: flex; flex-wrap: wrap; gap: 0.85rem; font-size: 0.8rem;
      color: var(--muted); margin-bottom: 0.5rem; font-variant-numeric: tabular-nums;
    }}
    .tags-row {{ display: flex; flex-wrap: wrap; gap: 0.35rem; margin-bottom: 0.45rem; }}
    .tag {{
      font-family: var(--font-mono); font-size: 0.7rem; font-weight: 600;
      padding: 0.14rem 0.45rem; border-radius: 3px;
    }}
    .tag-pass {{ background: var(--pass-bg); color: var(--pass); }}
    .tag-warn {{ background: var(--warn-bg); color: var(--warn); }}
    .tag-fail {{ background: var(--fail-bg); color: var(--fail); }}
    .notes-list {{ margin: 0.3rem 0 0.45rem 1.1rem; font-size: 0.82rem; color: var(--muted); }}
    .rec-line {{ font-size: 0.82rem; margin-bottom: 0.45rem; }}
    .cmd-box {{
      display: flex; align-items: center; justify-content: space-between; gap: 0.6rem;
      background: #18202B; color: #E2E8F0; border-radius: 5px; padding: 0.45rem 0.65rem;
      font-family: var(--font-mono); font-size: 0.74rem; overflow-x: auto;
    }}
    .cmd-box code {{ white-space: pre-wrap; word-break: break-all; }}
    .copy-btn {{
      background: #2C3A4E; color: #F8FAFC; border: 1px solid #475569; border-radius: 4px;
      padding: 0.2rem 0.55rem; font-family: var(--font-mono); font-size: 0.7rem;
      cursor: pointer; flex-shrink: 0;
    }}
    .copy-btn:hover {{ background: #3D506B; }}
    @media (max-width: 780px) {{
      .kpi-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
      .fig-card {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div class="eyebrow">agent-sci-media · Interactive Zero-CDN Figure Audit Report (Read-Only)</div>
      <h1>Scientific Figure &amp; Consistency Triage</h1>
      <div class="sub">Target: <code>{html.escape(str(title_target))}</code> · Threshold: {params.get('target_dpi', 300)} DPI @ {params.get('print_width_cm', 15.0)} cm</div>
    </header>

    <section class="kpi-grid">
      <div class="kpi"><div class="kpi-v">{summary.get('total_raster', 0)}</div><div class="kpi-k">Raster Figures</div></div>
      <div class="kpi"><div class="kpi-v">{summary.get('total_vector', 0)}</div><div class="kpi-k">Vector Assets</div></div>
      <div class="kpi"><div class="kpi-v pass">{summary.get('pass', 0)}</div><div class="kpi-k">Pass</div></div>
      <div class="kpi"><div class="kpi-v warn">{summary.get('warn', 0)}</div><div class="kpi-k">Warn</div></div>
      <div class="kpi"><div class="kpi-v fail">{summary.get('fail', 0)}</div><div class="kpi-k">Fail</div></div>
      <div class="kpi"><div class="kpi-v {'pass' if c_score >= 85 else ('warn' if c_score >= 65 else 'fail')}">{c_score}/100</div><div class="kpi-k">Consistency Score</div></div>
    </section>

    <section class="panel">
      <div class="panel-title">Cross-Figure Manuscript Consistency Diagnostics</div>
      {''.join(cons_cards)}
    </section>

    {batch_block}

    <div class="toolbar">
      <div class="filters" role="group" aria-label="Filter figures">
        <button class="f-btn active" type="button" data-filter="all">All ({len(report.get('findings') or [])})</button>
        <button class="f-btn" type="button" data-filter="fail">Fail ({summary.get('fail', 0)})</button>
        <button class="f-btn" type="button" data-filter="warn">Warn ({summary.get('warn', 0)})</button>
        <button class="f-btn" type="button" data-filter="pass">Pass ({summary.get('pass', 0)})</button>
        <button class="f-btn" type="button" data-filter="cb">Colorblind Risk ({len(consistency.get('colorblind_flagged') or [])})</button>
      </div>
      <input class="search" id="fig-search" type="search" placeholder="Filter by filename, issue, or kind...">
    </div>

    <main class="fig-list" id="fig-list">
      {''.join(fig_cards)}
    </main>
  </div>

  <script>
    (function () {{
      "use strict";
      var active = "all";
      var buttons = document.querySelectorAll(".f-btn");
      var cards = document.querySelectorAll(".fig-card");
      var search = document.getElementById("fig-search");
      function apply() {{
        var q = (search.value || "").trim().toLowerCase();
        for (var i = 0; i < cards.length; i++) {{
          var c = cards[i];
          var sev = c.getAttribute("data-sev");
          var cb = c.getAttribute("data-cb") === "true";
          var hay = c.getAttribute("data-search") || "";
          var okFilter = active === "all" || (active === "cb" ? cb : sev === active);
          var okSearch = !q || hay.indexOf(q) !== -1;
          c.classList.toggle("hidden", !(okFilter && okSearch));
        }}
      }}
      for (var b = 0; b < buttons.length; b++) {{
        buttons[b].addEventListener("click", function () {{
          active = this.getAttribute("data-filter");
          for (var j = 0; j < buttons.length; j++) buttons[j].classList.toggle("active", buttons[j] === this);
          apply();
        }});
      }}
      search.addEventListener("input", apply);
      document.addEventListener("click", function (ev) {{
        var btn = ev.target.closest(".copy-btn");
        if (!btn) return;
        var txt = btn.getAttribute("data-copy") || "";
        if (navigator.clipboard) navigator.clipboard.writeText(txt).catch(function () {{}});
        var old = btn.textContent;
        btn.textContent = "Copied";
        setTimeout(function () {{ btn.textContent = old; }}, 1200);
      }});
    }})();
  </script>
</body>
</html>
"""
