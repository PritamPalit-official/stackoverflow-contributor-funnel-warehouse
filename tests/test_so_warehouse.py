"""Unit tests for the Stack Overflow Contributor Funnel Warehouse (sokit + DuckDB SQL)."""

from __future__ import annotations

import pandas as pd
import pytest

from sokit.simulate import TARGET_ANSWERS, TARGET_QUESTIONS, load_or_generate
from sokit.warehouse import StackOverflowWarehouse


@pytest.fixture(scope="module")
def full_warehouse() -> StackOverflowWarehouse:
    wh = StackOverflowWarehouse()
    wh.build_from_source(raw_dir=None, seed=42)
    yield wh
    wh.close()


def test_full_dataset_counts_and_zero_bridge_inflation(full_warehouse: StackOverflowWarehouse) -> None:
    """Verify exact 50k/82k generation and 0.00% post-count inflation after UNNEST(STRING_SPLIT)."""
    assert full_warehouse.raw_counts["posts_questions"] == TARGET_QUESTIONS
    assert full_warehouse.raw_counts["posts_answers"] == TARGET_ANSWERS

    audit = full_warehouse.get_bridge_conservation_audit().iloc[0]
    assert int(audit["fact_question_rows"]) == TARGET_QUESTIONS
    assert int(audit["fact_distinct_questions"]) == TARGET_QUESTIONS
    assert int(audit["bridge_distinct_questions"]) == TARGET_QUESTIONS
    assert int(audit["bridge_raw_rows"]) > TARGET_QUESTIONS
    assert float(audit["naive_join_inflation_pct"]) > 100.0

    # Core bridge conservation invariant: SUM(tag_weight) == fact_question_rows (0.00% inflation)
    assert abs(float(audit["bridge_conserved_sum"]) - TARGET_QUESTIONS) < 1e-4
    assert abs(float(audit["conserved_weight_inflation_pct"])) < 1e-4
    assert abs(float(audit["distinct_count_inflation_pct"])) < 1e-4


def test_micro_bridge_unnest_weights() -> None:
    """Verify exact fractional tag weights (1/N) on multi-tag questions."""
    users = pd.DataFrame(
        {
            "id": [1, 2],
            "display_name": ["u1", "u2"],
            "reputation": [100, 200],
            "creation_date": pd.to_datetime(["2023-01-01", "2023-01-01"]),
            "location": ["Remote", "Remote"],
            "up_votes": [1, 1],
            "down_votes": [0, 0],
            "views": [10, 10],
        }
    )
    questions = pd.DataFrame(
        {
            "id": [10, 11, 12],
            "title": ["q10", "q11", "q12"],
            "body": ["b", "b", "b"],
            "accepted_answer_id": pd.Series([pd.NA, pd.NA, pd.NA], dtype="Int64"),
            "answer_count": [0, 0, 0],
            "comment_count": [0, 0, 0],
            "creation_date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
            "last_activity_date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
            "owner_user_id": [1, 1, 2],
            "score": [1, 2, 3],
            "tags": ["python|pandas|sql", "duckdb|sql", "pytorch|llm"],
            "view_count": [50, 60, 70],
        }
    )
    answers = pd.DataFrame(
        {
            "id": pd.Series([], dtype="int64"),
            "body": pd.Series([], dtype="object"),
            "creation_date": pd.to_datetime([]),
            "last_activity_date": pd.to_datetime([]),
            "owner_user_id": pd.Series([], dtype="int64"),
            "parent_id": pd.Series([], dtype="int64"),
            "score": pd.Series([], dtype="int64"),
        }
    )

    wh = StackOverflowWarehouse()
    try:
        wh.load_dataframes(users, questions, answers)
        audit = wh.get_bridge_conservation_audit().iloc[0]
        assert int(audit["fact_question_rows"]) == 3
        assert int(audit["bridge_raw_rows"]) == 7
        assert float(audit["bridge_conserved_sum"]) == pytest.approx(3.0, abs=1e-6)
        assert float(audit["conserved_weight_inflation_pct"]) == pytest.approx(0.0, abs=1e-6)

        bridge = wh.get_bridge_question_tags()
        q10_weights = bridge[bridge["question_id"] == 10]["tag_weight"].tolist()
        assert len(q10_weights) == 3
        assert all(w == pytest.approx(1.0 / 3.0, abs=1e-6) for w in q10_weights)
    finally:
        wh.close()


