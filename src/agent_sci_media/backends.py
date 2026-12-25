"""Multi-backend discovery and routing for super-resolution and classical enhancement.

Design informed by:
- Real-ESRGAN (BSD-3-Clause): model zoo specs, RRDBNet/SRVGGNetCompact, tiling, DNI denoise blending.
- Final2x (BSD-3-Clause): unified multi-model/backend routing, precision, scale, and format config.

Honesty contract:
Every backend invocation explicitly declares ``is_ai_super_resolution``.
Classical fallback backends (OpenCV or Pillow/NumPy) NEVER claim to be neural AI super-resolution.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

AUTO_PRIORITY = (
    "realesrgan_ncnn_vulkan",
    "realesrgan_pytorch",
    "opencv_classic",
    "pillow_numpy_classic",
)

ALL_BACKENDS = ("auto", *AUTO_PRIORITY)


@dataclass(frozen=True)
class ModelSpec:
    """Metadata for a Real-ESRGAN / Final2x-style super-resolution model."""

    name: str
    native_scale: int
    domain: str  # "general" | "diagram" | "fast"
    arch: str  # "rrdb23" | "rrdb6" | "srvgg16" | "srvgg32"
    ncnn_name: str
    pth_filename: str
    supports_dni: bool = False
    description: str = ""


# Curated catalog derived from Real-ESRGAN model_zoo.md and Final2x modelOptions.ts
MODEL_CATALOG: dict[str, ModelSpec] = {
    "realesrgan-x4plus": ModelSpec(
        name="realesrgan-x4plus",
        native_scale=4,
        domain="general",
        arch="rrdb23",
        ncnn_name="realesrgan-x4plus",
        pth_filename="RealESRGAN_x4plus.pth",
        description="General photography and lab equipment photos (4x RRDBNet-23).",
    ),
    "realesrgan-x2plus": ModelSpec(
        name="realesrgan-x2plus",
        native_scale=2,
        domain="general",
        arch="rrdb23",
        ncnn_name="realesrgan-x2plus",
        pth_filename="RealESRGAN_x2plus.pth",
        description="General photography at native 2x upscale (2x RRDBNet-23).",
    ),
    "realesrgan-x4plus-anime": ModelSpec(
        name="realesrgan-x4plus-anime",
        native_scale=4,
        domain="diagram",
        arch="rrdb6",
        ncnn_name="realesrgan-x4plus-anime",
        pth_filename="RealESRGAN_x4plus_anime_6B.pth",
        description="Crisp flat-color diagrams, UI screenshots, and line art (4x RRDBNet-6).",
    ),
    "realesr-animevideov3": ModelSpec(
        name="realesr-animevideov3",
        native_scale=4,
        domain="fast",
        arch="srvgg16",
        ncnn_name="realesr-animevideov3",
        pth_filename="realesr-animevideov3.pth",
        description="Fast lightweight SRVGGNet-16 compact model supporting 2x/3x/4x.",
    ),
    "realesr-general-x4v3": ModelSpec(
        name="realesr-general-x4v3",
        native_scale=4,
        domain="general",
        arch="srvgg32",
        ncnn_name="realesr-general-x4v3",
        pth_filename="realesr-general-x4v3.pth",
        supports_dni=True,
        description="Lightweight general model with configurable DNI denoise strength (0..1).",
    ),
}


@dataclass
class BackendStatus:
    name: str
    available: bool
    is_ai_super_resolution: bool
    priority: int
    executable_or_module: str | None = None
    device: str | None = None
    models_found: list[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ResolvedBackend:
    requested: str
    selected: str
    is_ai_super_resolution: bool
    model_used: str
    fallback_reasons: list[str] = field(default_factory=list)
    status: BackendStatus | None = None


class BackendUnavailableError(RuntimeError):
    """Raised when an explicitly requested backend is not available."""


def _model_search_dirs() -> list[Path]:
    dirs: list[Path] = []
    env_dir = os.environ.get("AGENT_SCI_MEDIA_MODELS_DIR")
    if env_dir:
        dirs.append(Path(env_dir).expanduser())
    dirs.extend(
        [
            Path.cwd() / "weights",
            Path.cwd() / "models",
            Path.home() / ".cache" / "agent-sci-media" / "models",
            Path.home() / ".local" / "share" / "agent-sci-media" / "models",
        ]
    )
    return dirs


def _find_ncnn_binary() -> tuple[Path | None, Path | None, list[str]]:
    candidates: list[Path] = []
    env_bin = os.environ.get("REALESRGAN_NCNN_BIN")
    if env_bin:
        candidates.append(Path(env_bin).expanduser())

    which_bin = shutil.which("realesrgan-ncnn-vulkan")
    if which_bin:
        candidates.append(Path(which_bin))

    exe_name = "realesrgan-ncnn-vulkan.exe" if os.name == "nt" else "realesrgan-ncnn-vulkan"
    candidates.extend(
        [
            Path.cwd() / "tools" / "realesrgan" / exe_name,
            Path.home() / ".local" / "bin" / exe_name,
            Path.home() / ".cache" / "agent-sci-media" / "realesrgan" / exe_name,
        ]
    )

    for cand in candidates:
        if cand.is_file():
            models_dir = cand.parent / "models"
            found_models: list[str] = []
            if models_dir.is_dir():
                for p in sorted(models_dir.glob("*.param")):
                    if p.with_suffix(".bin").is_file():
                        found_models.append(p.stem)
            return cand, (models_dir if models_dir.is_dir() else None), found_models
    return None, None, []


def _find_pth_models() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for d in _model_search_dirs():
        if not d.is_dir():
            continue
        for spec in MODEL_CATALOG.values():
            p = d / spec.pth_filename
            if p.is_file() and spec.name not in found:
                found[spec.name] = p
    return found


def find_browser_executable() -> tuple[str, Path] | None:
    """Locate a local headless Chromium-based browser executable (Edge/Chrome/Chromium)."""
    env_browser = os.environ.get("AGENT_SCI_MEDIA_BROWSER")
    if env_browser:
        p = Path(env_browser).expanduser()
        if p.is_file():
            return ("env_browser", p)

    candidates: list[tuple[str, str]] = [
        ("edge", "msedge"),
        ("edge", "microsoft-edge"),
        ("chrome", "google-chrome"),
        ("chrome", "chrome"),
        ("chromium", "chromium"),
        ("chromium", "chromium-browser"),
    ]
    for label, cmd in candidates:
        resolved = shutil.which(cmd)
        if resolved:
            return (label, Path(resolved))

    os_paths: list[tuple[str, Path]] = []
    if os.name == "nt":
        os_paths.extend(
            [
                ("edge", Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")),
                ("edge", Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")),
                ("chrome", Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")),
                ("chrome", Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe")),
            ]
        )
    else:
        os_paths.extend(
            [
                ("chrome", Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")),
                ("edge", Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")),
                ("chromium", Path("/usr/bin/chromium")),
                ("chromium", Path("/usr/bin/chromium-browser")),
            ]
        )

    for label, path in os_paths:
        if path.is_file():
            return (label, path)
    return None


def probe_rasterizers() -> dict[str, Any]:
    """Probe available SVG -> PNG rasterizers without launching browsers."""
    has_playwright = importlib.util.find_spec("playwright") is not None
    browser = find_browser_executable()
    has_cairosvg = importlib.util.find_spec("cairosvg") is not None
    priority: list[str] = []
    if has_playwright:
        priority.append("playwright")
    if browser is not None:
        priority.append(browser[0])
    if has_cairosvg:
        priority.append("cairosvg")

    return {
        "available": priority,
        "preferred": priority[0] if priority else None,
        "playwright": {"installed": has_playwright},
        "browser": {
            "installed": browser is not None,
            "kind": browser[0] if browser else None,
            "path": str(browser[1]) if browser else None,
        },
        "cairosvg": {"installed": has_cairosvg},
    }


def probe_backends() -> dict[str, BackendStatus]:
    """Probe all enhancement backends in priority order."""
    statuses: dict[str, BackendStatus] = {}

    # 1. realesrgan-ncnn-vulkan (lightweight GPU/Vulkan binary)
    ncnn_bin, models_dir, ncnn_models = _find_ncnn_binary()
    if ncnn_bin is not None:
        reason = (
            f"Found binary with {len(ncnn_models)} model(s) in {models_dir}."
            if ncnn_models
            else "Binary found, but no local models/*.param+*.bin detected."
        )
        statuses["realesrgan_ncnn_vulkan"] = BackendStatus(
            name="realesrgan_ncnn_vulkan",
            available=bool(ncnn_models),
            is_ai_super_resolution=True,
            priority=1,
            executable_or_module=str(ncnn_bin),
            device="vulkan",
            models_found=ncnn_models,
            reason=reason,
        )
    else:
        statuses["realesrgan_ncnn_vulkan"] = BackendStatus(
            name="realesrgan_ncnn_vulkan",
            available=False,
            is_ai_super_resolution=True,
            priority=1,
            reason="realesrgan-ncnn-vulkan binary not found on PATH or REALESRGAN_NCNN_BIN.",
        )

    # 2. Local PyTorch Real-ESRGAN
    has_torch = importlib.util.find_spec("torch") is not None
    has_realesrgan = importlib.util.find_spec("realesrgan") is not None
    has_basicsr = importlib.util.find_spec("basicsr") is not None
    pth_models = _find_pth_models()
    if has_torch and has_realesrgan and has_basicsr:
        device = "cpu"
        try:
            import torch

            if torch.cuda.is_available():
                device = f"cuda ({torch.cuda.get_device_name(0)})"
            elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
                device = "mps"
        except Exception:
            device = "unknown"
        statuses["realesrgan_pytorch"] = BackendStatus(
            name="realesrgan_pytorch",
            available=bool(pth_models),
            is_ai_super_resolution=True,
            priority=2,
            executable_or_module="realesrgan+torch",
            device=device,
            models_found=sorted(pth_models.keys()),
            reason=(
                f"Found PyTorch Real-ESRGAN with {len(pth_models)} local weight(s)."
                if pth_models
                else "Packages installed, but no local .pth weights found in weights/ or AGENT_SCI_MEDIA_MODELS_DIR."
            ),
        )
    else:
        missing = [
            pkg
            for pkg, ok in (
                ("torch", has_torch),
                ("realesrgan", has_realesrgan),
                ("basicsr", has_basicsr),
            )
            if not ok
        ]
        statuses["realesrgan_pytorch"] = BackendStatus(
            name="realesrgan_pytorch",
            available=False,
            is_ai_super_resolution=True,
            priority=2,
            models_found=sorted(pth_models.keys()),
            reason=f"Optional package(s) not installed: {', '.join(missing)}.",
        )

    # 3. OpenCV classical fallback
    has_cv2 = importlib.util.find_spec("cv2") is not None
    statuses["opencv_classic"] = BackendStatus(
        name="opencv_classic",
        available=has_cv2,
        is_ai_super_resolution=False,
        priority=3,
        executable_or_module="cv2" if has_cv2 else None,
        device="cpu",
        models_found=["classical-cv2-lanczos-bilateral-unsharp"] if has_cv2 else [],
        reason=(
            "Available deterministic classical fallback (NOT neural AI SR)."
            if has_cv2
            else "Optional package opencv-python-headless not installed."
        ),
    )

    # 4. Pillow + NumPy classical fallback (always available)
    statuses["pillow_numpy_classic"] = BackendStatus(
        name="pillow_numpy_classic",
        available=True,
        is_ai_super_resolution=False,
        priority=4,
        executable_or_module="pillow+numpy",
        device="cpu",
        models_found=["classical-lanczos-rl-unsharp"],
        reason="Always-available deterministic classical fallback: YCbCr Richardson-Lucy deblur + Lanczos + unsharp mask (NOT neural AI SR).",
    )

    return statuses


def list_backends_report() -> dict[str, Any]:
    """Return full machine-readable environment capability summary."""
    backends = probe_backends()
    auto_selected = select_backend("auto", statuses=backends)
    return {
        "auto_selected": auto_selected.selected,
        "auto_is_ai_super_resolution": auto_selected.is_ai_super_resolution,
        "auto_fallback_reasons": auto_selected.fallback_reasons,
        "backends": [b.to_dict() for b in sorted(backends.values(), key=lambda x: x.priority)],
        "models": [asdict(m) for m in MODEL_CATALOG.values()],
        "rasterizers": probe_rasterizers(),
    }


def select_backend(
    requested: str = "auto",
    model: str | None = None,
    *,
    statuses: dict[str, BackendStatus] | None = None,
) -> ResolvedBackend:
    """Resolve requested backend honestly without silent downgrades on explicit requests."""
    if requested not in ALL_BACKENDS:
        raise ValueError(f"Unknown backend '{requested}'. Choose from: {', '.join(ALL_BACKENDS)}")

    probe = statuses if statuses is not None else probe_backends()

    if requested != "auto":
        st = probe[requested]
        if not st.available:
            raise BackendUnavailableError(
                f"Requested backend '{requested}' is unavailable: {st.reason}"
            )
        chosen_model = _resolve_model_name(st, model)
        return ResolvedBackend(
            requested=requested,
            selected=st.name,
            is_ai_super_resolution=st.is_ai_super_resolution,
            model_used=chosen_model,
            fallback_reasons=[],
            status=st,
        )

    fallback_reasons: list[str] = []
    for name in AUTO_PRIORITY:
        st = probe[name]
        if st.available:
            return ResolvedBackend(
                requested="auto",
                selected=st.name,
                is_ai_super_resolution=st.is_ai_super_resolution,
                model_used=_resolve_model_name(st, model),
                fallback_reasons=fallback_reasons,
                status=st,
            )
        fallback_reasons.append(f"{name}: {st.reason}")

    raise BackendUnavailableError("No enhancement backend available.")


def _resolve_model_name(st: BackendStatus, requested_model: str | None) -> str:
    if not st.is_ai_super_resolution:
        return st.models_found[0] if st.models_found else "classical-lanczos-rl-unsharp"
    if requested_model and requested_model in st.models_found:
        return requested_model
    if requested_model and requested_model in MODEL_CATALOG:
        spec = MODEL_CATALOG[requested_model]
        if spec.ncnn_name in st.models_found:
            return spec.ncnn_name
    for preferred in ("realesrgan-x4plus", "realesrgan-x2plus", "realesr-general-x4v3"):
        if preferred in st.models_found:
            return preferred
    return st.models_found[0] if st.models_found else (requested_model or "realesrgan-x4plus")


def _gaussian_kernel_1d(sigma: float) -> np.ndarray:
    sigma = max(0.35, float(sigma))
    radius = max(1, int(np.ceil(2.5 * sigma)))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    k = np.exp(-(x * x) / (2.0 * sigma * sigma))
    k /= np.sum(k)
    return k


def _convolve_separable_reflect(arr: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Fast vectorized separable 1D Gaussian convolution with reflect boundary padding."""
    r = kernel.size // 2
    if r == 0:
        return arr.copy()
    padded_h = np.pad(arr, ((0, 0), (r, r)), mode="reflect")
    out_h = np.zeros_like(arr, dtype=np.float64)
    for i, w in enumerate(kernel):
        out_h += w * padded_h[:, i : i + arr.shape[1]]

    padded_v = np.pad(out_h, ((r, r), (0, 0)), mode="reflect")
    out_v = np.zeros_like(arr, dtype=np.float64)
    for i, w in enumerate(kernel):
        out_v += w * padded_v[i : i + arr.shape[0], :]
    return out_v


