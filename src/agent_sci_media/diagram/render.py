"""Diagram spec loader, self-contained HTML wrapper, SVG export, and PNG rasterizer routing."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from agent_sci_media.backends import find_browser_executable, probe_rasterizers
from agent_sci_media.diagram.svg_primitives import check_svg_geometry, sanitize_slug, xml_esc
from agent_sci_media.diagram.templates import render_template_svg
from agent_sci_media.diagram.themes import (
    FONT_MONO,
    FONT_SANS,
    FONT_TITLE,
    GOOGLE_FONTS_LINK,
    Skin,
    get_skin,
    validate_skin_contrast,
)


def _wrap_html(
    svg: str,
    *,
    title: str,
    template: str,
    skin: Skin,
    view_w: int,
    font_source: str = "system",
) -> str:
    """Wrap inline SVG in a self-contained editorial HTML document (offline by default)."""
    font_link = f'  <link href="{GOOGLE_FONTS_LINK}" rel="stylesheet">\n' if font_source == "web" else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{xml_esc(title)}</title>
{font_link}  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    :root {{
      --color-paper: {skin.paper};
      --color-ink: {skin.ink};
      --color-muted: {skin.muted};
      --color-accent: {skin.accent};
      --font-sans: {FONT_SANS};
      --font-serif: {FONT_TITLE};
      --font-mono: {FONT_MONO};
    }}
    body {{
      font-family: var(--font-sans);
      background: var(--color-paper);
      color: var(--color-ink);
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 2.5rem 2rem;
    }}
    .frame {{ max-width: {max(1024, view_w + 64)}px; width: 100%; }}
    .eyebrow {{
      font-family: var(--font-mono);
      font-size: 0.72rem;
      font-weight: 500;
      letter-spacing: 0.16em;
      text-transform: uppercase;
      color: var(--color-muted);
      margin-bottom: 0.4rem;
    }}
    h1 {{
      font-family: var(--font-serif);
      font-size: 1.75rem;
      font-weight: 400;
      line-height: 1.2;
      color: var(--color-ink);
      margin-bottom: 1.25rem;
    }}
    .diagram-container {{ width: 100%; overflow-x: auto; }}
    svg {{ width: 100%; min-width: {view_w}px; display: block; }}
    @media print {{
      body {{ padding: 0; }}
      .diagram-container {{ overflow-x: visible; }}
      svg {{ min-width: 0; }}
    }}
  </style>
</head>
<body>
  <div class="frame">
    <p class="eyebrow">{xml_esc(template)} · {xml_esc(skin.name)} · agent-sci-media</p>
    <h1>{xml_esc(title)}</h1>
    <div class="diagram-container">
      {svg}
    </div>
  </div>
</body>
</html>
"""