def test_first_value_sla_and_percentile_cont_accuracy() -> None:
    """Verify FIRST_VALUE picks chronologically earliest answer even when rows arrive out of order."""
    users = pd.DataFrame(
        {
            "id": [1, 2, 3],
            "display_name": ["asker", "ans1", "ans2"],
            "reputation": [50, 500, 600],
            "creation_date": pd.to_datetime(["2023-01-01"] * 3),
            "location": ["Remote"] * 3,
            "up_votes": [1, 5, 6],
            "down_votes": [0, 0, 0],
            "views": [10, 20, 30],
        }
    )
    questions = pd.DataFrame(
        {
            "id": [100, 101, 102],
            "title": ["q100", "q101", "q102"],
            "body": ["b", "b", "b"],
            "accepted_answer_id": pd.Series([1002, 1004, pd.NA], dtype="Int64"),
            "answer_count": [3, 1, 1],
            "comment_count": [0, 0, 0],
            "creation_date": pd.to_datetime(["2024-06-01 10:00:00", "2024-06-02 10:00:00", "2024-06-03 10:00:00"]),
            "last_activity_date": pd.to_datetime(["2024-06-01 15:00:00", "2024-06-02 11:00:00", "2024-06-03 12:00:00"]),
            "owner_user_id": [1, 1, 1],
            "score": [2, 3, 1],
            "tags": ["duckdb|sql", "duckdb|sql", "duckdb|sql"],
            "view_count": [100, 110, 120],
        }
    )
    # Note: Answer 1001 (+120m) is inserted BEFORE Answer 1002 (+15m) to test ORDER BY creation_date ASC
    answers = pd.DataFrame(
        {
            "id": [1001, 1002, 1003, 1004, 1005],
            "body": ["a"] * 5,
            "creation_date": pd.to_datetime(
                [
                    "2024-06-01 12:00:00",  # +120m for q100
                    "2024-06-01 10:15:00",  # +15m for q100 (TRUE first answer)
                    "2024-06-01 15:00:00",  # +300m for q100
                    "2024-06-02 10:45:00",  # +45m for q101
                    "2024-06-03 11:30:00",  # +90m for q102
                ]
            ),
            "last_activity_date": pd.to_datetime(["2024-06-01 12:00:00"] * 5),
            "owner_user_id": [2, 3, 2, 2, 3],
            "parent_id": [100, 100, 100, 101, 102],
            "score": [1, 5, 0, 3, 1],
        }
    )

    wh = StackOverflowWarehouse()
    try:
        wh.load_dataframes(users, questions, answers)
        fq = wh.get_fact_questions().set_index("question_id")
        assert int(fq.loc[100, "first_answer_id"]) == 1002
        assert float(fq.loc[100, "minutes_to_first_answer"]) == pytest.approx(15.0, abs=1e-6)
        assert float(fq.loc[101, "minutes_to_first_answer"]) == pytest.approx(45.0, abs=1e-6)
        assert float(fq.loc[102, "minutes_to_first_answer"]) == pytest.approx(90.0, abs=1e-6)

        # Sample [15.0, 45.0, 90.0] -> P50 = 45.0, P90 = 45 + 0.8 * (90 - 45) = 81.0
        tag_sla = wh.get_tag_sla_metrics().set_index("tag")
        assert float(tag_sla.loc["duckdb", "median_first_answer_mins"]) == pytest.approx(45.0, abs=1e-4)
        assert float(tag_sla.loc["duckdb", "p90_first_answer_mins"]) == pytest.approx(81.0, abs=1e-4)
    finally:
        wh.close()


