from __future__ import annotations

from pathlib import Path

import yaml
from PIL import Image

from agent_sci_media.diagram import list_templates, render_diagram, render_diagram_from_file
from agent_sci_media.diagram.svg_primitives import check_svg_geometry
from agent_sci_media.diagram.themes import (
    SKINS,
    estimate_text_width,
    validate_skin_contrast,
)

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


def test_all_skins_pass_wcag_aa_contrast() -> None:
    for name, skin in SKINS.items():
        res = validate_skin_contrast(skin, min_ratio=4.5)
        assert res["passed"], f"Skin '{name}' failed contrast: {res['failures']}"


def test_cjk_width_budget_counts_full_width_and_ascii_separately() -> None:
    mixed = "架构图 v2.1"
    w_mixed = estimate_text_width(mixed, 12.0)
    w_ascii = estimate_text_width("v2.1", 12.0)
    assert w_mixed > w_ascii + 30


def test_all_four_example_templates_render_valid_accessible_svg(tmp_path: Path) -> None:
    expected = {
        "arch_example.json": "architecture",
        "flowchart_example.json": "flowchart",
        "layered_example.json": "layered_stack",
        "matrix_example.json": "comparison_matrix",
    }
    assert len(list_templates()) == 4
    for filename, tpl in expected.items():
        spec_path = EXAMPLES_DIR / filename
        out_dir = tmp_path / tpl
        res = render_diagram_from_file(spec_path, out_dir, dpi=300, export_png=False)
        assert res["template"] == tpl
        svg_text = Path(res["svg_path"]).read_text(encoding="utf-8")
        geom = check_svg_geometry(svg_text)
        assert geom["passed"], f"{filename} geometry failed: {geom['issues']}"
        assert geom["diagonal_lines"] == 0
        assert geom["text_count"] > 0
        assert geom["min_font_size"] is not None and geom["min_font_size"] >= 8.0
        assert geom["font_warnings"] == [], f"{filename} font warnings: {geom['font_warnings']}"
        assert Path(res["html_path"]).is_file()
        # Offline font_source='system' must contain zero Google Fonts requests
        html_text = Path(res["html_path"]).read_text(encoding="utf-8")
        assert "fonts.googleapis.com" not in html_text


def test_yaml_spec_and_png_export_if_rasterizer_available(tmp_path: Path) -> None:
    spec = {
        "template": "flowchart",
        "slug": "yaml-test-flow",
        "title": "YAML 流程图测试",
        "direction": "tb",
        "nodes": [
            {"id": "a", "type": "terminal", "label": "开始"},
            {"id": "b", "type": "focal", "label": "处理步骤"},
            {"id": "c", "type": "terminal", "label": "完成"},
        ],
        "edges": [
            {"from": "a", "to": "b", "label": "输入"},
            {"from": "b", "to": "c", "label": "输出"},
        ],
    }
    yml_path = tmp_path / "flow.yaml"
    yml_path.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")

    res = render_diagram_from_file(yml_path, tmp_path / "out", dpi=300, export_png=True)
    assert res["geometry_check"]["passed"] is True
    if res["png_path"]:
        with Image.open(res["png_path"]) as im:
            assert im.width >= 760
            assert round(im.info["dpi"][0]) == 300


def test_focal_budget_warning_emitted_when_exceeding_two(tmp_path: Path) -> None:
    spec = {
        "template": "architecture",
        "title": "Budget Test",
        "hub": {
            "name": "Hub",
            "modules": [
                {"name": "M1", "focal": True},
                {"name": "M2", "focal": True},
                {"name": "M3", "focal": True},
            ],
        },
    }
    res = render_diagram(spec, tmp_path, export_png=False)
    assert any("focal elements marked" in w for w in res["warnings"])
