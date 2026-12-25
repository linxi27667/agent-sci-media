"""Honest local environment diagnostics and copy-pasteable setup guidance.

Reports real availability of AI super-resolution engines (realesrgan-ncnn-vulkan,
PyTorch Real-ESRGAN/CUDA), local model weights, classical fallbacks (OpenCV,
Pillow/NumPy), and diagram SVG->PNG rasterizers (Playwright, Edge/Chrome/Chromium,
CairoSVG). Never pretends missing AI backends are installed or ready.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from agent_sci_media import __version__
from agent_sci_media.backends import (
    MODEL_CATALOG,
    _find_ncnn_binary,
    _find_pth_models,
    _model_search_dirs,
    probe_backends,
    probe_rasterizers,
    select_backend,
)


def _pkg_version(dist_name: str) -> str | None:
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _probe_nvidia_gpus() -> tuple[str | None, list[dict[str, str]], str | None]:
    """Read-only nvidia-smi probe with short timeout."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None, [], "nvidia-smi not found on PATH."
    try:
        proc = subprocess.run(
            [
                smi,
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except Exception as exc:
        return smi, [], f"Failed to execute nvidia-smi: {exc}"

    if proc.returncode != 0:
        return smi, [], (proc.stderr.strip() or f"nvidia-smi exited with code {proc.returncode}")

    gpus: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            gpus.append(
                {
                    "name": parts[0],
                    "memory_total": parts[1],
                    "driver_version": parts[2],
                }
            )
        elif line.strip():
            gpus.append({"name": line.strip(), "memory_total": "unknown", "driver_version": "unknown"})
    return smi, gpus, None if gpus else "nvidia-smi returned no GPU rows."


def _probe_pytorch_detail() -> dict[str, Any]:
    has_torch = importlib.util.find_spec("torch") is not None
    info: dict[str, Any] = {
        "installed": has_torch,
        "version": _pkg_version("torch") if has_torch else None,
        "cuda_available": False,
        "cuda_version": None,
        "device_name": None,
        "mps_available": False,
        "error": None,
    }
    if not has_torch:
        return info
    try:
        import torch

        info["version"] = getattr(torch, "__version__", info["version"])
        info["cuda_version"] = getattr(torch.version, "cuda", None)
        if torch.cuda.is_available():
            info["cuda_available"] = True
            info["device_name"] = torch.cuda.get_device_name(0)
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            info["mps_available"] = True
    except Exception as exc:
        info["error"] = str(exc)
    return info


def _scan_model_dirs() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    known_pth = {spec.pth_filename: spec.name for spec in MODEL_CATALOG.values()}
    seen: set[Path] = set()
    for d in _model_search_dirs():
        resolved = d.resolve() if d.exists() else d
        if resolved in seen:
            continue
        seen.add(resolved)
        entry: dict[str, Any] = {
            "path": str(d),
            "exists": d.is_dir(),
            "pth_models": [],
            "ncnn_models": [],
        }
        if d.is_dir():
            for pth_name, model_key in sorted(known_pth.items()):
                if (d / pth_name).is_file():
                    entry["pth_models"].append(model_key)
            for p in sorted(d.glob("*.param")):
                if p.with_suffix(".bin").is_file():
                    entry["ncnn_models"].append(p.stem)
        results.append(entry)
    return results


def _build_remediation_steps(
    *,
    is_windows: bool,
    ncnn_bin: Path | None,
    ncnn_models: list[str],
    torch_info: dict[str, Any],
    has_realesrgan_pkg: bool,
    has_basicsr_pkg: bool,
    pth_models: dict[str, Path],
    has_cv2: bool,
    rasterizers: dict[str, Any],
    has_nvidia_gpu: bool,
) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []

    if ncnn_bin is None or not ncnn_models:
        if is_windows:
            cmds = [
                "# Download the official Windows Vulkan archive from:",
                "#   https://github.com/xinntao/Real-ESRGAN/releases",
                "# Extract realesrgan-ncnn-vulkan.exe AND its sibling models/ folder into ./tools/realesrgan/",
                "$env:REALESRGAN_NCNN_BIN = (Resolve-Path .\\tools\\realesrgan\\realesrgan-ncnn-vulkan.exe).Path",
                "uv run agent-sci-media doctor",
            ]
        else:
            cmds = [
                "# Download the official Linux/macOS Vulkan archive from:",
                "#   https://github.com/xinntao/Real-ESRGAN/releases",
                "# Extract realesrgan-ncnn-vulkan AND its sibling models/ folder into ./tools/realesrgan/",
                'export REALESRGAN_NCNN_BIN="$(pwd)/tools/realesrgan/realesrgan-ncnn-vulkan"',
                "chmod +x \"$REALESRGAN_NCNN_BIN\"",
                "uv run agent-sci-media doctor",
            ]
        steps.append(
            {
                "goal": "Enable lightweight AI super-resolution (realesrgan-ncnn-vulkan, recommended)",
                "recommended": True,
                "os_hint": "windows" if is_windows else "posix",
                "commands": cmds,
                "notes": [
                    "Fastest zero-PyTorch AI SR path; keeps models/*.param + *.bin beside the binary.",
                    "Expected model stems include realesrgan-x4plus, realesrgan-x4plus-anime, and realesr-animevideov3.",
                ],
            }
        )

    if not (torch_info["installed"] and has_realesrgan_pkg and has_basicsr_pkg and pth_models):
        cmds = ["uv sync --extra realesrgan"]
        if has_nvidia_gpu and not torch_info["cuda_available"]:
            cmds.append(
                "# Optional: install CUDA-enabled PyTorch wheels matching your NVIDIA driver if uv installs CPU-only torch"
            )
            cmds.append("# See https://pytorch.org/get-started/locally/ for the exact index URL")
        if is_windows:
            cmds.extend(
                [
                    "New-Item -ItemType Directory -Force -Path .\\weights | Out-Null",
                    "# Download RealESRGAN_x4plus.pth (or RealESRGAN_x4plus_anime_6B.pth) from",
                    "#   https://github.com/xinntao/Real-ESRGAN/releases",
                    "# Place weight files in .\\weights\\ or set $env:AGENT_SCI_MEDIA_MODELS_DIR",
                    "uv run agent-sci-media doctor",
                ]
            )
        else:
            cmds.extend(
                [
                    "mkdir -p ./weights",
                    "# Download RealESRGAN_x4plus.pth (or RealESRGAN_x4plus_anime_6B.pth) from",
                    "#   https://github.com/xinntao/Real-ESRGAN/releases",
                    "# Place weight files in ./weights/ or export AGENT_SCI_MEDIA_MODELS_DIR",
                    "uv run agent-sci-media doctor",
                ]
            )
        steps.append(
            {
                "goal": "Enable PyTorch Real-ESRGAN backend (with local .pth weights)",
                "recommended": False,
                "os_hint": "windows" if is_windows else "posix",
                "commands": cmds,
                "notes": [
                    "agent-sci-media never silently downloads large neural weights at runtime.",
                    "For DNI denoise blending, place realesr-general-wdn-x4v3.pth beside realesr-general-x4v3.pth.",
                ],
            }
        )

    if not has_cv2:
        steps.append(
            {
                "goal": "Enable faster OpenCV classical fallback (bilateral denoise + Lanczos4)",
                "recommended": False,
                "os_hint": "all",
                "commands": ["uv sync --extra opencv"],
                "notes": ["Still a deterministic classical fallback (is_ai_super_resolution=false)."],
            }
        )

    has_pw = bool(rasterizers["playwright"]["installed"])
    has_cairo = bool(rasterizers["cairosvg"]["installed"])
    has_browser = bool(rasterizers["browser"]["installed"])
    if not has_pw and not has_cairo:
        note = (
            f"Headless browser CLI ({rasterizers['browser']['kind']}) already works for SVG->PNG export; install extras only if you need Playwright or CairoSVG."
            if has_browser
            else "No SVG->PNG rasterizer detected. Install extras (or Chrome/Edge) to export PNGs alongside HTML/SVG."
        )
        steps.append(
            {
                "goal": "Install optional SVG -> PNG rasterizers (Playwright / CairoSVG)",
                "recommended": not has_browser,
                "os_hint": "all",
                "commands": [
                    "uv sync --extra raster",
                    "uv run playwright install chromium",
                ],
                "notes": [note],
            }
        )

    return steps


def run_doctor() -> dict[str, Any]:
    """Run full honest environment diagnostics across SR backends, weights, GPUs, and rasterizers."""
    is_windows = os.name == "nt"
    backends = probe_backends()
    selected = select_backend("auto", statuses=backends)
    rasterizers = probe_rasterizers()
    ncnn_bin, ncnn_models_dir, ncnn_models = _find_ncnn_binary()
    pth_models = _find_pth_models()
    model_dirs = _scan_model_dirs()
    torch_info = _probe_pytorch_detail()
    smi_path, nvidia_gpus, smi_note = _probe_nvidia_gpus()
    vulkaninfo_path = shutil.which("vulkaninfo")

    has_pillow = importlib.util.find_spec("PIL") is not None
    has_numpy = importlib.util.find_spec("numpy") is not None
    has_yaml = importlib.util.find_spec("yaml") is not None
    has_cv2 = importlib.util.find_spec("cv2") is not None
    has_realesrgan_pkg = importlib.util.find_spec("realesrgan") is not None
    has_basicsr_pkg = importlib.util.find_spec("basicsr") is not None

    checks: list[dict[str, Any]] = [
        {
            "id": "pillow",
            "category": "core",
            "name": "Pillow",
            "status": "ok" if has_pillow else "missing",
            "version_or_detail": _pkg_version("pillow") if has_pillow else "not installed",
            "path": None,
            "is_ai_super_resolution": False,
            "install_hint": None if has_pillow else "uv sync",
        },
        {
            "id": "numpy",
            "category": "core",
            "name": "NumPy",
            "status": "ok" if has_numpy else "missing",
            "version_or_detail": _pkg_version("numpy") if has_numpy else "not installed",
            "path": None,
            "is_ai_super_resolution": False,
            "install_hint": None if has_numpy else "uv sync",
        },
        {
            "id": "pyyaml",
            "category": "core",
            "name": "PyYAML",
            "status": "ok" if has_yaml else "missing",
            "version_or_detail": _pkg_version("pyyaml") if has_yaml else "not installed",
            "path": None,
            "is_ai_super_resolution": False,
            "install_hint": None if has_yaml else "uv sync",
        },
        {
            "id": "opencv",
            "category": "enhancement_classic",
            "name": "OpenCV (opencv-python-headless)",
            "status": "ok" if has_cv2 else "missing",
            "version_or_detail": _pkg_version("opencv-python-headless") or "installed" if has_cv2 else "not installed",
            "path": None,
            "is_ai_super_resolution": False,
            "install_hint": None if has_cv2 else "uv sync --extra opencv",
        },
        {
            "id": "realesrgan_ncnn_vulkan",
            "category": "enhancement_ai",
            "name": "realesrgan-ncnn-vulkan",
            "status": "ok" if (ncnn_bin and ncnn_models) else ("warn" if ncnn_bin else "missing"),
            "version_or_detail": (
                f"{len(ncnn_models)} model(s): {', '.join(ncnn_models)}"
                if ncnn_bin and ncnn_models
                else ("binary found, but no sibling models/*.param+*.bin" if ncnn_bin else "binary not found")
            ),
            "path": str(ncnn_bin) if ncnn_bin else None,
            "models_dir": str(ncnn_models_dir) if ncnn_models_dir else None,
            "is_ai_super_resolution": True,
            "install_hint": None if (ncnn_bin and ncnn_models) else "Set REALESRGAN_NCNN_BIN or place binary+models in ./tools/realesrgan/",
        },
        {
            "id": "pytorch_cuda",
            "category": "enhancement_ai",
            "name": "PyTorch / CUDA",
            "status": (
                "ok"
                if torch_info["installed"] and torch_info["cuda_available"]
                else ("warn" if torch_info["installed"] else "missing")
            ),
            "version_or_detail": (
                f"torch {torch_info['version']} | cuda={torch_info['cuda_available']}"
                + (f" ({torch_info['device_name']}, CUDA {torch_info['cuda_version']})" if torch_info["cuda_available"] else "")
                + (" | mps=True" if torch_info["mps_available"] else "")
                + (f" | error={torch_info['error']}" if torch_info["error"] else "")
                if torch_info["installed"]
                else "torch not installed"
            ),
            "path": None,
            "is_ai_super_resolution": True,
            "install_hint": None if (torch_info["installed"] and torch_info["cuda_available"]) else "uv sync --extra realesrgan",
        },
        {
            "id": "realesrgan_pytorch_pkgs",
            "category": "enhancement_ai",
            "name": "Real-ESRGAN / BasicSR packages & .pth weights",
            "status": (
                "ok"
                if (has_realesrgan_pkg and has_basicsr_pkg and pth_models)
                else ("warn" if (has_realesrgan_pkg or has_basicsr_pkg or pth_models) else "missing")
            ),
            "version_or_detail": (
                f"realesrgan={'ok' if has_realesrgan_pkg else 'missing'}, "
                f"basicsr={'ok' if has_basicsr_pkg else 'missing'}, "
                f"weights={len(pth_models)}"
                + (f" ({', '.join(sorted(pth_models))})" if pth_models else "")
            ),
            "path": None,
            "is_ai_super_resolution": True,
            "install_hint": None if (has_realesrgan_pkg and has_basicsr_pkg and pth_models) else "uv sync --extra realesrgan + place .pth weights in ./weights/",
        },
        {
            "id": "playwright",
            "category": "diagram_rasterizer",
            "name": "Playwright",
            "status": "ok" if rasterizers["playwright"]["installed"] else "missing",
            "version_or_detail": (
                f"{_pkg_version('playwright') or 'installed'} (Python package detected; browser binary verified on render)"
                if rasterizers["playwright"]["installed"]
                else "not installed"
            ),
            "path": None,
            "is_ai_super_resolution": False,
            "install_hint": None if rasterizers["playwright"]["installed"] else "uv sync --extra raster && uv run playwright install chromium",
        },
        {
            "id": "browser_cli",
            "category": "diagram_rasterizer",
            "name": "Local Chromium/Edge/Chrome CLI",
            "status": "ok" if rasterizers["browser"]["installed"] else "missing",
            "version_or_detail": rasterizers["browser"]["kind"] or "not found",
            "path": rasterizers["browser"]["path"],
            "is_ai_super_resolution": False,
            "install_hint": None if rasterizers["browser"]["installed"] else "Install Microsoft Edge/Chrome/Chromium or set AGENT_SCI_MEDIA_BROWSER",
        },
        {
            "id": "cairosvg",
            "category": "diagram_rasterizer",
            "name": "CairoSVG",
            "status": "ok" if rasterizers["cairosvg"]["installed"] else "missing",
            "version_or_detail": _pkg_version("cairosvg") or "installed" if rasterizers["cairosvg"]["installed"] else "not installed",
            "path": None,
            "is_ai_super_resolution": False,
            "install_hint": None if rasterizers["cairosvg"]["installed"] else "uv sync --extra raster",
        },
    ]

    core_ok = has_pillow and has_numpy and has_yaml
    has_raster = bool(rasterizers["preferred"])
    if not core_ok or not has_raster:
        overall_status = "degraded"
    elif selected.is_ai_super_resolution:
        overall_status = "ready_ai"
    else:
        overall_status = "ready_classic_only"

    if selected.is_ai_super_resolution:
        honest_summary = (
            f"AI super-resolution READY via '{selected.selected}' (model: {selected.model_used}). "
            f"Diagram PNG rasterizer: {rasterizers['preferred'] or 'none (HTML/SVG only)'}."
        )
    else:
        honest_summary = (
            f"AI super-resolution is NOT available. Falling back honestly to '{selected.selected}' "
            f"(deterministic classical resampling/deblurring, NOT neural Real-ESRGAN). "
            f"Diagram PNG rasterizer: {rasterizers['preferred'] or 'none (HTML/SVG only)'}."
        )

    remediation_steps = _build_remediation_steps(
        is_windows=is_windows,
        ncnn_bin=ncnn_bin,
        ncnn_models=ncnn_models,
        torch_info=torch_info,
        has_realesrgan_pkg=has_realesrgan_pkg,
        has_basicsr_pkg=has_basicsr_pkg,
        pth_models=pth_models,
        has_cv2=has_cv2,
        rasterizers=rasterizers,
        has_nvidia_gpu=bool(nvidia_gpus),
    )

    env_vars = {
        key: os.environ.get(key) or None
        for key in (
            "REALESRGAN_NCNN_BIN",
            "AGENT_SCI_MEDIA_MODELS_DIR",
            "AGENT_SCI_MEDIA_BROWSER",
        )
    }

    return {
        "version": __version__,
        "overall_status": overall_status,
        "honest_summary": honest_summary,
        "auto_selected_backend": selected.selected,
        "auto_is_ai_super_resolution": selected.is_ai_super_resolution,
        "auto_fallback_reasons": selected.fallback_reasons,
        "platform": {
            "os": os.name,
            "platform": platform.platform(),
            "arch": platform.machine(),
            "python_version": platform.python_version(),
            "executable": sys.executable,
            "cwd": str(Path.cwd()),
        },
        "gpu_probe": {
            "nvidia_smi_path": smi_path,
            "nvidia_gpus": nvidia_gpus,
            "nvidia_note": smi_note,
            "vulkaninfo_path": vulkaninfo_path,
        },
        "env_vars": env_vars,
        "model_search_dirs": model_dirs,
        "rasterizers": rasterizers,
        "checks": checks,
        "remediation_steps": remediation_steps,
    }


def render_doctor_text(report: dict[str, Any]) -> str:
    """Format doctor report JSON into concise human-readable terminal text."""
    lines = [
        f"agent-sci-media v{report['version']} — Environment Doctor",
        f"Status : {report['overall_status']}",
        f"Summary: {report['honest_summary']}",
        f"Python : {report['platform']['python_version']} ({report['platform']['platform']})",
    ]
    gpus = report["gpu_probe"]["nvidia_gpus"]
    if gpus:
        gpu_desc = "; ".join(f"{g['name']} ({g['memory_total']}, drv {g['driver_version']})" for g in gpus)
        lines.append(f"GPU    : {gpu_desc}")
    else:
        lines.append(f"GPU    : none detected ({report['gpu_probe']['nvidia_note'] or 'no nvidia-smi'})")
    lines.append(f"Vulkan : {'vulkaninfo found' if report['gpu_probe']['vulkaninfo_path'] else 'vulkaninfo not on PATH'}")

    lines.append("\nChecks:")
    badge_map = {"ok": "OK     ", "warn": "WARN   ", "missing": "MISSING"}
    for c in report["checks"]:
        badge = badge_map.get(c["status"], c["status"].upper().ljust(7))
        kind = " [AI]" if c["is_ai_super_resolution"] else ""
        path_suffix = f" ({c['path']})" if c.get("path") else ""
        lines.append(f"  [{badge}] {c['name']}{kind}: {c['version_or_detail']}{path_suffix}")

    lines.append("\nModel Weight Search Directories:")
    for d in report["model_search_dirs"]:
        mark = "EXISTS " if d["exists"] else "absent "
        found = []
        if d["pth_models"]:
            found.append(f"pth={','.join(d['pth_models'])}")
        if d["ncnn_models"]:
            found.append(f"ncnn={','.join(d['ncnn_models'])}")
        tail = f" [{'; '.join(found)}]" if found else ""
        lines.append(f"  [{mark}] {d['path']}{tail}")

    lines.append("\nEnvironment Variables:")
    for k, v in report["env_vars"].items():
        lines.append(f"  {k} = {v or '(unset)'}")

    if report["remediation_steps"]:
        lines.append("\nCopy-Pasteable Setup Guidance:")
        for idx, step in enumerate(report["remediation_steps"], start=1):
            rec = " [RECOMMENDED]" if step["recommended"] else ""
            lines.append(f"\n  {idx}. {step['goal']}{rec}")
            for cmd in step["commands"]:
                lines.append(f"     {cmd}")
            for note in step["notes"]:
                lines.append(f"     Note: {note}")

    return "\n".join(lines)
