# agent-sci-media

AI-native scientific figure toolkit built for theses, papers, and technical reports:

1. **Multi-Backend Super-Resolution & Deblurring (`enhance` / `batch-enhance`)**:
   Routes automatically across `realesrgan-ncnn-vulkan` → local PyTorch `Real-ESRGAN` → OpenCV classical fallback → always-available Pillow/NumPy classical fallback (luminance-only Richardson-Lucy Gaussian deconvolution + Lanczos resampling + gentle unsharp mask).
   **Strict honesty contract**: every CLI, manifest, contact sheet, and MCP response reports `backend_used`, `is_ai_super_resolution`, and `fallback_reason`. Classical fallbacks never masquerade as neural AI super-resolution.
2. **Publication-Grade Vector Diagram Generator (`diagram`)**:
   Generates self-contained offline-ready `.html`, accessible XML-valid standalone `.svg`, and 300/600 DPI `.png` (via auto-detected Playwright, Edge/Chrome headless, or CairoSVG) from compact JSON/YAML specs. Built-in templates: `architecture`, `flowchart`, `layered_stack`, `comparison_matrix`.
3. **Read-Only Paper Figure Auditor (`audit`)**:
   Scans a figure directory without modifying a single byte inside it. Reports pixel sizes, embedded DPI metadata, effective DPI at print width (`a4-body`, `ieee-single`, `nature-double`, etc.), aspect ratios, photo/diagram-aware sharpness metrics (Laplacian variance, Tenengrad Sobel energy, p95 edge sharpness, FFT high-frequency ratio), severity flags, and copy-pasteable fix commands.
4. **Stdio MCP Server (`agent-sci-media mcp`)**:
   Zero-SDK JSON-RPC 2.0 MCP server exposing `list_backends`, `get_image_metrics`, `audit_images`, `enhance_image`, `batch_enhance_images`, `list_diagram_templates`, and `render_diagram`.

## Quick Start (`uv`)

```bash
uv sync --extra dev

# 1. Inspect available SR backends & PNG rasterizers
uv run agent-sci-media backends

# 2. Audit a thesis figure directory (strictly read-only)
uv run agent-sci-media audit path/to/figs --preset a4-body --target-dpi 300 --out-md audit.md --out-json audit.json

# 3. Enhance one blurry/low-res figure with 300 DPI metadata & ROI contact sheet
uv run agent-sci-media enhance path/to/fig.jpg --out enhanced/fig.png --scale 2 --dpi 300 --format png

# 4. Batch enhance a folder into a separate directory
uv run agent-sci-media batch-enhance path/to/figs --out-dir enhanced/ --recursive --scale 2 --dpi 300

# 5. Render a publication vector diagram (HTML + SVG + 300 DPI PNG)
uv run agent-sci-media diagram examples/arch_example.json --out-dir outputs/diagrams --skin academic --dpi 300

# 6. Run stdio MCP server
uv run agent-sci-media mcp
```

## Optional Backends

- **OpenCV classical fallback**: `uv sync --extra opencv`
- **PyTorch Real-ESRGAN**: `uv sync --extra realesrgan` (place local `.pth` weights under `./weights/` or `AGENT_SCI_MEDIA_MODELS_DIR`; no silent huge downloads)
- **Lightweight NCNN Vulkan binary**: install `realesrgan-ncnn-vulkan` on `PATH` or set `REALESRGAN_NCNN_BIN` with sibling `models/*.param` + `*.bin`
- **Playwright / CairoSVG rasterizers**: `uv sync --extra raster` (even without them, local Edge/Chrome/Chromium headless is auto-detected)

## Quality Gates

```bash
uv run ruff check src tests
uv run python -m pytest -v
```

## License & Attributions

Released under the **MIT License** (see [LICENSE](LICENSE)).

Architectural ideas and design references gratefully acknowledged:

- **[Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN)** (BSD-3-Clause, Copyright (c) 2021 Xintao Wang) — model zoo metadata (`RRDBNet`, `SRVGGNetCompact`), tiling, alpha handling, and DNI denoise blending conventions.
- **[Final2x](https://github.com/Tohrusky/Final2x)** (BSD-3-Clause, Copyright (c) 2023 Tohrusky) — multi-model/backend routing schema (`precision`, `target_scale`, `use_tile`, `save_format`).
- **[diagram-design](https://github.com/cathrynlavery/diagram-design)** (MIT License, Copyright (c) 2025 Cathryn Lavery) — semantic color-role tokens, WCAG contrast contract, 4px structural grid, orthogonal rounded connector rules (`r=8`), masked label gap rules, accessible `<svg>` contract, and CJK per-character width budget.

No third-party source code or binary model weights are vendored directly inside this repository.
