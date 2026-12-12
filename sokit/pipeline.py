"""End-to-end offline DuckDB pipeline runner (`python -m sokit.pipeline`)."""

from __future__ import annotations

import argparse
from pathlib import Path

from sokit.charts import generate_all_charts
from sokit.warehouse import PROJECT_ROOT, StackOverflowWarehouse


def run_pipeline(
    raw_dir: Path | None = None,
    export_dir: Path | None = None,
    images_dir: Path | None = None,
    snapshot_path: Path | None = None,
    seed: int = 42,
) -> dict:
    raw_dir = raw_dir or (PROJECT_ROOT / "data" / "raw")
    export_dir = export_dir or (PROJECT_ROOT / "data" / "export")
    images_dir = images_dir or (PROJECT_ROOT / "images")
    snapshot_path = snapshot_path or (PROJECT_ROOT / "assets" / "readout_snapshot.json")

    wh = StackOverflowWarehouse()
    try:
        mode = wh.build_from_source(raw_dir=raw_dir, seed=seed)
        csv_paths = wh.export_csvs(export_dir=export_dir)
        wh.write_snapshot(output_path=snapshot_path)
        chart_paths = generate_all_charts(wh, images_dir=images_dir)
        snapshot = wh.build_snapshot()
    finally:
        wh.close()

    print(f"[sokit.pipeline] Data source mode: {mode}")
    print(f"[sokit.pipeline] Raw rows -> questions={snapshot['raw_table_counts']['posts_questions']:,}, "
          f"answers={snapshot['raw_table_counts']['posts_answers']:,}, users={snapshot['raw_table_counts']['users']:,}")
    audit = snapshot["bridge_conservation_audit"]
    print(
        f"[sokit.pipeline] Bridge audit -> fact_rows={audit['fact_question_rows']:,}, "
        f"bridge_rows={audit['bridge_raw_rows']:,} (naive +{audit['naive_join_inflation_pct']}%), "
        f"conserved_sum={audit['bridge_conserved_sum']:,.2f} ({audit['conserved_weight_inflation_pct']}% inflation)"
    )
    print(f"[sokit.pipeline] Exported {len(csv_paths)} CSVs to {export_dir}")
    print(f"[sokit.pipeline] Wrote snapshot to {snapshot_path}")
    print(f"[sokit.pipeline] Generated {len(chart_paths)} charts in {images_dir}")
    return snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description="Run offline DuckDB Stack Overflow warehouse pipeline.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for deterministic simulation.")
    args = parser.parse_args()
    run_pipeline(seed=args.seed)


if __name__ == "__main__":
    main()
