# Looker Studio Dashboard Build Specification

**Warehouse:** `so_warehouse` (Google BigQuery) / Local CSV Exports (`data/export/*.csv`)  
**Audience:** Developer Relations (DevRel), Community Operations, & Platform Growth Leads

---

## 1. Data Source Connections & Grain Safety Rules

Connect Looker Studio directly to the BigQuery `so_warehouse` views (or upload the CSV exports from `data/export/` for offline prototyping):

| Looker Studio Data Source Name | Backing Table / View | Grain | Critical Aggregation Rule |
| --- | --- | --- | --- |
| **SO_Fact_Questions** | `so_warehouse.fact_questions` | 1 row per `question_id` | Safe for `COUNT(question_id)`, global `answer_rate`, and monthly volume. |
| **SO_Bridge_Question_Tags** | `so_warehouse.bridge_question_tags` | 1 row per `(question_id, tag)` | **NEVER** `COUNT(question_id)` without `DISTINCT`! Use `SUM(tag_weight)` for additive share or `COUNT_DISTINCT(question_id)` for reach. |
| **SO_Tag_SLA_Metrics** | `so_warehouse.v_tag_sla_metrics` | 1 row per `tag` | Pre-aggregated `P50` & `P90` SLA via `PERCENTILE_CONT`; set field aggregation to `None` / `MAX` when plotting 1 row per tag. |
| **SO_Onboarding_Funnel** | `so_warehouse.fact_contributor_onboarding` | 1 row per `user_id` (first question) | Always apply report-level filter `is_mature_90d_cohort = TRUE` to prevent right-censored retention bias. |

---

## 2. Calculated Fields (Looker Studio Formula Syntax)

Create these calculated fields inside the **SO_Bridge_Question_Tags** and **SO_Onboarding_Funnel** data sources:

1. **Conserved Question Volume** (on `SO_Bridge_Question_Tags`):
   ```sql
   SUM(tag_weight)
   ```
2. **Distinct Question Reach** (on `SO_Bridge_Question_Tags`):
   ```sql
   COUNT_DISTINCT(question_id)
   ```
3. **Bridge Inflation Guardrail %** (audit KPI):
   ```sql
   (COUNT(question_id) - SUM(tag_weight)) / SUM(tag_weight)
   ```
4. **90-Day Repeat Contributor Retention Rate** (on `SO_Onboarding_Funnel`):
   ```sql
   SUM(CASE WHEN retained_90d THEN 1 ELSE 0 END) / COUNT(user_id)
   ```
5. **Accepted <24h SLA Attainment %** (on `SO_Fact_Questions`):
   ```sql
   SUM(CASE WHEN accepted_within_24h THEN 1 ELSE 0 END) / COUNT(question_id)
   ```

---

## 3. Page-by-Page Dashboard Layout

### Page 1: Ecosystem Executive Pulse & Bridge Conservation Audit
- **Top Scorecard Row (5 cards, bound to `SO_Fact_Questions`):**
  1. Total Distinct Questions (`COUNT(question_id)`)
  2. Answer Rate %
  3. Accepted Answer `<24h` Rate %
  4. Global Median Minutes to First Answer
  5. Conserved Bridge Total (`SUM(tag_weight)` from `SO_Bridge_Question_Tags` — must match Scorecard #1 to `0.00%` error)
- **Primary Visuals:**
  - *Time Series Combo Chart:* `question_month` on X-axis, `Distinct Questions` (bars) + `Accepted <24h Rate %` (line).
  - *Data Table (Audit Widget):* Bound to `v_bridge_conservation_audit` displaying `fact_question_rows`, `bridge_raw_rows`, `naive_join_inflation_pct`, and `conserved_weight_inflation_pct`.

### Page 2: Tech Tag Response SLA & Bottleneck Matrix
- **Controls:** Date range control (`question_date`), Tag multi-select filter (`tag`), Minimum Questions slider parameter.
- **Primary Visuals:**
  - *Horizontal Grouped Bar / Bullet Chart (bound to `SO_Tag_SLA_Metrics`):* Dimension = `tag`, Metrics = `median_first_answer_mins` (P50) and `p90_first_answer_mins` (P90), sorted by `distinct_questions DESC`.
  - *Scatter Quadrant:* X = `fractional_question_share` (`SUM(tag_weight)`), Y = `median_first_answer_mins`, Bubble Size = `p90_first_answer_mins`, Color = `accepted_24h_rate_pct`. Highlights high-volume, high-SLA bottleneck tags (e.g., `pytorch`, `llm`, `kubernetes`, `rust`).

### Page 3: Developer Onboarding Funnel & 90-Day Retention Cohorts
- **Mandatory Filter:** `is_mature_90d_cohort = TRUE`
- **Primary Visuals:**
  - *2-Bar Funnel Comparison:* Dimension = `onboarding_outcome_2way` (`Accepted <24h` vs `Accepted >24h / Unanswered`), Metric = `90-Day Repeat Contributor Retention Rate`.
  - *4-Stage Stacked Bar Chart:* Dimension = `onboarding_outcome_4way`, Breakdown = `repeat_question_90d_pct` vs `repeat_answer_90d_pct`.
  - *Cohort Heatmap / Pivot Table:* Rows = `cohort_month`, Columns = `onboarding_outcome_2way`, Values = `90-Day Retention Rate %`.
