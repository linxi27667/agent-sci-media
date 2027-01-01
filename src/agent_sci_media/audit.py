"""Read-only thesis and paper figure auditor.

Never modifies, creates, or deletes files inside the audited directory.
"""

from __future__ import annotations

import json
import shlex
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from agent_sci_media.consistency import (
    analyze_figure_color_accessibility,
    compute_manuscript_consistency,
    render_audit_html,
)
from agent_sci_media.enhance import IMAGE_EXTENSIONS, compute_sharpness_metrics

VECTOR_EXTENSIONS = {".svg", ".eps", ".pdf"}

PRINT_WIDTH_PRESETS_CM: dict[str, float] = {
    "a4-body": 15.0,
    "a4-half": 7.2,
    "ieee-single": 8.89,
    "ieee-double": 18.16,
    "nature-single": 8.9,
    "nature-double": 18.3,
}


@dataclass
class AuditFinding:
    relative_path: str
    width: int
    height: int
    format: str
    mode: str
    file_size_bytes: int
    metadata_dpi: tuple[float, float] | None
    effective_dpi: float
    display_width_cm: float
    aspect_ratio: float
    kind_guess: str
    laplacian_var: float
    tenengrad_energy: float
    edge_sharpness_p95: float
    hf_energy_ratio: float
    severity: str  # "pass" | "warn" | "fail"
    issues: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    recommended_scale: float = 1.0
    recommended_action: str = "OK"
    fix_command: str | None = None
    colorblind_safe: bool = True
    fg_bg_contrast: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _format_cmd_path(path: Path) -> str:
    text = str(path)
    return f'"{text}"' if (" " in text or "\t" in text) else shlex.quote(text)


