-- =============================================================================
-- Stack Overflow Developer Ecosystem & Contributor Retention Warehouse
-- Target Engine: Google BigQuery Standard SQL (bigquery-public-data.stackoverflow)
-- Dataset: so_warehouse
-- =============================================================================
-- Architecture Highlights:
--   1. fact_questions (question_id grain): partitioned by DATE(creation_date),
--      clustered by (primary_tag, is_answered). Captures first-answer SLA via
--      FIRST_VALUE() window function and accepted-answer <24h flags.
--   2. bridge_question_tags (question_id x tag grain): exploded via
--      UNNEST(SPLIT(tags, '|')) WITH OFFSET. Computes fractional tag_weight =
--      1.0 / COUNT(*) OVER (PARTITION BY question_id) so SUM(tag_weight) across
--      all bridge rows exactly equals COUNT(*) of tagged questions (0% inflation).
--   3. v_bridge_conservation_audit: proves zero post-count inflation vs naive join.
--   4. v_tag_sla_metrics: computes P50 & P90 minutes-to-first-answer per tech tag
--      using BigQuery PERCENTILE_CONT(...) OVER (PARTITION BY tag) windows.
--   5. fact_contributor_onboarding & v_onboarding_funnel_retention: evaluates
--      First Question -> Accepted Answer <24h vs >24h/Unanswered -> 90-Day
--      Repeat Contributor Retention (mature cohorts only to prevent right-censoring).
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS `so_warehouse`;

