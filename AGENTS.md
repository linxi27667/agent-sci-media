# agent-sci-media Repository Guide

- **Honest backend reporting (non-negotiable)**: Never claim AI super-resolution ran when falling back to classical resampling/deblurring. Every `enhance` / `batch-enhance` output and MCP response MUST report `backend_used`, `is_ai_super_resolution`, and `fallback_reason`.
- **Read-only auditing**: `audit` MUST NEVER modify, create, or delete files inside the target image directory. Write reports only to explicit external paths (or stdout).
- **Accessible, offline-safe vector output**: Diagram templates MUST emit `<svg role="img" aria-labelledby="...">` with `<title>` as first child, `<desc>`, slug-prefixed `<defs>` IDs, orthogonal rounded elbows (`r=8`), masked labels with 6-10px stroke gap, 4px structural grid, WCAG >=4.5:1 text contrast, and CJK fallback stacks (`>=12px` Han floor). Default `font_source="system"` makes zero network requests.
- **No personal paths, vendor blobs, or secrets**: Keep every committed file clean-room open-source.
- **Core dependency discipline**: Keep runtime core lightweight (`numpy`, `pillow`, `pyyaml`); `opencv-python-headless`, `torch`/`realesrgan`, `playwright`/`cairosvg` remain optional extras probed dynamically.
- **Quality gates before commit**:
  1. `uv run ruff check src tests`
  2. `uv run python -m pytest -v`
  3. Smoke-test `uv run agent-sci-media backends --json`
