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


def test_all_example_templates_render_valid_accessible_svg(tmp_path: Path) -> None:
    expected = {
        "arch_example.json": "architecture",
        "flowchart_example.json": "flowchart",
        "layered_example.json": "layered_stack",
        "matrix_example.json": "comparison_matrix",
        "timing_wave_example.json": "timing_wave",
        "hardware_topology_example.json": "hardware_topology",
        "metric_chart_example.json": "metric_chart",
        "metric_chart_line_example.json": "metric_chart",
        "roadmap_example.json": "roadmap",
        "roadmap_milestone_example.json": "roadmap",
        "state_machine_example.json": "state_machine",
        "ablation_table_example.json": "ablation_table",
        "hardware_block_diagram_example.json": "hardware_block_diagram",
        "protocol_sequence_example.json": "protocol_sequence",
        "confusion_matrix_example.json": "confusion_matrix",
        "ablation_bars_example.json": "ablation_bars",
    }
    assert len(list_templates()) == 14
    for filename, tpl in expected.items():
        spec_path = EXAMPLES_DIR / filename
        out_dir = tmp_path / spec_path.stem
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


def test_new_engineering_templates_across_light_dark_and_mono_skins(tmp_path: Path) -> None:
    specs = [
        EXAMPLES_DIR / "timing_wave_example.json",
        EXAMPLES_DIR / "hardware_topology_example.json",
        EXAMPLES_DIR / "metric_chart_example.json",
        EXAMPLES_DIR / "metric_chart_line_example.json",
        EXAMPLES_DIR / "roadmap_example.json",
        EXAMPLES_DIR / "roadmap_milestone_example.json",
        EXAMPLES_DIR / "state_machine_example.json",
        EXAMPLES_DIR / "ablation_table_example.json",
        EXAMPLES_DIR / "hardware_block_diagram_example.json",
        EXAMPLES_DIR / "protocol_sequence_example.json",
        EXAMPLES_DIR / "confusion_matrix_example.json",
        EXAMPLES_DIR / "ablation_bars_example.json",
    ]
    for skin_name in ("academic", "mono-print", "dark"):
        for spec_path in specs:
            res = render_diagram_from_file(
                spec_path,
                tmp_path / skin_name / spec_path.stem,
                skin_name=skin_name,
                export_png=False,
            )
            assert res["contrast"]["passed"], f"Skin {skin_name} failed contrast"
            assert res["geometry_check"]["passed"], f"{spec_path.name} ({skin_name}): {res['geometry_check']['issues']}"
            assert res["geometry_check"]["diagonal_lines"] == 0
            assert res["geometry_check"]["font_warnings"] == []
            svg_text = Path(res["svg_path"]).read_text(encoding="utf-8")
            assert 'data-diagram-type="' in svg_text


def test_metric_chart_bar_truncation_warning_and_zero_baseline(tmp_path: Path) -> None:
    # Truncated bar chart emits honest-data notice and axis-break path
    res_trunc = render_diagram(
        {
            "template": "metric_chart",
            "chart_type": "grouped_bar",
            "title": "Truncated Bar",
            "y_min": 20,
            "categories": ["A", "B"],
            "series": [{"name": "M1", "values": [24, 28], "focal": True}],
        },
        tmp_path / "trunc",
        export_png=False,
    )
    assert any("does not start at 0" in w for w in res_trunc["warnings"])
    assert res_trunc["geometry_check"]["passed"] is True

    # All-zero dataset stays finite and geometry-valid
    res_zero = render_diagram(
        {
            "template": "metric_chart",
            "chart_type": "grouped_bar",
            "title": "Zero Bar",
            "categories": ["A", "B"],
            "series": [{"name": "M1", "values": [0, 0]}],
        },
        tmp_path / "zero",
        export_png=False,
    )
    assert res_zero["geometry_check"]["passed"] is True


def test_hardware_topology_multihop_bypass_and_timing_unknown_states(tmp_path: Path) -> None:
    res_hw = render_diagram(
        {
            "template": "hardware_topology",
            "title": "Multi-hop Bypass Test",
            "domains": [
                {"id": "d1", "name": "Power", "nodes": [{"id": "n1", "name": "Vin"}]},
                {"id": "d2", "name": "Core", "nodes": [{"id": "n2", "name": "MCU", "focal": True}]},
                {"id": "d3", "name": "IO", "nodes": [{"id": "n3", "name": "CAN"}]},
            ],
            "connections": [
                {"from": "n1", "to": "n2", "label": "3.3V", "role": "accent"},
                {"from": "n1", "to": "n3", "label": "VBAT_EXT", "role": "link"},
                {"from": "n2", "to": "n3", "label": "CAN_TX/RX"},
            ],
        },
        tmp_path / "hw",
        export_png=False,
    )
    assert res_hw["geometry_check"]["passed"] is True
    assert res_hw["geometry_check"]["diagonal_lines"] == 0

    res_tw = render_diagram(
        {
            "template": "timing_wave",
            "title": "Wave States",
            "slots": 8,
            "signals": [
                {"name": "CLK", "kind": "clock", "wave": "P......."},
                {"name": "DATA", "kind": "logic", "wave": "z0x1x0z1"},
                {"name": "BUS", "kind": "bus", "segments": [
                    {"start": 0, "end": 2, "label": "X", "state": "x"},
                    {"start": 2, "end": 6, "label": "PKT 0x7E", "focal": True},
                    {"start": 6, "end": 8, "label": "Hi-Z", "state": "z"},
                ]},
            ],
            "edges": [
                {"slot": 2, "label": "Edge A", "role": "accent"},
                {"slot": 2.3, "label": "Edge B", "role": "link"},
            ],
        },
        tmp_path / "tw",
        export_png=False,
    )
    assert res_tw["geometry_check"]["passed"] is True
    assert res_tw["geometry_check"]["diagonal_lines"] == 0