def richardson_lucy_deblur_luma(
    luma: np.ndarray,
    *,
    iterations: int = 6,
    sigma: float = 1.0,
    blend: float = 0.65,
) -> np.ndarray:
    """Deterministic luminance-only Richardson-Lucy Gaussian deconvolution."""
    if iterations <= 0 or blend <= 0.0:
        return luma
    kernel = _gaussian_kernel_1d(sigma)
    obs = np.clip(luma.astype(np.float64) / 255.0, 1e-4, 1.0)
    est = obs.copy()
    eps = 1e-4
    for _ in range(iterations):
        conv = np.clip(_convolve_separable_reflect(est, kernel), eps, None)
        rel_blur = obs / conv
        est = est * _convolve_separable_reflect(rel_blur, kernel)
        est = np.clip(est, 0.0, 1.0)
    restored = np.clip((1.0 - blend) * obs + blend * est, 0.0, 1.0) * 255.0
    return np.clip(restored, 0.0, 255.0)


def _enhance_pillow_numpy(
    image: Image.Image,
    *,
    scale: float,
    deblur_strength: float = 0.5,
    denoise_strength: float = 0.2,
) -> Image.Image:
    """Deterministic classical fallback: YCbCr RL deblur + Lanczos + gentle unsharp mask."""
    has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
    rgba = image.convert("RGBA") if has_alpha else image.convert("RGB")
    alpha = rgba.split()[-1] if has_alpha else None
    rgb = rgba.convert("RGB")

    # Mild pre-denoise on luminance/chroma to avoid amplifying compression noise before deblur
    if denoise_strength >= 0.4:
        rgb = rgb.filter(ImageFilter.MedianFilter(size=3))

    ycbcr = rgb.convert("YCbCr")
    y_ch, cb_ch, cr_ch = ycbcr.split()
    y_arr = np.asarray(y_ch, dtype=np.float64)

    strength = float(np.clip(deblur_strength, 0.0, 1.0))
    if strength > 0.0:
        iters = max(2, int(round(2 + 8 * strength)))
        sigma = 0.65 + 0.55 * strength
        y_arr = richardson_lucy_deblur_luma(y_arr, iterations=iters, sigma=sigma, blend=0.35 + 0.45 * strength)

    y_img = Image.fromarray(np.round(y_arr).astype(np.uint8), mode="L")
    target_w = max(1, int(round(rgb.width * scale)))
    target_h = max(1, int(round(rgb.height * scale)))

    if (target_w, target_h) != (rgb.width, rgb.height):
        y_img = y_img.resize((target_w, target_h), Image.Resampling.LANCZOS)
        cb_ch = cb_ch.resize((target_w, target_h), Image.Resampling.LANCZOS)
        cr_ch = cr_ch.resize((target_w, target_h), Image.Resampling.LANCZOS)

    # Edge-preserving gentle unsharp mask on luminance only (avoids chromatic fringing)
    percent = int(round(45 + 115 * strength))
    radius = 0.9 if scale <= 2.0 else 1.2
    threshold = 3 if denoise_strength >= 0.3 else 2
    y_img = y_img.filter(ImageFilter.UnsharpMask(radius=radius, percent=percent, threshold=threshold))

    out_rgb = Image.merge("YCbCr", (y_img, cb_ch, cr_ch)).convert("RGB")
    if has_alpha and alpha is not None:
        alpha_up = alpha.resize((target_w, target_h), Image.Resampling.LANCZOS)
        out_rgba = out_rgb.convert("RGBA")
        out_rgba.putalpha(alpha_up)
        return out_rgba
    return out_rgb