-- -----------------------------------------------------------------------------
-- 1. Core Question Fact Table (Question-Level Grain, First Answer via FIRST_VALUE)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE `so_warehouse.fact_questions`
PARTITION BY question_date
CLUSTER BY primary_tag, is_answered
AS
WITH first_answers AS (
  SELECT DISTINCT
    a.parent_id AS question_id,
    FIRST_VALUE(a.id) OVER (
      PARTITION BY a.parent_id
      ORDER BY a.creation_date ASC, a.id ASC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS first_answer_id,
    FIRST_VALUE(a.creation_date) OVER (
      PARTITION BY a.parent_id
      ORDER BY a.creation_date ASC, a.id ASC
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS first_answer_at,
    COUNT(*) OVER (PARTITION BY a.parent_id) AS observed_answer_count
  FROM `bigquery-public-data.stackoverflow.posts_answers` AS a
  WHERE a.parent_id IS NOT NULL
),
accepted_answers AS (
  SELECT
    id AS answer_id,
    creation_date AS accepted_answer_at
  FROM `bigquery-public-data.stackoverflow.posts_answers`
)
SELECT
  q.id AS question_id,
  DATE(q.creation_date) AS question_date,
  q.creation_date,
  q.owner_user_id,
  u.reputation AS asker_reputation,
  u.creation_date AS user_signup_at,
  q.tags,
  SPLIT(NULLIF(TRIM(q.tags), ''), '|')[SAFE_OFFSET(0)] AS primary_tag,
  ARRAY_LENGTH(SPLIT(NULLIF(TRIM(q.tags), ''), '|')) AS tag_count,
  COALESCE(fa.observed_answer_count, q.answer_count, 0) AS answer_count,
  (fa.first_answer_id IS NOT NULL) AS is_answered,
  (q.accepted_answer_id IS NOT NULL) AS is_accepted,
  fa.first_answer_id,
  fa.first_answer_at,
  q.accepted_answer_id,
  aa.accepted_answer_at,
  CASE
    WHEN fa.first_answer_at IS NOT NULL AND fa.first_answer_at >= q.creation_date
      THEN TIMESTAMP_DIFF(fa.first_answer_at, q.creation_date, SECOND) / 60.0
    ELSE NULL
  END AS minutes_to_first_answer,
  CASE
    WHEN aa.accepted_answer_at IS NOT NULL AND aa.accepted_answer_at >= q.creation_date
      THEN TIMESTAMP_DIFF(aa.accepted_answer_at, q.creation_date, SECOND) / 60.0
    ELSE NULL
  END AS minutes_to_accepted_answer,
  CASE
    WHEN aa.accepted_answer_at IS NOT NULL
      AND TIMESTAMP_DIFF(aa.accepted_answer_at, q.creation_date, SECOND) <= 86400
      THEN TRUE
    ELSE FALSE
  END AS accepted_within_24h,
  q.score,
  q.view_count,
  1 AS question_count
FROM `bigquery-public-data.stackoverflow.posts_questions` AS q
LEFT JOIN `bigquery-public-data.stackoverflow.users` AS u
  ON q.owner_user_id = u.id
LEFT JOIN first_answers AS fa
  ON q.id = fa.question_id
LEFT JOIN accepted_answers AS aa
  ON q.accepted_answer_id = aa.answer_id
WHERE q.tags IS NOT NULL
  AND TRIM(q.tags) != '';


-- -----------------------------------------------------------------------------
-- 2. Exploded Tag Bridge Table (Zero-Inflation Fractional Tag Weight)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE `so_warehouse.bridge_question_tags`
CLUSTER BY tag, question_id
AS
WITH exploded AS (
  SELECT
    q.question_id,
    q.question_date,
    LOWER(TRIM(raw_tag)) AS tag,
    tag_position + 1 AS tag_position
  FROM `so_warehouse.fact_questions` AS q
  CROSS JOIN UNNEST(SPLIT(q.tags, '|')) AS raw_tag WITH OFFSET AS tag_position
  WHERE TRIM(raw_tag) != ''
)
SELECT
  question_id,
  question_date,
  tag,
  tag_position,
  COUNT(*) OVER (PARTITION BY question_id) AS tags_per_question,
  1.0 / COUNT(*) OVER (PARTITION BY question_id) AS tag_weight
FROM exploded;


-- -----------------------------------------------------------------------------
-- 3. Bridge Conservation Audit View (Proves 0.00% Post-Count Inflation)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW `so_warehouse.v_bridge_conservation_audit` AS
WITH fact_totals AS (
  SELECT
    COUNT(*) AS fact_question_rows,
    COUNT(DISTINCT question_id) AS fact_distinct_questions,
    SUM(question_count) AS fact_sum_question_count
  FROM `so_warehouse.fact_questions`
),
bridge_totals AS (
  SELECT
    COUNT(*) AS bridge_raw_rows,
    COUNT(DISTINCT question_id) AS bridge_distinct_questions,
    SUM(tag_weight) AS bridge_conserved_sum,
    AVG(tags_per_question) AS avg_tags_per_question
  FROM `so_warehouse.bridge_question_tags`
)
SELECT
  f.fact_question_rows,
  f.fact_distinct_questions,
  f.fact_sum_question_count,
  b.bridge_raw_rows,
  b.bridge_distinct_questions,
  ROUND(b.bridge_conserved_sum, 6) AS bridge_conserved_sum,
  ROUND(b.avg_tags_per_question, 4) AS avg_tags_per_question,
  ROUND((b.bridge_raw_rows - f.fact_question_rows) * 100.0 / f.fact_question_rows, 2) AS naive_join_inflation_pct,
  ROUND((b.bridge_conserved_sum - f.fact_question_rows) * 100.0 / f.fact_question_rows, 6) AS conserved_weight_inflation_pct,
  ROUND((b.bridge_distinct_questions - f.fact_distinct_questions) * 100.0 / f.fact_distinct_questions, 6) AS distinct_count_inflation_pct
FROM fact_totals AS f
CROSS JOIN bridge_totals AS b;


-- -----------------------------------------------------------------------------
-- 4. Tag-Level SLA Metrics (P50 & P90 Minutes to First Answer via PERCENTILE_CONT)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW `so_warehouse.v_tag_sla_metrics` AS
WITH tag_percentiles AS (
  SELECT
    b.tag,
    PERCENTILE_CONT(q.minutes_to_first_answer, 0.5) OVER (PARTITION BY b.tag) AS median_first_answer_mins,
    PERCENTILE_CONT(q.minutes_to_first_answer, 0.9) OVER (PARTITION BY b.tag) AS p90_first_answer_mins
  FROM `so_warehouse.bridge_question_tags` AS b
  INNER JOIN `so_warehouse.fact_questions` AS q
    ON b.question_id = q.question_id
  WHERE q.minutes_to_first_answer IS NOT NULL
  QUALIFY ROW_NUMBER() OVER (PARTITION BY b.tag ORDER BY b.question_id) = 1
),
tag_agg AS (
  SELECT
    b.tag,
    COUNT(DISTINCT b.question_id) AS distinct_questions,
    ROUND(SUM(b.tag_weight), 2) AS fractional_question_share,
    COUNT(DISTINCT CASE WHEN q.is_answered THEN b.question_id END) AS answered_questions,
    COUNT(DISTINCT CASE WHEN q.is_accepted THEN b.question_id END) AS accepted_questions,
    COUNT(DISTINCT CASE WHEN q.accepted_within_24h THEN b.question_id END) AS accepted_24h_questions,
    ROUND(AVG(q.minutes_to_first_answer), 2) AS avg_first_answer_mins,
    ROUND(AVG(q.score), 2) AS avg_score,
    ROUND(AVG(q.view_count), 1) AS avg_views
  FROM `so_warehouse.bridge_question_tags` AS b
  INNER JOIN `so_warehouse.fact_questions` AS q
    ON b.question_id = q.question_id
  GROUP BY b.tag
)
SELECT
  a.tag,
  a.distinct_questions,
  a.fractional_question_share,
  a.answered_questions,
  ROUND(a.answered_questions * 100.0 / NULLIF(a.distinct_questions, 0), 2) AS answer_rate_pct,
  a.accepted_questions,
  ROUND(a.accepted_questions * 100.0 / NULLIF(a.distinct_questions, 0), 2) AS accepted_rate_pct,
  a.accepted_24h_questions,
  ROUND(a.accepted_24h_questions * 100.0 / NULLIF(a.distinct_questions, 0), 2) AS accepted_24h_rate_pct,
  ROUND(p.median_first_answer_mins, 2) AS median_first_answer_mins,
  ROUND(p.p90_first_answer_mins, 2) AS p90_first_answer_mins,
  a.avg_first_answer_mins,
  a.avg_score,
  a.avg_views
FROM tag_agg AS a
LEFT JOIN tag_percentiles AS p
  ON a.tag = p.tag;


-- -----------------------------------------------------------------------------
-- 5. Developer Onboarding & 90-Day Contributor Retention Funnel
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE `so_warehouse.fact_contributor_onboarding`
CLUSTER BY onboarding_outcome_2way, primary_tag
AS
WITH dataset_bounds AS (
  SELECT MAX(creation_date) AS max_question_ts
  FROM `so_warehouse.fact_questions`
),
first_questions AS (
  SELECT
    q.owner_user_id AS user_id,
    q.question_id AS first_question_id,
    q.creation_date AS first_question_at,
    DATE_TRUNC(DATE(q.creation_date), MONTH) AS cohort_month,
    q.primary_tag,
    q.tags,
    q.is_answered,
    q.is_accepted,
    q.accepted_within_24h,
    q.minutes_to_first_answer,
    q.minutes_to_accepted_answer,
    CASE
      WHEN q.accepted_within_24h THEN 'Accepted <24h'
      ELSE 'Accepted >24h / Unanswered'
    END AS onboarding_outcome_2way,
    CASE
      WHEN q.accepted_within_24h THEN 'Accepted <24h'
      WHEN q.is_accepted THEN 'Accepted >24h'
      WHEN q.is_answered THEN 'Answered (No Accept)'
      ELSE 'Unanswered'
    END AS onboarding_outcome_4way,
    (q.creation_date <= TIMESTAMP_SUB(db.max_question_ts, INTERVAL 90 DAY)) AS is_mature_90d_cohort
  FROM `so_warehouse.fact_questions` AS q
  CROSS JOIN dataset_bounds AS db
  WHERE q.owner_user_id IS NOT NULL
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY q.owner_user_id
    ORDER BY q.creation_date ASC, q.question_id ASC
  ) = 1
),
repeat_activity_90d AS (
  SELECT
    fq.user_id,
    COUNT(DISTINCT CASE
      WHEN q2.id != fq.first_question_id
       AND q2.creation_date > fq.first_question_at
       AND q2.creation_date <= TIMESTAMP_ADD(fq.first_question_at, INTERVAL 90 DAY)
      THEN q2.id
    END) AS repeat_questions_90d,
    COUNT(DISTINCT CASE
      WHEN a2.creation_date > fq.first_question_at
       AND a2.creation_date <= TIMESTAMP_ADD(fq.first_question_at, INTERVAL 90 DAY)
      THEN a2.id
    END) AS repeat_answers_90d
  FROM first_questions AS fq
  LEFT JOIN `bigquery-public-data.stackoverflow.posts_questions` AS q2
    ON fq.user_id = q2.owner_user_id
  LEFT JOIN `bigquery-public-data.stackoverflow.posts_answers` AS a2
    ON fq.user_id = a2.owner_user_id
  GROUP BY fq.user_id
)
SELECT
  fq.*,
  COALESCE(ra.repeat_questions_90d, 0) AS repeat_questions_90d,
  COALESCE(ra.repeat_answers_90d, 0) AS repeat_answers_90d,
  (COALESCE(ra.repeat_questions_90d, 0) + COALESCE(ra.repeat_answers_90d, 0) > 0) AS retained_90d,
  (COALESCE(ra.repeat_questions_90d, 0) > 0) AS retained_question_90d,
  (COALESCE(ra.repeat_answers_90d, 0) > 0) AS retained_answer_90d
FROM first_questions AS fq
LEFT JOIN repeat_activity_90d AS ra
  ON fq.user_id = ra.user_id;


CREATE OR REPLACE VIEW `so_warehouse.v_onboarding_funnel_retention` AS
WITH mature AS (
  SELECT *
  FROM `so_warehouse.fact_contributor_onboarding`
  WHERE is_mature_90d_cohort = TRUE
),
summary AS (
  SELECT
    onboarding_outcome_2way,
    COUNT(*) AS cohort_users,
    COUNTIF(retained_90d) AS retained_90d_users,
    COUNTIF(retained_question_90d) AS repeat_question_users,
    COUNTIF(retained_answer_90d) AS repeat_answer_users,
    ROUND(COUNTIF(retained_90d) * 100.0 / COUNT(*), 2) AS retention_90d_pct,
    ROUND(COUNTIF(retained_question_90d) * 100.0 / COUNT(*), 2) AS repeat_question_90d_pct,
    ROUND(COUNTIF(retained_answer_90d) * 100.0 / COUNT(*), 2) AS repeat_answer_90d_pct
  FROM mature
  GROUP BY onboarding_outcome_2way
)
SELECT
  s.*,
  ROUND(
    s.retention_90d_pct - MAX(CASE WHEN s.onboarding_outcome_2way = 'Accepted >24h / Unanswered' THEN s.retention_90d_pct END) OVER (),
    2
  ) AS retention_delta_pp
FROM summary AS s;


-- -----------------------------------------------------------------------------
-- 6. Monthly Developer Ecosystem Trends (Zero Bridge Double-Counting)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW `so_warehouse.v_monthly_ecosystem_trends` AS
SELECT
  DATE_TRUNC(q.question_date, MONTH) AS question_month,
  COUNT(DISTINCT q.question_id) AS distinct_questions,
  COUNTIF(q.is_answered) AS answered_questions,
  COUNTIF(q.accepted_within_24h) AS accepted_24h_questions,
  ROUND(COUNTIF(q.is_answered) * 100.0 / COUNT(*), 2) AS answer_rate_pct,
  ROUND(COUNTIF(q.accepted_within_24h) * 100.0 / COUNT(*), 2) AS accepted_24h_rate_pct,
  ROUND(AVG(q.minutes_to_first_answer), 2) AS avg_first_answer_mins
FROM `so_warehouse.fact_questions` AS q
GROUP BY question_month
ORDER BY question_month;
