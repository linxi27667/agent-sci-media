"""Generate the zero-CDN GitHub Pages SVG template & CSV plot gallery (`docs/index.html`).

Renders all 10 built-in publication vector diagram templates and all 4 zero-matplotlib
`plot-csv` publication chart compilers directly through `agent_sci_media` so every SVG
in the gallery is real, verified output from the package itself.
"""

from __future__ import annotations

import html
import json
import tempfile
from pathlib import Path

from agent_sci_media import __version__
from agent_sci_media.diagram.svg_primitives import check_svg_geometry
from agent_sci_media.diagram.templates import TEMPLATE_CATALOG, render_template_svg
from agent_sci_media.diagram.themes import FONT_MONO, FONT_SANS, FONT_TITLE, get_skin
from agent_sci_media.plot_csv import render_csv_plot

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
    ("hardware_block_diagram", "hardware_block_diagram_example.json", "engineering", "Central MCU/SoC core surrounded by power, memory & isolated fieldbus banks"),
    ("protocol_sequence", "protocol_sequence_example.json", "engineering", "Participant lifelines, activation bars, numbered sync/async/self arrows & phase bands"),
    ("confusion_matrix", "confusion_matrix_example.json", "academic", "Standalone N×N confusion matrix with perceptual ramp, WCAG auto-ink & F1 strip"),
    ("ablation_bars", "ablation_bars_example.json", "academic", "Ablation study bar chart with baseline rule, ±std whiskers & signed delta badges"),
]