def _enhance_opencv_classic(
    image: Image.Image,
    *,
    scale: float,
    deblur_strength: float = 0.5,
    denoise_strength: float = 0.2,
) -> Image.Image:
    """Classical OpenCV fallback: YCrCb bilateral denoise + Lanczos4 + RL deblur + unsharp."""
    import cv2

    has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
    rgba = image.convert("RGBA") if has_alpha else image.convert("RGB")
    alpha = np.asarray(rgba.split()[-1], dtype=np.uint8) if has_alpha else None
    bgr = cv2.cvtColor(np.asarray(rgba.convert("RGB"), dtype=np.uint8), cv2.COLOR_RGB2BGR)

    ycrcb = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    y_ch, cr_ch, cb_ch = cv2.split(ycrcb)

    if denoise_strength > 0.05:
        d = 5 if denoise_strength < 0.6 else 7
        sigma_color = 12 + 36 * float(np.clip(denoise_strength, 0.0, 1.0))
        y_ch = cv2.bilateralFilter(y_ch, d=d, sigmaColor=sigma_color, sigmaSpace=sigma_color)

    strength = float(np.clip(deblur_strength, 0.0, 1.0))
    if strength > 0.0:
        iters = max(2, int(round(2 + 8 * strength)))
        sigma = 0.65 + 0.55 * strength
        y_f = richardson_lucy_deblur_luma(y_ch.astype(np.float64), iterations=iters, sigma=sigma, blend=0.35 + 0.45 * strength)
        y_ch = np.round(y_f).astype(np.uint8)

    target_w = max(1, int(round(image.width * scale)))
    target_h = max(1, int(round(image.height * scale)))
    if (target_w, target_h) != (image.width, image.height):
        y_ch = cv2.resize(y_ch, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)
        cr_ch = cv2.resize(cr_ch, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)
        cb_ch = cv2.resize(cb_ch, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)

    blur = cv2.GaussianBlur(y_ch, (0, 0), sigmaX=1.0 if scale <= 2.0 else 1.25)
    amount = 0.45 + 0.85 * strength
    y_sharp = cv2.addWeighted(y_ch, 1.0 + amount, blur, -amount, 0)

    out_rgb = cv2.cvtColor(cv2.merge([y_sharp, cr_ch, cb_ch]), cv2.COLOR_YCrCb2RGB)
    out_pil = Image.fromarray(out_rgb, mode="RGB")
    if has_alpha and alpha is not None:
        alpha_up = cv2.resize(alpha, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)
        out_rgba = out_pil.convert("RGBA")
        out_rgba.putalpha(Image.fromarray(alpha_up, mode="L"))
        return out_rgba
    return out_pil


