"""DuckDB warehouse executor for the Stack Overflow Contributor Funnel Warehouse."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import duckdb
import pandas as pd

from sokit.simulate import load_or_generate


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SQL_PATH = PROJECT_ROOT / "sql" / "duckdb_stackoverflow.sql"


class StackOverflowWarehouse:
    """Runs the offline DuckDB Stack Overflow warehouse SQL against raw or simulated tables."""

    def __init__(
        self,
        db_path: str = ":memory:",
        sql_path: Path = DEFAULT_SQL_PATH,
    ) -> None:
        self.db_path = db_path
        self.sql_path = Path(sql_path)
        self.conn = duckdb.connect(database=self.db_path)
        self.data_source_mode = "unloaded"
        self.raw_counts: Dict[str, int] = {}

    def close(self) -> None:
        self.conn.close()

    def load_dataframes(
        self,
        users: pd.DataFrame,
        posts_questions: pd.DataFrame,
        posts_answers: pd.DataFrame,
        source_mode: str = "custom_dataframes",
    ) -> None:
        """Register raw Stack Overflow tables and execute the DuckDB SQL warehouse script."""
        self.data_source_mode = source_mode
        self.raw_counts = {
            "users": int(len(users)),
            "posts_questions": int(len(posts_questions)),
            "posts_answers": int(len(posts_answers)),
        }

        self.conn.register("_raw_users", users)
        self.conn.register("_raw_questions", posts_questions)
        self.conn.register("_raw_answers", posts_answers)

        self.conn.execute("CREATE OR REPLACE TABLE users AS SELECT * FROM _raw_users;")
        self.conn.execute("CREATE OR REPLACE TABLE posts_questions AS SELECT * FROM _raw_questions;")
        self.conn.execute("CREATE OR REPLACE TABLE posts_answers AS SELECT * FROM _raw_answers;")

        self.conn.unregister("_raw_users")
        self.conn.unregister("_raw_questions")
        self.conn.unregister("_raw_answers")

        sql_script = self.sql_path.read_text(encoding="utf-8")
        self.conn.execute(sql_script)

    def build_from_source(self, raw_dir: Optional[Path] = None, seed: int = 42) -> str:
        """Load CSVs from `raw_dir` or generate deterministic 50k/82k tables (`seed=42`)."""
        tables, mode = load_or_generate(raw_dir=raw_dir, seed=seed)
        self.load_dataframes(
            users=tables["users"],
            posts_questions=tables["posts_questions"],
            posts_answers=tables["posts_answers"],
            source_mode=mode,
        )
        return mode

    def query(self, sql: str) -> pd.DataFrame:
        return self.conn.execute(sql).df()

    def get_bridge_conservation_audit(self) -> pd.DataFrame:
        return self.query("SELECT * FROM v_bridge_conservation_audit;")

    def get_tag_sla_metrics(self) -> pd.DataFrame:
        return self.query("SELECT * FROM v_tag_sla_metrics;")

    def get_onboarding_funnel_2way(self) -> pd.DataFrame:
        return self.query("SELECT * FROM v_onboarding_funnel_retention;")

    def get_onboarding_funnel_4way(self) -> pd.DataFrame:
        return self.query("SELECT * FROM v_onboarding_funnel_4way;")

    def get_monthly_trends(self) -> pd.DataFrame:
        return self.query("SELECT * FROM v_monthly_ecosystem_trends;")

    def get_contributor_onboarding(self) -> pd.DataFrame:
        return self.query("SELECT * FROM fact_contributor_onboarding;")

    def get_fact_questions(self, limit: Optional[int] = None) -> pd.DataFrame:
        sql = "SELECT * FROM fact_questions ORDER BY creation_date, question_id"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        return self.query(sql + ";")

    def get_bridge_question_tags(self, limit: Optional[int] = None) -> pd.DataFrame:
        sql = "SELECT * FROM bridge_question_tags ORDER BY question_id, tag_position"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        return self.query(sql + ";")

    def export_csvs(self, export_dir: Path) -> List[Path]:
        """Export warehouse tables and views to CSVs for Looker Studio / BI consumption."""
        export_dir = Path(export_dir)
        export_dir.mkdir(parents=True, exist_ok=True)

        exports = {
            "fact_questions.csv": "SELECT * FROM fact_questions ORDER BY question_id;",
            "bridge_question_tags.csv": "SELECT * FROM bridge_question_tags ORDER BY question_id, tag_position;",
            "tag_sla_metrics.csv": "SELECT * FROM v_tag_sla_metrics;",
            "onboarding_funnel_2way.csv": "SELECT * FROM v_onboarding_funnel_retention;",
            "onboarding_funnel_4way.csv": "SELECT * FROM v_onboarding_funnel_4way;",
            "bridge_conservation_audit.csv": "SELECT * FROM v_bridge_conservation_audit;",
            "monthly_ecosystem_trends.csv": "SELECT * FROM v_monthly_ecosystem_trends;",
        }

        written: List[Path] = []
        for filename, sql in exports.items():
            out_path = export_dir / filename
            df = self.query(sql)
            df.to_csv(out_path, index=False)
            written.append(out_path)
        return written

    def build_snapshot(self) -> Dict[str, Any]:
        """Compile verified summary KPIs and analytical tables for `assets/readout_snapshot.json`."""
        audit = self.get_bridge_conservation_audit().iloc[0].to_dict()
        tag_sla = self.get_tag_sla_metrics()
        funnel_2way = self.get_onboarding_funnel_2way()
        funnel_4way = self.get_onboarding_funnel_4way()
        monthly = self.get_monthly_trends()
        overall_q = self.query(
            """
            SELECT
              COUNT(*) AS total_questions,
              SUM(CASE WHEN is_answered THEN 1 ELSE 0 END) AS answered_questions,
              ROUND(SUM(CASE WHEN is_answered THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS overall_answer_rate_pct,
              ROUND(SUM(CASE WHEN accepted_within_24h THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS overall_accepted_24h_pct,
              ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY minutes_to_first_answer), 2) AS global_median_first_answer_mins,
              ROUND(PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY minutes_to_first_answer), 2) AS global_p90_first_answer_mins
            FROM fact_questions;
            """
        ).iloc[0].to_dict()

        mature_summary = self.query(
            """
            SELECT
              COUNT(*) AS total_onboarded_users,
              SUM(CASE WHEN is_mature_90d_cohort THEN 1 ELSE 0 END) AS mature_90d_users
            FROM fact_contributor_onboarding;
            """
        ).iloc[0].to_dict()

        # Clean JSON-serializable conversion
        def _clean_records(df: pd.DataFrame) -> List[Dict[str, Any]]:
            records = df.to_dict(orient="records")
            cleaned = []
            for row in records:
                item = {}
                for k, v in row.items():
                    if pd.isna(v):
                        item[k] = None
                    elif hasattr(v, "isoformat"):
                        item[k] = v.isoformat()
                    elif hasattr(v, "item"):
                        item[k] = v.item()
                    else:
                        item[k] = v
                cleaned.append(item)
            return cleaned

        clean_audit = {k: (v.item() if hasattr(v, "item") else v) for k, v in audit.items()}
        clean_overall = {k: (v.item() if hasattr(v, "item") else v) for k, v in overall_q.items()}
        clean_mature = {k: (v.item() if hasattr(v, "item") else v) for k, v in mature_summary.items()}

        return {
            "data_source_mode": self.data_source_mode,
            "raw_table_counts": self.raw_counts,
            "overall_metrics": clean_overall,
            "onboarding_cohort_counts": clean_mature,
            "bridge_conservation_audit": clean_audit,
            "tag_sla_metrics": _clean_records(tag_sla),
            "onboarding_funnel_2way": _clean_records(funnel_2way),
            "onboarding_funnel_4way": _clean_records(funnel_4way),
            "monthly_trends": _clean_records(monthly),
        }

    def write_snapshot(self, output_path: Path) -> Path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot = self.build_snapshot()
        output_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        return output_path
