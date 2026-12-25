from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from agent_sci_media.doctor import render_doctor_text, run_doctor


def test_doctor_report_schema_and_honesty() -> None:
    report = run_doctor()
    assert report["overall_status"] in {"ready_ai", "ready_classic_only", "degraded"}
    assert "honest_summary" in report
    assert "gpu_probe" in report
    assert "model_search_dirs" in report
    assert "env_vars" in report
    assert "remediation_steps" in report

    check_ids = {c["id"] for c in report["checks"]}
    assert {
        "pillow",
        "numpy",
        "pyyaml",
        "opencv",
        "realesrgan_ncnn_vulkan",
        "pytorch_cuda",
        "realesrgan_pytorch_pkgs",
        "playwright",
        "browser_cli",
        "cairosvg",
    }.issubset(check_ids)

    # Honesty invariant: if auto backend is not AI, summary must explicitly say so
    if not report["auto_is_ai_super_resolution"]:
        assert "NOT available" in report["honest_summary"] or "classical" in report["honest_summary"].lower()
        assert any(
            "realesrgan-ncnn-vulkan" in step["goal"] for step in report["remediation_steps"]
        )

    text = render_doctor_text(report)
    assert "Environment Doctor" in text
    assert "Model Weight Search Directories:" in text


def test_doctor_cli_json_and_text() -> None:
    p_json = subprocess.run(
        [sys.executable, "-m", "agent_sci_media.cli", "doctor", "--json"],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert p_json.returncode == 0, p_json.stderr
    data = json.loads(p_json.stdout)
    assert data["overall_status"] in {"ready_ai", "ready_classic_only", "degraded"}

    p_txt = subprocess.run(
        [sys.executable, "-m", "agent_sci_media.cli", "doctor"],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert p_txt.returncode == 0, p_txt.stderr
    assert "Status :" in p_txt.stdout


def test_doctor_reports_missing_ncnn_weights_honestly(monkeypatch, tmp_path: Path) -> None:
    fake_bin = tmp_path / ("realesrgan-ncnn-vulkan.exe" if sys.platform == "win32" else "realesrgan-ncnn-vulkan")
    fake_bin.write_bytes(b"stub")
    monkeypatch.setenv("REALESRGAN_NCNN_BIN", str(fake_bin))

    report = run_doctor()
    ncnn_check = next(c for c in report["checks"] if c["id"] == "realesrgan_ncnn_vulkan")
    assert ncnn_check["status"] == "warn"
    assert "no sibling models" in ncnn_check["version_or_detail"]
    assert report["auto_is_ai_super_resolution"] is False or report["auto_selected_backend"] != "realesrgan_ncnn_vulkan"