def _enhance_ncnn_vulkan(
    image: Image.Image,
    status: BackendStatus,
    *,
    model_name: str,
    scale: float,
    tile_size: int = 0,
    gpu_id: int | None = None,
) -> Image.Image:
    """Invoke realesrgan-ncnn-vulkan binary via temporary PNG files."""
    if not status.executable_or_module:
        raise BackendUnavailableError("realesrgan-ncnn-vulkan binary path missing.")

    exe = Path(status.executable_or_module)
    models_dir = exe.parent / "models"
    spec = MODEL_CATALOG.get(model_name)
    ncnn_model = spec.ncnn_name if spec else model_name
    ncnn_scale = 2 if scale <= 2.0 else (3 if scale <= 3.0 else 4)
    if spec and spec.native_scale == 4 and "animevideov3" not in ncnn_model:
        ncnn_scale = 4

    with tempfile.TemporaryDirectory(prefix="sci_media_ncnn_") as tmp:
        in_file = Path(tmp) / "input.png"
        out_file = Path(tmp) / "output.png"
        image.save(in_file, format="PNG")
        cmd = [
            str(exe),
            "-i",
            str(in_file),
            "-o",
            str(out_file),
            "-s",
            str(ncnn_scale),
            "-n",
            ncnn_model,
            "-f",
            "png",
        ]
        if models_dir.is_dir():
            cmd.extend(["-m", str(models_dir)])
        if tile_size > 0:
            cmd.extend(["-t", str(tile_size)])
        if gpu_id is not None:
            cmd.extend(["-g", str(gpu_id)])

        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0 or not out_file.is_file():
            raise RuntimeError(
                f"realesrgan-ncnn-vulkan failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
            )
        with Image.open(out_file) as result:
            out_img = result.copy()

    target_w = max(1, int(round(image.width * scale)))
    target_h = max(1, int(round(image.height * scale)))
    if out_img.size != (target_w, target_h):
        out_img = out_img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    return out_img