def audit_directory(
    target_dir: str | Path,
    *,
    recursive: bool = True,
    target_dpi: int = 300,
    print_width_cm: float = 15.0,
    max_height_cm: float = 22.0,
    min_photo_laplacian: float = 80.0,
    min_diagram_edge_p95: float = 65.0,
    max_aspect_ratio: float = 4.0,
    suggested_output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Audit all raster images inside target_dir strictly read-only."""
    root = Path(target_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Audit target directory not found: {root}")
    if target_dpi <= 0 or print_width_cm <= 0 or max_height_cm <= 0:
        raise ValueError("target_dpi, print_width_cm, and max_height_cm must be positive.")

    out_hint_dir = (
        Path(suggested_output_dir).resolve()
        if suggested_output_dir
        else root.parent / f"{root.name}_enhanced"
    )

    iterator = root.rglob("*") if recursive else root.iterdir()
    all_files = sorted(p for p in iterator if p.is_file())
    raster_files = [p for p in all_files if p.suffix.lower() in IMAGE_EXTENSIONS]
    vector_files = [
        str(p.relative_to(root)).replace("\\", "/")
        for p in all_files
        if p.suffix.lower() in VECTOR_EXTENSIONS
    ]

    findings: list[AuditFinding] = []
    fix_commands: list[str] = []

    for img_path in raster_files:
        rel = str(img_path.relative_to(root)).replace("\\", "/")
        with Image.open(img_path) as im:
            w, h = im.size
            fmt = (im.format or img_path.suffix.lstrip(".")).upper()
            mode = im.mode
            has_alpha = mode in ("RGBA", "LA") or (mode == "P" and "transparency" in im.info)
            raw_dpi = im.info.get("dpi")
            meta_dpi: tuple[float, float] | None = None
            if isinstance(raw_dpi, tuple) and len(raw_dpi) >= 2:
                try:
                    meta_dpi = (round(float(raw_dpi[0]), 2), round(float(raw_dpi[1]), 2))
                except (TypeError, ValueError):
                    meta_dpi = None
            metrics = compute_sharpness_metrics(im, has_alpha=has_alpha)
            cb_info = analyze_figure_color_accessibility(im, kind_guess=metrics.kind_guess)

        aspect = w / max(1, h)
        # Estimate realistic print placement width capped by portrait max height
        disp_w_cm = min(print_width_cm, max_height_cm * aspect)
        if metrics.kind_guess == "icon_or_logo":
            disp_w_cm = min(disp_w_cm, 3.0)
        eff_dpi = (w / max(disp_w_cm, 0.1)) * 2.54

        issues: list[str] = []
        notes: list[str] = []
        severity = "pass"

        def bump(sev: str) -> None:
            nonlocal severity
            order = {"pass": 0, "warn": 1, "fail": 2}
            if order[sev] > order[severity]:
                severity = sev

        # 1. DPI metadata
        if meta_dpi is None:
            issues.append("MISSING_DPI_META")
            notes.append("No embedded DPI tag; Word/LaTeX defaults may render unpredictably.")
            bump("warn")
        elif min(meta_dpi) < target_dpi * 0.95:
            issues.append("LOW_DPI_META")
            notes.append(f"Embedded DPI metadata ({meta_dpi[0]:.0f}x{meta_dpi[1]:.0f}) < target {target_dpi}.")
            bump("warn")

        # 2. Effective resolution at print width
        rec_scale = 1.0
        if metrics.kind_guess != "icon_or_logo" and eff_dpi < target_dpi * 0.98:
            needed = target_dpi / max(eff_dpi, 1.0)
            rec_scale = 2.0 if needed <= 2.0 else (4.0 if needed <= 4.0 else 4.0)
            issues.append("LOW_EFFECTIVE_DPI")
            if eff_dpi < target_dpi * 0.75:
                notes.append(
                    f"Effective {eff_dpi:.1f} DPI at {disp_w_cm:.1f} cm print width (below 75% of {target_dpi} DPI)."
                )
                bump("fail")
            else:
                notes.append(
                    f"Effective {eff_dpi:.1f} DPI at {disp_w_cm:.1f} cm print width (below {target_dpi} DPI)."
                )
                bump("warn")

        # 3. Sharpness / blur check (calibrated separately for photos vs diagrams!)
        if metrics.kind_guess == "photo":
            if metrics.laplacian_var < min_photo_laplacian:
                issues.append("BLURRY")
                sev = "fail" if metrics.laplacian_var < min_photo_laplacian * 0.45 else "warn"
                notes.append(
                    f"Low photo sharpness: Laplacian var={metrics.laplacian_var:.1f} < {min_photo_laplacian:.1f}."
                )
                bump(sev)
                rec_scale = max(rec_scale, 2.0)
        elif metrics.kind_guess == "diagram_or_ui":
            if metrics.edge_sharpness_p95 < min_diagram_edge_p95:
                issues.append("BLURRY")
                notes.append(
                    f"Soft diagram/UI edges: p95 Sobel gradient={metrics.edge_sharpness_p95:.1f} < {min_diagram_edge_p95:.1f}."
                )
                bump("warn")
            if img_path.suffix.lower() in (".jpg", ".jpeg"):
                issues.append("LOSSY_DIAGRAM_JPEG")
                notes.append("Diagram/UI figure stored as lossy JPEG; convert to PNG or SVG to avoid text ringing.")
                bump("warn")

        # 4. Aspect ratio sanity
        if aspect > max_aspect_ratio or aspect < (1.0 / max_aspect_ratio):
            issues.append("EXTREME_ASPECT_RATIO")
            notes.append(f"Extreme aspect ratio {aspect:.2f}:1 may shrink text when fit to column.")
            bump("warn")

        if has_alpha:
            notes.append("Contains alpha channel (preserve PNG/TIFF or flatten onto white for PDF/print).")

        # 5. Colorblind & foreground-contrast accessibility (diagrams/charts only)
        for cb_issue in cb_info["issues"]:
            issues.append(cb_issue)
            bump("warn")
        notes.extend(cb_info["notes"])

        fix_cmd: str | None = None
        if severity != "pass":
            suggested_out = (out_hint_dir / rel).with_suffix(".png")
            out_scale = int(rec_scale) if rec_scale == int(rec_scale) else rec_scale
            cmd = (
                f"agent-sci-media enhance {_format_cmd_path(img_path)} "
                f"--out {_format_cmd_path(suggested_out)} "
                f"--scale {out_scale} --dpi {target_dpi} --format png"
            )
            fix_cmd = cmd
            fix_commands.append(cmd)
            if "LOW_EFFECTIVE_DPI" in issues or "BLURRY" in issues:
                rec_action = f"Upscale {out_scale}x, deblur, and export lossless PNG @ {target_dpi} DPI"
            elif "LOSSY_DIAGRAM_JPEG" in issues:
                rec_action = f"Re-export lossless PNG (or redraw as SVG) @ {target_dpi} DPI"
            else:
                rec_action = f"Stamp {target_dpi} DPI metadata and review"
        else:
            rec_action = "OK"

        findings.append(
            AuditFinding(
                relative_path=rel,
                width=w,
                height=h,
                format=fmt,
                mode=mode,
                file_size_bytes=img_path.stat().st_size,
                metadata_dpi=meta_dpi,
                effective_dpi=round(eff_dpi, 1),
                display_width_cm=round(disp_w_cm, 2),
                aspect_ratio=round(aspect, 3),
                kind_guess=metrics.kind_guess,
                laplacian_var=metrics.laplacian_var,
                tenengrad_energy=metrics.tenengrad_energy,
                edge_sharpness_p95=metrics.edge_sharpness_p95,
                hf_energy_ratio=metrics.hf_energy_ratio,
                severity=severity,
                issues=issues,
                notes=notes,
                recommended_scale=rec_scale,
                recommended_action=rec_action,
                fix_command=fix_cmd,
                colorblind_safe=bool(cb_info["colorblind_safe"]),
                fg_bg_contrast=cb_info["fg_bg_contrast"],
            )
        )

    counts = {
        "total_raster": len(findings),
        "total_vector": len(vector_files),
        "pass": sum(1 for f in findings if f.severity == "pass"),
        "warn": sum(1 for f in findings if f.severity == "warn"),
        "fail": sum(1 for f in findings if f.severity == "fail"),
    }

    batch_cmd = None
    if counts["warn"] + counts["fail"] > 0:
        batch_cmd = (
            f"agent-sci-media batch-enhance {_format_cmd_path(root)} "
            f"--out-dir {_format_cmd_path(out_hint_dir)} "
            f"--recursive --scale 2 --dpi {target_dpi} --format png"
        )

    findings_dicts = [f.to_dict() for f in findings]
    consistency = compute_manuscript_consistency(
        findings_dicts,
        vector_files=vector_files,
        target_dpi=target_dpi,
    )

    return {
        "directory": str(root),
        "read_only": True,
        "parameters": {
            "target_dpi": target_dpi,
            "print_width_cm": print_width_cm,
            "max_height_cm": max_height_cm,
            "min_photo_laplacian": min_photo_laplacian,
            "min_diagram_edge_p95": min_diagram_edge_p95,
            "max_aspect_ratio": max_aspect_ratio,
        },
        "summary": counts,
        "consistency": consistency,
        "vector_files": vector_files,
        "batch_fix_command": batch_cmd,
        "fix_commands": fix_commands,
        "findings": findings_dicts,
    }


def render_audit_markdown(report: dict[str, Any]) -> str:
    """Render an audit report dict into concise publication-ready Markdown."""
    s = report["summary"]
    p = report["parameters"]
    lines = [
        "# Scientific Figure Audit Report",
        "",
        f"- **Directory (read-only)**: `{report['directory']}`",
        f"- **Target**: `{p['target_dpi']} DPI` at `{p['print_width_cm']} cm` print width (max height `{p['max_height_cm']} cm`)",
        f"- **Summary**: `{s['total_raster']}` raster | `{s['total_vector']}` vector | "
        f"`{s['pass']}` pass | `{s['warn']}` warn | `{s['fail']}` fail",
        "",
        "| File | Size | Kind | Meta DPI | Eff DPI | LapVar | Edge p95 | Status | Issues |",
        "| :--- | :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- |",
    ]

    for f in report["findings"]:
        meta = f"{f['metadata_dpi'][0]:.0f}×{f['metadata_dpi'][1]:.0f}" if f["metadata_dpi"] else "missing"
        issues = ", ".join(f["issues"]) if f["issues"] else "-"
        lines.append(
            f"| `{f['relative_path']}` | {f['width']}×{f['height']} | {f['kind_guess']} | "
            f"{meta} | {f['effective_dpi']:.1f} | {f['laplacian_var']:.1f} | {f['edge_sharpness_p95']:.1f} | "
            f"**{f['severity'].upper()}** | {issues} |"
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

    if report["vector_files"]:
        lines.extend(["", "## Vector Assets (Exempt from Raster DPI Checks)", ""])
        for v in report["vector_files"]:
            lines.append(f"- `{v}`")

    if report["fix_commands"]:
        lines.extend(["", "## Suggested Fix Commands (Writes to Separate Output Directory)", ""])
        if report.get("batch_fix_command"):
            lines.extend(["Batch shortcut:", "", "```bash", report["batch_fix_command"], "```", ""])
        lines.extend(["Per-file commands:", "", "```bash"])
        lines.extend(report["fix_commands"])
        lines.append("```")

    return "\n".join(lines) + "\n"


def write_audit_reports(
    report: dict[str, Any],
    *,
    out_json: str | Path | None = None,
    out_md: str | Path | None = None,
    out_html: str | Path | None = None,
) -> dict[str, str]:
    """Write audit JSON/Markdown/HTML safely, refusing writes inside the audited source dir."""
    root = Path(report["directory"]).resolve()
    written: dict[str, str] = {}
    targets: list[tuple[str, str | Path | None]] = [
        ("json", out_json),
        ("markdown", out_md),
        ("html", out_html),
    ]
    for key, target in targets:
        if target is None:
            continue
        dst = Path(target).resolve()
        if dst == root or root in dst.parents:
            raise ValueError(
                f"Refusing to write {key} report inside audited read-only directory '{root}'. Choose an external path."
            )
        if key == "json":
            content = json.dumps(report, ensure_ascii=False, indent=2)
        elif key == "markdown":
            content = render_audit_markdown(report)
        else:
            content = render_audit_html(report)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")
        written[key] = str(dst)
    return written
