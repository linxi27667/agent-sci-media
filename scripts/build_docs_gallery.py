"""Generate the zero-CDN GitHub Pages SVG template gallery (`docs/index.html`).

Renders all 10 built-in publication vector diagram templates directly through
`agent_sci_media.diagram.templates.render_template_svg` so every SVG in the
gallery is real, verified output from the package itself.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

from agent_sci_media import __version__
from agent_sci_media.diagram.svg_primitives import check_svg_geometry
from agent_sci_media.diagram.templates import TEMPLATE_CATALOG, render_template_svg
from agent_sci_media.diagram.themes import FONT_MONO, FONT_SANS, FONT_TITLE, get_skin

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
DOCS_DIR = REPO_ROOT / "docs"

GALLERY_ITEMS: list[tuple[str, str, str, str]] = [
    ("architecture", "arch_example.json", "systems", "Multi-tier hub, modules, and structured protocol bus bar"),
    ("flowchart", "flowchart_example.json", "systems", "LR/TB process pipeline with decision diamond and retry/skip arcs"),
    ("layered_stack", "layered_example.json", "systems", "Horizontal HW/SW stack with cross-cutting security & telemetry rails"),
    ("comparison_matrix", "matrix_example.json", "systems", "Rule-based editorial matrix with Harvey-ball ratings and focal column"),
    ("timing_wave", "timing_wave_example.json", "engineering", "Multi-channel SPI/I2C/UART/PWM waveforms, clock edges & bus blocks"),
    ("hardware_topology", "hardware_topology_example.json", "engineering", "Power tree, electrical isolation barriers, peripheral buses & rail budget"),
    ("metric_chart", "metric_chart_example.json", "engineering", "Vector grouped-bar & line charts with error bars, reference line & best callouts"),
    ("roadmap", "roadmap_example.json", "engineering", "Phase-grouped Gantt progress bars, checkpoint line & milestone track"),
    ("state_machine", "state_machine_example.json", "academic", "Initial/final/fault states, entry compartments, self-loops & guarded transitions"),
    ("ablation_table", "ablation_table_example.json", "academic", "Booktabs/IEEE statistical table with cmidrules, bold best, underline 2nd & delta badges"),
]


def build_gallery_html(skin_name: str = "academic") -> str:
    skin = get_skin(skin_name)
    cards_html: list[str] = []

    for idx, (tpl_name, example_file, category, tagline) in enumerate(GALLERY_ITEMS, start=1):
        spec_path = EXAMPLES_DIR / example_file
        spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
        # Unique slug prefix per gallery card guarantees zero duplicate SVG <defs> IDs on one page
        spec["slug"] = f"gal-{idx:02d}-{tpl_name.replace('_', '-')}"
        svg_text, warnings = render_template_svg(tpl_name, spec, skin)
        geom = check_svg_geometry(svg_text)
        if not geom["passed"]:
            raise RuntimeError(f"Gallery template '{tpl_name}' failed geometry check: {geom['issues']}")

        meta = TEMPLATE_CATALOG[tpl_name]
        vb = geom["viewbox"]
        spec_pretty = json.dumps(spec, ensure_ascii=False, indent=2)
        cli_cmd = (
            f"uv run agent-sci-media diagram examples/{example_file} "
            f"--out-dir outputs/diagrams --skin {skin_name} --dpi 300"
        )
        cat_label = {
            "systems": "Systems & Workflows",
            "engineering": "Engineering & Hardware",
            "academic": "Academic & Stats (v0.3)",
        }[category]

        cards_html.append(
            f"""      <article class="card" data-category="{html.escape(category)}" data-template="{html.escape(tpl_name)}">
        <div class="card-head">
          <div>
            <div class="card-kicker">{idx:02d} · {html.escape(cat_label)}</div>
            <h2><code>{html.escape(tpl_name)}</code> — {html.escape(meta['title'])}</h2>
            <p class="card-desc">{html.escape(tagline)}</p>
          </div>
          <div class="card-badges">
            <span class="badge">{int(vb[0])}×{int(vb[1])} px</span>
            <span class="badge badge-ok">0 diagonal · XML valid</span>
          </div>
        </div>
        <div class="svg-stage">
          {svg_text}
        </div>
        <div class="card-foot">
          <div class="cli-row"><code>{html.escape(cli_cmd)}</code></div>
          <details class="spec-details">
            <summary>Inspect JSON Spec (<code>examples/{html.escape(example_file)}</code>)</summary>
            <pre><code>{html.escape(spec_pretty)}</code></pre>
          </details>
        </div>
      </article>"""
        )

    assert len(GALLERY_ITEMS) == len(TEMPLATE_CATALOG), (
        f"Gallery covers {len(GALLERY_ITEMS)} templates, catalog has {len(TEMPLATE_CATALOG)}"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>agent-sci-media v{html.escape(__version__)} — Publication Vector Diagram Gallery</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    :root {{
      --paper: {skin.paper};
      --paper-2: {skin.paper_2};
      --surface: {skin.surface};
      --ink: {skin.ink};
      --muted: {skin.muted};
      --soft: {skin.soft};
      --rule: {skin.rule};
      --rule-solid: {skin.rule_solid};
      --accent: {skin.accent};
      --accent-tint: {skin.accent_tint};
      --link: {skin.link};
      --font-sans: {FONT_SANS};
      --font-serif: {FONT_TITLE};
      --font-mono: {FONT_MONO};
    }}
    body {{
      font-family: var(--font-sans);
      background: var(--paper);
      color: var(--ink);
      line-height: 1.55;
      padding: 2rem 1.5rem 4rem;
    }}
    .wrap {{
      max-width: 1200px;
      margin: 0 auto;
    }}
    .hero {{
      border-bottom: 2px solid var(--ink);
      padding-bottom: 1.5rem;
      margin-bottom: 1.5rem;
    }}
    .eyebrow {{
      font-family: var(--font-mono);
      font-size: 0.78rem;
      letter-spacing: 0.14em;
      text-transform: uppercase;
      color: var(--accent);
      font-weight: 600;
      margin-bottom: 0.45rem;
    }}
    .hero h1 {{
      font-family: var(--font-serif);
      font-size: clamp(1.85rem, 3vw, 2.5rem);
      font-weight: 600;
      line-height: 1.18;
      margin-bottom: 0.65rem;
    }}
    .hero p {{
      color: var(--muted);
      max-width: 78ch;
      font-size: 0.96rem;
    }}
    .stats-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.75rem;
      margin-top: 1rem;
    }}
    .stat {{
      background: var(--surface);
      border: 1px solid var(--rule);
      border-radius: 6px;
      padding: 0.45rem 0.85rem;
      font-family: var(--font-mono);
      font-size: 0.8rem;
      color: var(--ink);
    }}
    .stat strong {{
      color: var(--accent);
    }}
    .toolbar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.75rem;
      margin-bottom: 1.5rem;
    }}
    .filters {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
    }}
    .filter-btn {{
      border: 1px solid var(--rule-solid);
      background: var(--surface);
      color: var(--ink);
      border-radius: 6px;
      padding: 0.4rem 0.85rem;
      font-family: var(--font-mono);
      font-size: 0.8rem;
      cursor: pointer;
    }}
    .filter-btn.active {{
      background: var(--accent-tint);
      border-color: var(--accent);
      color: var(--accent);
      font-weight: 600;
    }}
    .repo-links {{
      display: flex;
      gap: 0.75rem;
      font-family: var(--font-mono);
      font-size: 0.82rem;
    }}
    .repo-links a {{
      color: var(--link);
      text-decoration: none;
      border-bottom: 1px solid transparent;
    }}
    .repo-links a:hover {{
      border-bottom-color: var(--link);
    }}
    .gallery {{
      display: flex;
      flex-direction: column;
      gap: 1.5rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--rule);
      border-radius: 8px;
      overflow: hidden;
    }}
    .card.hidden {{
      display: none;
    }}
    .card-head {{
      padding: 1rem 1.25rem;
      border-bottom: 1px solid var(--rule);
      background: var(--paper-2);
      display: flex;
      flex-wrap: wrap;
      align-items: flex-start;
      justify-content: space-between;
      gap: 0.75rem;
    }}
    .card-kicker {{
      font-family: var(--font-mono);
      font-size: 0.72rem;
      letter-spacing: 0.1em;
      text-transform: uppercase;
      color: var(--muted);
      margin-bottom: 0.2rem;
    }}
    .card-head h2 {{
      font-size: 1.05rem;
      font-weight: 600;
      color: var(--ink);
    }}
    .card-head h2 code {{
      font-family: var(--font-mono);
      color: var(--accent);
      font-size: 0.96rem;
    }}
    .card-desc {{
      font-size: 0.86rem;
      color: var(--soft);
      margin-top: 0.2rem;
    }}
    .card-badges {{
      display: flex;
      gap: 0.45rem;
      flex-wrap: wrap;
    }}
    .badge {{
      font-family: var(--font-mono);
      font-size: 0.72rem;
      padding: 0.2rem 0.55rem;
      border-radius: 4px;
      border: 1px solid var(--rule-solid);
      background: var(--surface);
      color: var(--soft);
      white-space: nowrap;
    }}
    .badge-ok {{
      border-color: var(--accent);
      background: var(--accent-tint);
      color: var(--accent);
      font-weight: 600;
    }}
    .svg-stage {{
      padding: 1.25rem;
      background: var(--paper);
      overflow-x: auto;
    }}
    .svg-stage svg {{
      display: block;
      max-width: 100%;
      height: auto;
      margin: 0 auto;
    }}
    .card-foot {{
      padding: 0.85rem 1.25rem;
      border-top: 1px solid var(--rule);
      background: var(--surface);
      display: flex;
      flex-direction: column;
      gap: 0.55rem;
    }}
    .cli-row {{
      font-family: var(--font-mono);
      font-size: 0.78rem;
      background: var(--paper-2);
      border: 1px solid var(--rule);
      border-radius: 4px;
      padding: 0.45rem 0.7rem;
      overflow-x: auto;
      color: var(--ink);
    }}
    .spec-details summary {{
      cursor: pointer;
      font-family: var(--font-mono);
      font-size: 0.78rem;
      color: var(--link);
    }}
    .spec-details pre {{
      margin-top: 0.5rem;
      padding: 0.75rem;
      background: var(--paper-2);
      border: 1px solid var(--rule);
      border-radius: 4px;
      overflow-x: auto;
      font-family: var(--font-mono);
      font-size: 0.75rem;
      line-height: 1.45;
      max-height: 320px;
    }}
    footer {{
      margin-top: 2.5rem;
      padding-top: 1rem;
      border-top: 1px solid var(--rule);
      color: var(--muted);
      font-size: 0.82rem;
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      gap: 0.75rem;
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="hero">
      <div class="eyebrow">agent-sci-media v{html.escape(__version__)} · Zero-CDN Live Vector Gallery</div>
      <h1>Publication-Grade Scientific Vector Diagram Templates</h1>
      <p>
        Every diagram below is a live, accessible standalone SVG rendered directly by
        <code>agent-sci-media</code> with the <code>{html.escape(skin_name)}</code> skin — zero external CDNs,
        zero third-party fonts, WCAG ≥ 4.5:1 contrast, 4 px structural grid, and 300/600 DPI PNG export ready for IEEE, Nature, and thesis manuscripts.
      </p>
      <div class="stats-row">
        <div class="stat"><strong>10</strong> Built-In Templates</div>
        <div class="stat"><strong>6</strong> Contrast-Verified Skins</div>
        <div class="stat"><strong>9</strong> Stdio MCP Tools</div>
        <div class="stat"><strong>.docx / .tex</strong> Full-Manuscript Auditor</div>
        <div class="stat"><strong>Zero-CDN</strong> Offline Safe</div>
      </div>
    </header>

    <div class="toolbar">
      <div class="filters" role="tablist" aria-label="Filter templates by category">
        <button class="filter-btn active" data-filter="all" type="button">All (10)</button>
        <button class="filter-btn" data-filter="systems" type="button">Systems &amp; Workflows (4)</button>
        <button class="filter-btn" data-filter="engineering" type="button">Engineering (4)</button>
        <button class="filter-btn" data-filter="academic" type="button">Academic &amp; Stats (2)</button>
      </div>
      <div class="repo-links">
        <a href="https://github.com/linxi27667/agent-sci-media">GitHub Repository</a>
        <a href="https://github.com/linxi27667/agent-sci-media/releases">Releases</a>
      </div>
    </div>

    <main class="gallery" id="gallery">
{chr(10).join(cards_html)}
    </main>

    <footer>
      <span>Generated offline by <code>scripts/build_docs_gallery.py</code> using <code>agent-sci-media</code> v{html.escape(__version__)}.</span>
      <span>MIT License · Honest Backend &amp; Accessible SVG Contract</span>
    </footer>
  </div>

  <script>
    (function () {{
      "use strict";
      var buttons = document.querySelectorAll(".filter-btn");
      var cards = document.querySelectorAll(".card");
      for (var i = 0; i < buttons.length; i++) {{
        buttons[i].addEventListener("click", function () {{
          var cat = this.getAttribute("data-filter");
          for (var b = 0; b < buttons.length; b++) {{
            buttons[b].classList.toggle("active", buttons[b] === this);
          }}
          for (var c = 0; c < cards.length; c++) {{
            var show = cat === "all" || cards[c].getAttribute("data-category") === cat;
            cards[c].classList.toggle("hidden", !show);
          }}
        }});
      }}
    }})();
  </script>
</body>
</html>
"""


def main() -> int:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")
    out_html = DOCS_DIR / "index.html"
    out_html.write_text(build_gallery_html("academic"), encoding="utf-8")
    print(f"Wrote {out_html} ({out_html.stat().st_size} bytes, {len(GALLERY_ITEMS)} templates)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
