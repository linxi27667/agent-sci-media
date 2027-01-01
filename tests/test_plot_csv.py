"""Tests for direct data-to-publication-SVG plot compiler (`plot_csv.py` / `plot-csv`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_sci_media.cli import main as cli_main
from agent_sci_media.plot_csv import (
    SUPPORTED_PALETTES,
    SUPPORTED_PLOT_KINDS,
    render_csv_plot,
)

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"


def test_plot_csv_line_with_confidence_bands_and_bars(tmp_path: Path) -> None:
    res = render_csv_plot(
        data_path=EXAMPLES_DIR / "plot_line_ci_example.csv",
        out_dir=tmp_path / "line_out",
        kind="line",
        title="Training Convergence",
        x_label="Epoch",
        y_label="Accuracy (%)",
        palette="okabe-ito",
        error_style="both",
        ref_y=90.0,
        ref_label="Target 90%",
        export_png=False,
    )
    assert res["kind"] == "line"
    assert res["palette"] == "okabe-ito"
    assert res["geometry_check"]["passed"] is True
    assert res["geometry_check"]["diagonal_lines"] == 0
    assert res["stats"]["series_count"] == 3
    assert res["stats"]["point_count"] == 24
    svg_txt = Path(res["svg_path"]).read_text(encoding="utf-8")
    assert 'fill-opacity="0.16"' in svg_txt  # confidence band
    assert "Target 90%" in svg_txt
    assert "#0072B2" in svg_txt  # Okabe-Ito blue
    assert Path(res["html_path"]).is_file()


def test_plot_csv_tidy_long_line_and_json_input(tmp_path: Path) -> None:
    rows = [
        {"step": 1, "method": "Ours", "score": 0.72, "ci_lo": 0.68, "ci_hi": 0.76},
        {"step": 2, "method": "Ours", "score": 0.85, "ci_lo": 0.82, "ci_hi": 0.88},
        {"step": 1, "method": "Base", "score": 0.65, "ci_lo": 0.60, "ci_hi": 0.70},
        {"step": 2, "method": "Base", "score": 0.74, "ci_lo": 0.70, "ci_hi": 0.78},
    ]
    json_path = tmp_path / "tidy.json"
    json_path.write_text(json.dumps({"title": "Tidy Curve", "rows": rows}), encoding="utf-8")

    res = render_csv_plot(
        data_path=json_path,
        out_dir=tmp_path / "tidy_out",
        kind="line",
        x_col="step",
        y_col="score",
        series_col="method",
        ci_low_col="ci_lo",
        ci_high_col="ci_hi",
        palette="ieee",
        export_png=False,
    )
    assert res["geometry_check"]["passed"] is True
    assert res["stats"]["series_count"] == 2
    assert res["stats"]["point_count"] == 4


def test_plot_csv_grouped_bar_with_significance_brackets(tmp_path: Path) -> None:
    res = render_csv_plot(
        data_path=EXAMPLES_DIR / "plot_bar_sig_example.csv",
        out_dir=tmp_path / "bar_out",
        kind="bar",
        title="Ablation Grouped Bar",
        palette="ieee",
        significance=[
            "Bench-A:Baseline:Ours_Hybrid:***",
            {"group": "Bench-B", "pair": ["Dense_CNN", "Ours_Hybrid"], "label": "**"},
        ],
        export_png=False,
    )
    assert res["geometry_check"]["passed"] is True
    assert res["geometry_check"]["diagonal_lines"] == 0
    assert res["stats"]["series_count"] == 3
    assert res["stats"]["significance_count"] == 2
    svg_txt = Path(res["svg_path"]).read_text(encoding="utf-8")
    assert "***" in svg_txt and "**" in svg_txt


def test_plot_csv_scatter_pareto_frontier(tmp_path: Path) -> None:
    res = render_csv_plot(
        data_path=EXAMPLES_DIR / "plot_pareto_example.csv",
        out_dir=tmp_path / "pareto_out",
        kind="scatter",
        title="Latency vs Accuracy Pareto",
        pareto="max-y,min-x",
        palette="okabe-ito",
        export_png=False,
    )
    assert res["geometry_check"]["passed"] is True
    assert res["geometry_check"]["diagonal_lines"] == 0
    # Verify exact non-dominated points: Tiny-v1 (4.2,81.4), Tiny-v2 (6.5,86.2), Ours-S (9.4,91.9), Ours-M (16.2,94.8), Ours-L (26.8,96.1)
    pareto_labels = [p["label"] for p in res["stats"]["pareto_points"]]
    assert pareto_labels == ["Tiny-v1", "Tiny-v2", "Ours-S", "Ours-M", "Ours-L"]
    assert res["stats"]["pareto_count"] == 5


def test_plot_csv_heatmap_confusion_and_diverging_correlation(tmp_path: Path) -> None:
    # 1. Confusion matrix with row normalization
    res_cm = render_csv_plot(
        data_path=EXAMPLES_DIR / "plot_heatmap_example.csv",
        out_dir=tmp_path / "hm_cm",
        kind="heatmap",
        title="Confusion Matrix",
        normalize_rows=True,
        export_png=False,
    )
    assert res_cm["geometry_check"]["passed"] is True
    assert res_cm["stats"]["rows"] == 4 and res_cm["stats"]["cols"] == 4
    assert res_cm["stats"]["colormap"] == "teal"
    svg_cm = Path(res_cm["svg_path"]).read_text(encoding="utf-8")
    assert "94.0%" in svg_cm

    # 2. Correlation matrix with negative values auto-selects colorblind-safe diverging map
    corr_data = {
        "title": "Feature Correlation",
        "rows": ["F1", "F2", "F3"],
        "cols": ["F1", "F2", "F3"],
        "values": [[1.0, -0.78, 0.42], [-0.78, 1.0, -0.15], [0.42, -0.15, 1.0]],
    }
    res_corr = render_csv_plot(
        data=corr_data,
        out_dir=tmp_path / "hm_corr",
        kind="heatmap",
        export_png=False,
    )
    assert res_corr["geometry_check"]["passed"] is True
    assert res_corr["stats"]["colormap"] == "diverging"


def test_plot_csv_cli_end_to_end_and_palettes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_dir = tmp_path / "cli_plots"
    assert (
        cli_main(
            [
                "plot-csv",
                str(EXAMPLES_DIR / "plot_bar_sig_example.csv"),
                "--out-dir",
                str(out_dir),
                "--kind",
                "bar",
                "--palette",
                "nature",
                "--sig",
                "Bench-A:Baseline:Ours_Hybrid:***",
                "--no-png",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "bar"
    assert payload["palette"] == "nature"
    assert Path(payload["svg_path"]).is_file()
    assert Path(payload["html_path"]).is_file()
    assert set(SUPPORTED_PLOT_KINDS) == {"line", "bar", "scatter", "heatmap"}
    assert "okabe-ito" in SUPPORTED_PALETTES and "ieee" in SUPPORTED_PALETTES