def test_roadmap_gantt_and_milestone_collision_free(tmp_path: Path) -> None:
    res_ms = render_diagram(
        {
            "template": "roadmap",
            "mode": "milestone",
            "title": "Dense Milestones",
            "timeline_unit": "W",
            "milestones": [
                {"at": 1, "label": "阶段节点一"},
                {"at": 1.4, "label": "阶段节点二"},
                {"at": 1.8, "label": "阶段节点三", "focal": True},
                {"at": 2.2, "label": "阶段节点四"},
                {"at": 8, "label": "最终验收答辩"},
            ],
        },
        tmp_path / "ms",
        export_png=False,
    )
    assert res_ms["geometry_check"]["passed"] is True
    assert res_ms["geometry_check"]["overlaps"] == []
    assert res_ms["geometry_check"]["out_of_bounds"] == []


def test_state_machine_and_ablation_table_edge_cases(tmp_path: Path) -> None:
    # CJK state machine with auto-grid, bidirectional pair, self-loop, final state
    res_fsm = render_diagram(
        {
            "template": "state_machine",
            "title": "协议握手状态机",
            "states": [
                {"id": "s0", "label": "空闲", "kind": "initial"},
                {"id": "s1", "label": "同步中", "entry_action": "send_syn()"},
                {"id": "s2", "label": "已连接", "focal": True},
                {"id": "s3", "label": "完成", "kind": "final"},
            ],
            "transitions": [
                {"from": "s0", "to": "s0", "guard": "未触发"},
                {"from": "s0", "to": "s1", "event": "启动"},
                {"from": "s1", "to": "s0", "event": "超时", "dashed": True},
                {"from": "s1", "to": "s2", "event": "ACK"},
                {"from": "s2", "to": "s3", "event": "结束"},
                {"from": "s0", "to": "s2", "event": "快速恢复", "role": "link"},
            ],
        },
        tmp_path / "fsm",
        export_png=False,
    )
    assert res_fsm["geometry_check"]["passed"] is True
    assert res_fsm["geometry_check"]["diagonal_lines"] == 0
    assert res_fsm["geometry_check"]["font_warnings"] == []

    # Flat-metric ablation table with automatic bold-best, underline 2nd, and delta badge
    res_abl = render_diagram(
        {
            "template": "ablation_table",
            "title": "Compact Ablation",
            "metrics": [
                {"key": "f1", "label": "F1 (%)", "higher_is_better": True, "precision": 1},
                {"key": "lat", "label": "Latency (ms)", "higher_is_better": False, "precision": 1},
            ],
            "rows": [
                {"name": "Base", "baseline": True, "values": {"f1": 80.0, "lat": 12.5}},
                {"name": "Variant A", "values": {"f1": 86.5, "lat": 10.2}},
                {"name": "Ours", "focal": True, "values": {"f1": 92.4, "lat": 8.4}},
            ],
        },
        tmp_path / "abl",
        export_png=False,
    )
    assert res_abl["geometry_check"]["passed"] is True
    svg_abl = Path(res_abl["svg_path"]).read_text(encoding="utf-8")
    assert "+12.4" in svg_abl
    assert "-4.1" in svg_abl


def test_docs_gallery_is_zero_cdn_and_embeds_all_10_templates() -> None:
    docs_html = Path(__file__).resolve().parent.parent / "docs" / "index.html"
    assert docs_html.is_file(), "docs/index.html gallery must exist"
    text = docs_html.read_text(encoding="utf-8")
    lowered = text.lower()
    assert "fonts.googleapis.com" not in lowered
    assert "unpkg.com" not in lowered
    assert "jsdelivr.net" not in lowered
    assert "<script src=" not in lowered
    assert "<link rel=\"stylesheet\"" not in lowered
    for tpl in (
        "architecture",
        "flowchart",
        "layered_stack",
        "comparison_matrix",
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
        "plot-csv-line",
        "plot-csv-bar",
        "plot-csv-scatter",
        "plot-csv-heatmap",
    ):
        assert f'data-template="{tpl}"' in text
    assert text.count("<svg ") == 18