def _rasterize_with_playwright(html_path: Path, png_path: Path, *, width: int, height: int, scale: float) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(device_scale_factor=scale)
            page.goto(html_path.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts ? document.fonts.ready : Promise.resolve()")
            svg = page.locator("svg").first
            svg.evaluate(
                f"""el => {{
                    for (const [axis, size] of [['width', {width}], ['height', {height}]])
                        for (const prefix of ['', 'min-', 'max-'])
                            el.style.setProperty(prefix + axis, size + 'px', 'important');
                    for (let a = el.parentElement; a; a = a.parentElement)
                        a.style.setProperty('overflow', 'visible', 'important');
                }}"""
            )
            svg.screenshot(path=str(png_path), omit_background=False)
        finally:
            browser.close()


def _rasterize_with_browser_cli(
    browser_exe: Path,
    svg_text: str,
    png_path: Path,
    *,
    width: int,
    height: int,
    scale: float,
    paper: str,
) -> None:
    """Headless Edge/Chrome fallback with isolated user-data-dir and exact canvas cropping."""
    with tempfile.TemporaryDirectory(prefix="sci_media_edge_") as tmp:
        tmp_dir = Path(tmp)
        raw_shot = tmp_dir / "raw.png"
        render_html = tmp_dir / "render.html"
        profile_dir = tmp_dir / "profile"
        profile_dir.mkdir(exist_ok=True)

        # Render SVG at exact 0,0 origin with generous viewport height to avoid scrollbar clipping
        render_html.write_text(
            f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><style>
html, body {{ margin: 0; padding: 0; background: {paper}; overflow: hidden; width: {width}px; height: {height}px; }}
svg {{ display: block; width: {width}px; height: {height}px; }}
</style></head>
<body>{svg_text}</body></html>""",
            encoding="utf-8",
        )

        # Add small height cushion so Chromium never trims bottom border; crop cleanly afterward
        win_w = width + 40
        win_h = height + 120
        cmd = [
            str(browser_exe),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--hide-scrollbars",
            f"--user-data-dir={profile_dir}",
            f"--force-device-scale-factor={scale:.3f}",
            f"--window-size={win_w},{win_h}",
            f"--screenshot={raw_shot}",
            render_html.resolve().as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        if not raw_shot.is_file():
            raise RuntimeError(
                f"Headless browser screenshot failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
            )
        target_w = max(1, int(round(width * scale)))
        target_h = max(1, int(round(height * scale)))
        with Image.open(raw_shot) as shot:
            rgb = shot.convert("RGB")
            crop_w = min(rgb.width, target_w)
            crop_h = min(rgb.height, target_h)
            cropped = rgb.crop((0, 0, crop_w, crop_h))
            if cropped.size != (target_w, target_h):
                canvas = Image.new("RGB", (target_w, target_h), paper)
                canvas.paste(cropped, (0, 0))
                cropped = canvas
            cropped.save(png_path, format="PNG")


def _rasterize_with_cairosvg(svg_text: str, png_path: Path, *, scale: float) -> None:
    import cairosvg

    cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=str(png_path), scale=scale)


def _stamp_png_dpi(png_path: Path, target_dpi: int) -> tuple[int, int]:
    with Image.open(png_path) as im:
        size = im.size
        im.save(png_path, format="PNG", dpi=(int(target_dpi), int(target_dpi)), optimize=True)
    return size


def load_spec_file(spec_path: str | Path) -> dict[str, Any]:
    path = Path(spec_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Diagram spec file not found: {path}")
    raw = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() in (".yaml", ".yml"):
        data = yaml.safe_load(raw)
    else:
        data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Diagram spec must be a JSON/YAML object.")
    return data


def render_diagram(
    spec: dict[str, Any],
    out_dir: str | Path,
    *,
    template: str | None = None,
    skin_name: str | None = None,
    dpi: int = 300,
    export_png: bool = True,
    font_source: str = "system",
    rasterizer: str = "auto",
) -> dict[str, Any]:
    """Render a diagram spec dict into .html, standalone .svg, and optionally high-DPI .png."""
    tpl = str(template or spec.get("template") or "architecture").strip().lower()
    skin = get_skin(str(skin_name or spec.get("skin") or "editorial"))
    contrast_report = validate_skin_contrast(skin)
    slug = sanitize_slug(str(spec.get("slug") or spec.get("title") or tpl))
    title = str(spec.get("title") or tpl)

    svg_text, warnings = render_template_svg(tpl, spec, skin)
    geom = check_svg_geometry(svg_text)
    if not geom["passed"]:
        warnings.append(f"SVG geometry check issues: {'; '.join(geom['issues'])}")

    vb_w = int(round(geom["viewbox"][0])) or 960
    vb_h = int(round(geom["viewbox"][1])) or 600

    out_root = Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    html_path = out_root / f"{slug}.html"
    svg_path = out_root / f"{slug}.svg"
    png_path = out_root / f"{slug}.png"

    html_doc = _wrap_html(
        svg_text,
        title=title,
        template=tpl,
        skin=skin,
        view_w=vb_w,
        font_source=font_source,
    )
    html_path.write_text(html_doc, encoding="utf-8")
    svg_path.write_text(svg_text, encoding="utf-8")

    # Convert CSS 96 DPI units into target print DPI (e.g., 300 -> 3.125x, capped safely at 4.0x for huge canvases)
    raw_scale = max(1.0, float(dpi) / 96.0)
    scale = min(4.0, raw_scale) if vb_w <= 1400 else min(3.0, raw_scale)
    if scale < raw_scale:
        warnings.append(
            f"Raster scale capped from {raw_scale:.2f}x to {scale:.2f}x for canvas width {vb_w}px (PNG metadata still stamped at {dpi} DPI)."
        )

    rasterizer_used: str | None = None
    png_size: tuple[int, int] | None = None
    actual_png: str | None = None
    if export_png:
        probe = probe_rasterizers()
        attempts: list[str] = (
            list(probe["available"]) if rasterizer == "auto" else [rasterizer]
        )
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
                + ("; ".join(errors) if errors else "No rasterizer (Playwright/Edge/Chrome/CairoSVG) detected.")
            )

    return {
        "slug": slug,
        "template": tpl,
        "skin": skin.name,
        "contrast": contrast_report,
        "font_source": font_source,
        "html_path": str(html_path),
        "svg_path": str(svg_path),
        "png_path": actual_png,
        "png_dpi": dpi if actual_png else None,
        "png_size": list(png_size) if png_size else None,
        "rasterizer_used": rasterizer_used,
        "raster_scale": round(scale, 3) if actual_png else None,
        "geometry_check": geom,
        "warnings": warnings,
    }


def render_diagram_from_file(
    spec_path: str | Path,
    out_dir: str | Path,
    **kwargs: Any,
) -> dict[str, Any]:
    spec = load_spec_file(spec_path)
    return render_diagram(spec, out_dir, **kwargs)