def _enhance_pytorch_realesrgan(
    image: Image.Image,
    *,
    model_name: str,
    scale: float,
    tile_size: int = 256,
    tile_pad: int = 10,
    pre_pad: int = 0,
    precision: str = "fp16",
    denoise_strength: float = 0.5,
    gpu_id: int | None = None,
) -> Image.Image:
    """Invoke local PyTorch Real-ESRGAN without silent remote weight downloads."""
    import cv2
    from basicsr.archs.rrdbnet_arch import RRDBNet
    from realesrgan import RealESRGANer
    from realesrgan.archs.srvgg_arch import SRVGGNetCompact

    spec = MODEL_CATALOG.get(model_name, MODEL_CATALOG["realesrgan-x4plus"])
    pth_map = _find_pth_models()
    if spec.name not in pth_map:
        raise BackendUnavailableError(
            f"Local model weight '{spec.pth_filename}' not found. Place it under ./weights/ or AGENT_SCI_MEDIA_MODELS_DIR."
        )
    model_path: str | list[str] = str(pth_map[spec.name])

    if spec.arch == "rrdb23":
        net = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64, num_block=23, num_grow_ch=32, scale=spec.native_scale)
    elif spec.arch == "rrdb6":
        net = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64, num_block=6, num_grow_ch=32, scale=spec.native_scale)
    elif spec.arch == "srvgg16":
        net = SRVGGNetCompact(num_in_ch=3, num_out_ch=3, num_feat=64, num_conv=16, upscale=4, act_type="prelu")
    elif spec.arch == "srvgg32":
        net = SRVGGNetCompact(num_in_ch=3, num_out_ch=3, num_feat=64, num_conv=32, upscale=4, act_type="prelu")
    else:
        raise ValueError(f"Unsupported architecture '{spec.arch}'.")

    dni_weight = None
    if spec.supports_dni and denoise_strength != 1.0:
        wdn_path = Path(str(model_path)).with_name("realesr-general-wdn-x4v3.pth")
        if wdn_path.is_file():
            model_path = [str(model_path), str(wdn_path)]
            ds = float(np.clip(denoise_strength, 0.0, 1.0))
            dni_weight = [ds, 1.0 - ds]

    upsampler = RealESRGANer(
        scale=spec.native_scale,
        model_path=model_path,
        dni_weight=dni_weight,
        model=net,
        tile=tile_size,
        tile_pad=tile_pad,
        pre_pad=pre_pad,
        half=(precision == "fp16"),
        gpu_id=gpu_id,
    )

    has_alpha = image.mode in ("RGBA", "LA")
    if has_alpha:
        rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        bgra = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA)
        output, _ = upsampler.enhance(bgra, outscale=scale)
        out_rgba = cv2.cvtColor(output, cv2.COLOR_BGRA2RGBA)
        return Image.fromarray(out_rgba, mode="RGBA")

    rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    output, _ = upsampler.enhance(bgr, outscale=scale)
    out_rgb = cv2.cvtColor(output, cv2.COLOR_BGR2RGB)
    return Image.fromarray(out_rgb, mode="RGB")


