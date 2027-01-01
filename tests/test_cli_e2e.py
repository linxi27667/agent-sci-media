from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "agent_sci_media.cli", *args],
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )


def test_cli_full_end_to_end_pipeline(tmp_path: Path) -> None:
    # 1. backends --json
    p_back = _run_cli("backends", "--json")
    assert p_back.returncode == 0, p_back.stderr
    bdata = json.loads(p_back.stdout)
    assert "auto_selected" in bdata

    # 2. templates --json
    p_tpl = _run_cli("templates", "--json")
    assert p_tpl.returncode == 0
    tdata = json.loads(p_tpl.stdout)
    assert len(tdata["templates"]) == 14
    tpl_names = {t["name"] for t in tdata["templates"]}
    assert {
        "timing_wave",
        "hardware_topology",
        "metric_chart",
        "roadmap",
        "state_machine",
        "ablation_table",
        "hardware_block_diagram",
        "protocol_sequence",
        "confusion_matrix",
        "ablation_bars",
    }.issubset(tpl_names)

    # 3. Synthetic blurry figure directory -> audit -> enhance -> re-audit
    figs = tmp_path / "figs"
    figs.mkdir()
    im = Image.new("RGB", (240, 180), (235, 238, 244))
    d = ImageDraw.Draw(im)
    for x in range(10, 230, 18):
        d.line((x, 10, x, 170), fill=(40, 52, 72), width=2)
    d.rectangle((40, 40, 180, 130), outline=(191, 69, 32), width=4)
    im = im.filter(ImageFilter.GaussianBlur(radius=2.0))
    src = figs / "fig_blurry.png"
    im.save(src, format="PNG")

    p_aud = _run_cli(
        "audit",
        str(figs),
        "--out-json",
        str(tmp_path / "audit.json"),
        "--out-md",
        str(tmp_path / "audit.md"),
        "--json",
    )
    assert p_aud.returncode == 0, p_aud.stderr
    adata = json.loads(p_aud.stdout)
    assert adata["summary"]["fail"] >= 1

    enh_dir = tmp_path / "enhanced"
    p_enh = _run_cli(
        "enhance",
        str(src),
        "--out",
        str(enh_dir / "fig_blurry.png"),
        "--scale",
        "4",
        "--dpi",
        "300",
        "--format",
        "png",
        "--json",
    )
    assert p_enh.returncode == 0, p_enh.stderr
    edata = json.loads(p_enh.stdout)
    assert edata["output_size"] == [960, 720]
    assert edata["sharpness_gain_vs_bilinear"] > 1.1
    assert Path(edata["contact_sheet_path"]).is_file()

    # 4. diagram rendering
    p_dia = _run_cli(
        "diagram",
        str(REPO_ROOT / "examples" / "arch_example.json"),
        "--out-dir",
        str(tmp_path / "diagrams"),
        "--no-png",
        "--json",
    )
    assert p_dia.returncode == 0, p_dia.stderr
    ddata = json.loads(p_dia.stdout)
    assert ddata["geometry_check"]["passed"] is True
    assert Path(ddata["svg_path"]).is_file()
