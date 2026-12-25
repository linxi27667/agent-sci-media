from __future__ import annotations

import pytest
from PIL import Image

from agent_sci_media.backends import (
    MODEL_CATALOG,
    BackendStatus,
    BackendUnavailableError,
    list_backends_report,
    select_backend,
)


def test_list_backends_report_structure() -> None:
    rep = list_backends_report()
    assert rep["auto_selected"] in {
        "realesrgan_ncnn_vulkan",
        "realesrgan_pytorch",
        "opencv_classic",
        "pillow_numpy_classic",
    }
    names = {b["name"] for b in rep["backends"]}
    assert {
        "realesrgan_ncnn_vulkan",
        "realesrgan_pytorch",
        "opencv_classic",
        "pillow_numpy_classic",
    }.issubset(names)
    assert "realesrgan-x4plus" in MODEL_CATALOG
    assert "realesr-general-x4v3" in MODEL_CATALOG
    assert "rasterizers" in rep


def test_select_backend_honest_fallback_chain() -> None:
    fake = {
        "realesrgan_ncnn_vulkan": BackendStatus(
            name="realesrgan_ncnn_vulkan",
            available=False,
            is_ai_super_resolution=True,
            priority=1,
            reason="binary missing",
        ),
        "realesrgan_pytorch": BackendStatus(
            name="realesrgan_pytorch",
            available=False,
            is_ai_super_resolution=True,
            priority=2,
            reason="torch missing",
        ),
        "opencv_classic": BackendStatus(
            name="opencv_classic",
            available=False,
            is_ai_super_resolution=False,
            priority=3,
            reason="cv2 missing",
        ),
        "pillow_numpy_classic": BackendStatus(
            name="pillow_numpy_classic",
            available=True,
            is_ai_super_resolution=False,
            priority=4,
            models_found=["classical-lanczos-rl-unsharp"],
            reason="always available",
        ),
    }
    res = select_backend("auto", statuses=fake)
    assert res.selected == "pillow_numpy_classic"
    assert res.is_ai_super_resolution is False
    assert len(res.fallback_reasons) == 3
    assert "binary missing" in res.fallback_reasons[0]


def test_explicit_unavailable_backend_raises_loudly() -> None:
    fake = {
        "realesrgan_ncnn_vulkan": BackendStatus(
            name="realesrgan_ncnn_vulkan",
            available=False,
            is_ai_super_resolution=True,
            priority=1,
            reason="not installed",
        ),
        "realesrgan_pytorch": BackendStatus(
            name="realesrgan_pytorch",
            available=False,
            is_ai_super_resolution=True,
            priority=2,
            reason="not installed",
        ),
        "opencv_classic": BackendStatus(
            name="opencv_classic",
            available=False,
            is_ai_super_resolution=False,
            priority=3,
            reason="not installed",
        ),
        "pillow_numpy_classic": BackendStatus(
            name="pillow_numpy_classic",
            available=True,
            is_ai_super_resolution=False,
            priority=4,
            models_found=["classical-lanczos-rl-unsharp"],
        ),
    }
    with pytest.raises(BackendUnavailableError, match="not installed"):
        select_backend("realesrgan_ncnn_vulkan", statuses=fake)


def test_select_backend_prefers_ncnn_over_pytorch() -> None:
    fake = {
        "realesrgan_ncnn_vulkan": BackendStatus(
            name="realesrgan_ncnn_vulkan",
            available=True,
            is_ai_super_resolution=True,
            priority=1,
            executable_or_module="realesrgan-ncnn-vulkan",
            models_found=["realesrgan-x4plus"],
        ),
        "realesrgan_pytorch": BackendStatus(
            name="realesrgan_pytorch",
            available=True,
            is_ai_super_resolution=True,
            priority=2,
            models_found=["realesrgan-x4plus"],
        ),
        "opencv_classic": BackendStatus(
            name="opencv_classic", available=True, is_ai_super_resolution=False, priority=3
        ),
        "pillow_numpy_classic": BackendStatus(
            name="pillow_numpy_classic", available=True, is_ai_super_resolution=False, priority=4
        ),
    }
    res = select_backend("auto", statuses=fake)
    assert res.selected == "realesrgan_ncnn_vulkan"
    assert res.is_ai_super_resolution is True
    assert res.fallback_reasons == []


def test_pillow_fallback_preserves_alpha() -> None:
    from agent_sci_media.backends import _enhance_pillow_numpy

    img = Image.new("RGBA", (64, 48), (40, 120, 200, 128))
    out = _enhance_pillow_numpy(img, scale=2.0, deblur_strength=0.4)
    assert out.mode == "RGBA"
    assert out.size == (128, 96)