def run_backend(
    image: Image.Image,
    resolved: ResolvedBackend,
    *,
    scale: float = 2.0,
    deblur_strength: float = 0.5,
    denoise_strength: float = 0.2,
    tile_size: int = 0,
    precision: str = "fp16",
    gpu_id: int | None = None,
) -> Image.Image:
    """Execute the resolved backend on an in-memory PIL Image."""
    if resolved.selected == "realesrgan_ncnn_vulkan":
        assert resolved.status is not None
        return _enhance_ncnn_vulkan(
            image,
            resolved.status,
            model_name=resolved.model_used,
            scale=scale,
            tile_size=tile_size,
            gpu_id=gpu_id,
        )
    if resolved.selected == "realesrgan_pytorch":
        return _enhance_pytorch_realesrgan(
            image,
            model_name=resolved.model_used,
            scale=scale,
            tile_size=tile_size or 256,
            precision=precision,
            denoise_strength=denoise_strength,
            gpu_id=gpu_id,
        )
    if resolved.selected == "opencv_classic":
        return _enhance_opencv_classic(
            image,
            scale=scale,
            deblur_strength=deblur_strength,
            denoise_strength=denoise_strength,
        )
    return _enhance_pillow_numpy(
        image,
        scale=scale,
        deblur_strength=deblur_strength,
        denoise_strength=denoise_strength,
    )