PLOT_CSV_GALLERY_ITEMS: list[dict[str, object]] = [
    {
        "kind": "line",
        "file": "plot_line_ci_example.csv",
        "title": "Training Convergence With ±1σ Confidence Bands",
        "subtitle": "Okabe-Ito colorblind-safe palette · wide CSV auto-paired *_err columns · zero matplotlib",
        "x_label": "Training Epoch",
        "y_label": "Validation Accuracy (%)",
        "palette": "okabe-ito",
        "error_style": "band",
        "ref_y": 90.0,
        "ref_label": "Target 90%",
    },
    {
        "kind": "bar",
        "file": "plot_bar_sig_example.csv",
        "title": "Cross-Benchmark Grouped Bar Comparison With Significance Brackets",
        "subtitle": "IEEE palette · error whiskers + orthogonal statistical significance annotations",
        "x_label": "Evaluation Benchmark",
        "y_label": "F1 Score (%)",
        "palette": "ieee",
        "significance": [
            "Bench-A:Baseline:Ours_Hybrid:***",
            "Bench-B:Dense_CNN:Ours_Hybrid:**",
            "Bench-C:Baseline:Ours_Hybrid:***",
            "Bench-D:Dense_CNN:Ours_Hybrid:**",
        ],
    },
    {
        "kind": "scatter",
        "file": "plot_pareto_example.csv",
        "title": "Accuracy vs. Inference Latency Pareto Frontier",
        "subtitle": "Automatic non-dominated frontier computation (max-y, min-x) with collision-nudged callouts",
        "x_label": "Inference Latency (ms)",
        "y_label": "Top-1 Accuracy (%)",
        "palette": "okabe-ito",
        "pareto": "max-y,min-x",
    },
    {
        "kind": "heatmap",
        "file": "plot_heatmap_example.csv",
        "title": "4-Class Diagnostic Confusion Matrix (Row-Normalized)",
        "subtitle": "Perceptual teal colormap with WCAG auto-contrast cell annotations & numeric colorbar",
        "x_label": "Predicted Class",
        "y_label": "True Class",
        "palette": "okabe-ito",
        "colormap": "teal",
        "normalize_rows": True,
    },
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

    with tempfile.TemporaryDirectory(prefix="asm_gallery_plots_") as tmp_plot_dir:
        for p_idx, pcfg in enumerate(PLOT_CSV_GALLERY_ITEMS, start=len(GALLERY_ITEMS) + 1):
            csv_file = str(pcfg["file"])
            kind = str(pcfg["kind"])
            p_slug = f"gal-{p_idx:02d}-plot-{kind}"
            p_res = render_csv_plot(
                data_path=EXAMPLES_DIR / csv_file,
                out_dir=tmp_plot_dir,
                kind=kind,
                title=str(pcfg["title"]),
                subtitle=str(pcfg["subtitle"]),
                slug=p_slug,
                x_label=str(pcfg["x_label"]),
                y_label=str(pcfg["y_label"]),
                palette=str(pcfg["palette"]),
                skin_name=skin_name,
                error_style=str(pcfg.get("error_style", "band")),
                significance=pcfg.get("significance"),  # type: ignore[arg-type]
                pareto=str(pcfg.get("pareto", "max-y,min-x")),
                colormap=str(pcfg.get("colormap", "auto")),
                normalize_rows=bool(pcfg.get("normalize_rows", False)),
                ref_y=pcfg.get("ref_y"),  # type: ignore[arg-type]
                ref_label=str(pcfg.get("ref_label", "")),
                export_png=False,
            )
            geom = p_res["geometry_check"]
            if not geom["passed"]:
                raise RuntimeError(f"Gallery plot-csv '{kind}' failed geometry check: {geom['issues']}")
            svg_text = Path(p_res["svg_path"]).read_text(encoding="utf-8")
            vb = geom["viewbox"]
            csv_preview = (EXAMPLES_DIR / csv_file).read_text(encoding="utf-8-sig").strip()
            cli_cmd = (
                f"uv run agent-sci-media plot-csv examples/{csv_file} --kind {kind} "
                f"--palette {pcfg['palette']} --skin {skin_name} --out-dir outputs/plots --dpi 300"
            )
            cards_html.append(
                f"""      <article class="card" data-category="plots" data-template="plot-csv-{html.escape(kind)}">
        <div class="card-head">
          <div>
            <div class="card-kicker">{p_idx:02d} · Direct CSV-to-SVG Plot Compiler (v0.4 · Zero Matplotlib)</div>
            <h2><code>plot-csv --kind {html.escape(kind)}</code> — {html.escape(str(pcfg['title']))}</h2>
            <p class="card-desc">{html.escape(str(pcfg['subtitle']))}</p>
          </div>
          <div class="card-badges">
            <span class="badge">{int(vb[0])}×{int(vb[1])} px</span>
            <span class="badge badge-ok">Colorblind-Safe · XML valid</span>
          </div>
        </div>
        <div class="svg-stage">
          {svg_text}
        </div>
        <div class="card-foot">
          <div class="cli-row"><code>{html.escape(cli_cmd)}</code></div>
          <details class="spec-details">
            <summary>Inspect Raw CSV Data (<code>examples/{html.escape(csv_file)}</code>)</summary>
            <pre><code>{html.escape(csv_preview)}</code></pre>
          </details>
        </div>
      </article>"""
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
        <div class="stat"><strong>14</strong> Vector Templates</div>
        <div class="stat"><strong>4</strong> CSV Plot Compilers (v0.4)</div>
        <div class="stat"><strong>4</strong> Journal Preflight Presets</div>
        <div class="stat"><strong>11</strong> Stdio MCP Tools</div>
        <div class="stat"><strong>Zero-CDN</strong> Offline Safe</div>
      </div>
    </header>

    <div class="toolbar">
      <div class="filters" role="tablist" aria-label="Filter templates by category">
        <button class="filter-btn active" data-filter="all" type="button">All (18)</button>
        <button class="filter-btn" data-filter="plots" type="button">Data Plots · plot-csv (4)</button>
        <button class="filter-btn" data-filter="systems" type="button">Systems &amp; Workflows (4)</button>
        <button class="filter-btn" data-filter="engineering" type="button">Engineering (6)</button>
        <button class="filter-btn" data-filter="academic" type="button">Academic &amp; Stats (4)</button>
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
    print(
        f"Wrote {out_html} ({out_html.stat().st_size} bytes, "
        f"{len(GALLERY_ITEMS)} templates + {len(PLOT_CSV_GALLERY_ITEMS)} plot-csv charts)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