def test_onboarding_90d_retention_delta_micro_and_full(full_warehouse: StackOverflowWarehouse) -> None:
    """Verify 90-day onboarding funnel logic on micro fixture and full 50k/82k warehouse."""
    # 1. Full warehouse check: Accepted <24h strongly outperforms >24h / Unanswered
    f2 = full_warehouse.get_onboarding_funnel_2way().set_index("onboarding_outcome_2way")
    fast_ret = float(f2.loc["Accepted <24h", "retention_90d_pct"])
    slow_ret = float(f2.loc["Accepted >24h / Unanswered", "retention_90d_pct"])
    delta_pp = float(f2.loc["Accepted <24h", "retention_delta_pp"])
    assert fast_ret > slow_ret
    assert delta_pp == pytest.approx(fast_ret - slow_ret, abs=0.02)
    assert delta_pp > 15.0

    # 2. Controlled micro fixture checking <24h vs >24h vs outside-90d vs right-censored exclusion
    users = pd.DataFrame(
        {
            "id": [1, 2, 3, 4, 5, 99],
            "display_name": ["u1", "u2", "u3", "u4", "u5", "helper"],
            "reputation": [10, 10, 10, 10, 10, 1000],
            "creation_date": pd.to_datetime(["2023-01-01"] * 6),
            "location": ["Remote"] * 6,
            "up_votes": [0] * 6,
            "down_votes": [0] * 6,
            "views": [1] * 6,
        }
    )
    # Max question timestamp = 2024-06-01 -> 90d maturity cutoff = 2024-03-03
    questions = pd.DataFrame(
        {
            "id": [1, 2, 3, 4, 5, 6, 7],
            "title": ["q"] * 7,
            "body": ["b"] * 7,
            "accepted_answer_id": pd.Series([101, 102, 103, pd.NA, pd.NA, pd.NA, pd.NA], dtype="Int64"),
            "answer_count": [1, 1, 1, 0, 0, 0, 0],
            "comment_count": [0] * 7,
            "creation_date": pd.to_datetime(
                [
                    "2024-01-01 00:00:00",  # u1 first question (Accepted <24h, answers at +10d -> retained)
                    "2024-01-05 00:00:00",  # u2 first question (Accepted <24h, asks q6 at +40d -> retained)
                    "2024-01-10 00:00:00",  # u3 first question (Accepted >24h, asks q7 at +120d -> NOT retained in 90d!)
                    "2024-01-15 00:00:00",  # u4 first question (Unanswered -> NOT retained)
                    "2024-05-15 00:00:00",  # u5 recent (<90d before max ts -> immature cohort, excluded)
                    "2024-02-14 00:00:00",  # u2 repeat question (+40d)
                    "2024-06-01 00:00:00",  # u3 repeat question (+143d, outside 90d, also sets max_ts)
                ]
            ),
            "last_activity_date": pd.to_datetime(["2024-06-01"] * 7),
            "owner_user_id": [1, 2, 3, 4, 5, 2, 3],
            "score": [1] * 7,
            "tags": ["python|sql"] * 7,
            "view_count": [50] * 7,
        }
    )
    answers = pd.DataFrame(
        {
            "id": [101, 102, 103, 104],
            "body": ["a"] * 4,
            "creation_date": pd.to_datetime(
                [
                    "2024-01-01 04:00:00",  # u1 accepted +4h (<24h)
                    "2024-01-05 12:00:00",  # u2 accepted +12h (<24h)
                    "2024-01-12 00:00:00",  # u3 accepted +48h (>24h)
                    "2024-01-11 00:00:00",  # u1 answers u3 within u1's +10d window -> u1 retained!
                ]
            ),
            "last_activity_date": pd.to_datetime(["2024-01-12"] * 4),
            "owner_user_id": [99, 99, 99, 1],
            "parent_id": [1, 2, 3, 3],
            "score": [5, 5, 5, 2],
        }
    )

    wh = StackOverflowWarehouse()
    try:
        wh.load_dataframes(users, questions, answers)
        f2 = wh.get_onboarding_funnel_2way().set_index("onboarding_outcome_2way")
        assert int(f2.loc["Accepted <24h", "cohort_users"]) == 2
        assert float(f2.loc["Accepted <24h", "retention_90d_pct"]) == pytest.approx(100.0, abs=1e-6)
        assert int(f2.loc["Accepted >24h / Unanswered", "cohort_users"]) == 2
        assert float(f2.loc["Accepted >24h / Unanswered", "retention_90d_pct"]) == pytest.approx(0.0, abs=1e-6)
        assert float(f2.loc["Accepted <24h", "retention_delta_pp"]) == pytest.approx(100.0, abs=1e-6)
    finally:
        wh.close()


def test_csv_ingest_fallback(tmp_path) -> None:
    """Verify `load_or_generate` ingests CSVs from `data/raw/` when present."""
    tables, mode_sim = load_or_generate(raw_dir=tmp_path, seed=42)
    assert mode_sim == "deterministic_simulation"
    assert len(tables["posts_questions"]) == TARGET_QUESTIONS

    tables["users"].head(5).to_csv(tmp_path / "users.csv", index=False)
    tables["posts_questions"].head(10).to_csv(tmp_path / "posts_questions.csv", index=False)
    tables["posts_answers"].head(15).to_csv(tmp_path / "posts_answers.csv", index=False)

    loaded, mode_csv = load_or_generate(raw_dir=tmp_path, seed=42)
    assert mode_csv == "csv_ingest"
    assert len(loaded["posts_questions"]) == 10
    assert len(loaded["posts_answers"]) == 15
