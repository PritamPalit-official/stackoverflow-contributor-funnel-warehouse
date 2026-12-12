"""Interactive Streamlit Explorer for the Stack Overflow Contributor Funnel Warehouse."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from sokit.warehouse import PROJECT_ROOT, StackOverflowWarehouse


st.set_page_config(
    page_title="Stack Overflow Contributor Funnel Warehouse",
    page_icon="📊",
    layout="wide",
)


@st.cache_resource
def get_warehouse() -> StackOverflowWarehouse:
    wh = StackOverflowWarehouse()
    wh.build_from_source(raw_dir=PROJECT_ROOT / "data" / "raw", seed=42)
    return wh


def main() -> None:
    wh = get_warehouse()
    snapshot = wh.build_snapshot()
    overall = snapshot["overall_metrics"]
    audit = snapshot["bridge_conservation_audit"]
    cohorts = snapshot["onboarding_cohort_counts"]

    st.title("Developer Ecosystem & Contributor Retention Warehouse")
    st.caption(
        "Dual-Engine BigQuery + DuckDB Analytics Warehouse (`stackoverflow-contributor-funnel-warehouse`) "
        f"| Source Mode: `{snapshot['data_source_mode']}`"
    )

    # Top KPI Strip
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Distinct Questions", f"{overall['total_questions']:,}", f"{snapshot['raw_table_counts']['posts_answers']:,} answers")
    k2.metric("Global Median First Answer", f"{overall['global_median_first_answer_mins']:.1f} min", f"P90: {overall['global_p90_first_answer_mins']:.0f} min")
    k3.metric("Accepted <24h Rate", f"{overall['overall_accepted_24h_pct']:.2f}%", f"{overall['overall_answer_rate_pct']:.1f}% answered")
    k4.metric("Bridge Conservation", f"{audit['conserved_weight_inflation_pct']:.2f}% inflation", f"vs +{audit['naive_join_inflation_pct']:.1f}% naive join")
    k5.metric("Mature Onboarding Users", f"{cohorts['mature_90d_users']:,}", f"of {cohorts['total_onboarded_users']:,} total askers")

    tab1, tab2, tab3, tab4 = st.tabs(
        [
            "Bridge Audit & Ecosystem",
            "Tech Tag SLA Explorer",
            "Onboarding & 90-Day Funnel",
            "SQL & Looker Studio Spec",
        ]
    )

    with tab1:
        st.subheader("Bridge-Table Conservation Audit (`UNNEST` Double-Counting Proof)")
        st.markdown(
            "Exploding pipe-delimited `tags` (`python|pandas|sql`) creates a many-to-one bridge table. "
            "Without fractional weighting (`tag_weight = 1.0 / tags_per_question`) or strict `COUNT(DISTINCT question_id)`, "
            "BI joins inflate post counts by over 100%."
        )
        audit_df = wh.get_bridge_conservation_audit()
        st.dataframe(audit_df, use_container_width=True, hide_index=True)

        col_a, col_b = st.columns([1.2, 1.0])
        with col_a:
            st.markdown("#### Monthly Question Throughput & `<24h` Accepted Rate")
            monthly_df = wh.get_monthly_trends()
            monthly_df["question_month"] = pd.to_datetime(monthly_df["question_month"])
            st.line_chart(monthly_df.set_index("question_month")[["distinct_questions"]], height=260)
        with col_b:
            st.markdown("#### Sample Exploded Bridge Rows (`tag_weight` = 1 / N)")
            sample_bridge = wh.query(
                """
                SELECT
                  b.question_id,
                  q.tags,
                  b.tag,
                  b.tag_position,
                  b.tags_per_question,
                  ROUND(b.tag_weight, 4) AS tag_weight
                FROM bridge_question_tags AS b
                INNER JOIN fact_questions AS q ON b.question_id = q.question_id
                WHERE b.tags_per_question >= 3
                ORDER BY b.question_id, b.tag_position
                LIMIT 12;
                """
            )
            st.dataframe(sample_bridge, use_container_width=True, hide_index=True)

    with tab2:
        st.subheader("Per-Tag Response SLA (`FIRST_VALUE` + `PERCENTILE_CONT`)")
        tag_df = wh.get_tag_sla_metrics()
        all_tags = tag_df["tag"].tolist()
        selected_tags = st.multiselect(
            "Filter Tech Tags (leave empty to show all)",
            options=all_tags,
            default=all_tags[:12],
        )
        min_q = st.slider("Minimum Distinct Questions per Tag", min_value=100, max_value=5000, value=500, step=100)

        filtered_tags = tag_df[tag_df["distinct_questions"] >= min_q]
        if selected_tags:
            filtered_tags = filtered_tags[filtered_tags["tag"].isin(selected_tags)]

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("##### Median (P50) Minutes to First Answer")
            st.bar_chart(
                filtered_tags.sort_values("median_first_answer_mins").set_index("tag")[["median_first_answer_mins"]],
                height=340,
            )
        with c2:
            st.markdown("##### P90 Tail Minutes to First Answer")
            st.bar_chart(
                filtered_tags.sort_values("p90_first_answer_mins").set_index("tag")[["p90_first_answer_mins"]],
                height=340,
            )

        st.dataframe(filtered_tags, use_container_width=True, hide_index=True)

    with tab3:
        st.subheader("Developer Onboarding Funnel: First Question → 90-Day Repeat Contributor Retention")
        funnel_2way = wh.get_onboarding_funnel_2way()
        funnel_4way = wh.get_onboarding_funnel_4way()

        if len(funnel_2way) == 2:
            fast_row = funnel_2way[funnel_2way["onboarding_outcome_2way"] == "Accepted <24h"].iloc[0]
            slow_row = funnel_2way[funnel_2way["onboarding_outcome_2way"] != "Accepted <24h"].iloc[0]
            st.success(
                f"Developers receiving an **Accepted Answer <24h** on their first question retain at "
                f"**{fast_row['retention_90d_pct']:.2f}%** (n={int(fast_row['cohort_users']):,}) vs "
                f"**{slow_row['retention_90d_pct']:.2f}%** (n={int(slow_row['cohort_users']):,}) for `>24h / Unanswered` — "
                f"a **+{fast_row['retention_delta_pp']:.2f} pp** retention lift."
            )

        c1, c2 = st.columns(2)
        with c1:
            st.markdown("##### 2-Way Onboarding Outcome Comparison")
            st.dataframe(funnel_2way, use_container_width=True, hide_index=True)
        with c2:
            st.markdown("##### 4-Way Granular Funnel Decomposition")
            st.dataframe(funnel_4way, use_container_width=True, hide_index=True)

        st.markdown("##### Tag-Filtered Onboarding Retention Drilldown (Mature 90-Day Cohorts)")
        tag_choice = st.selectbox("Inspect Onboarding Cohort by Primary Tag", options=["All Tags"] + all_tags)
        where_clause = "WHERE is_mature_90d_cohort = TRUE"
        if tag_choice != "All Tags":
            safe_tag = tag_choice.replace("'", "''")
            where_clause += f" AND primary_tag = '{safe_tag}'"
        drill = wh.query(
            f"""
            SELECT
              onboarding_outcome_4way,
              COUNT(*) AS cohort_users,
              SUM(CASE WHEN retained_90d THEN 1 ELSE 0 END) AS retained_90d_users,
              ROUND(SUM(CASE WHEN retained_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS retention_90d_pct,
              ROUND(SUM(CASE WHEN retained_question_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS repeat_question_90d_pct,
              ROUND(SUM(CASE WHEN retained_answer_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS repeat_answer_90d_pct
            FROM fact_contributor_onboarding
            {where_clause}
            GROUP BY onboarding_outcome_4way
            ORDER BY retention_90d_pct DESC;
            """
        )
        st.dataframe(drill, use_container_width=True, hide_index=True)

    with tab4:
        st.subheader("Production BigQuery & DuckDB SQL + Looker Studio Build Spec")
        spec_path = PROJECT_ROOT / "docs" / "looker_studio_spec.md"
        bq_path = PROJECT_ROOT / "sql" / "bigquery_stackoverflow.sql"
        duck_path = PROJECT_ROOT / "sql" / "duckdb_stackoverflow.sql"

        sub_tab1, sub_tab2, sub_tab3 = st.tabs(["Looker Studio Spec", "BigQuery SQL", "DuckDB SQL"])
        with sub_tab1:
            st.markdown(spec_path.read_text(encoding="utf-8"))
        with sub_tab2:
            st.code(bq_path.read_text(encoding="utf-8"), language="sql")
        with sub_tab3:
            st.code(duck_path.read_text(encoding="utf-8"), language="sql")


if __name__ == "__main__":
    main()
