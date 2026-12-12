-- =============================================================================
-- Stack Overflow Developer Ecosystem & Contributor Retention Warehouse
-- Target Engine: DuckDB (Local Offline Mirror)
-- Source Tables: posts_questions, posts_answers, users
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Core Question Fact Table (Question-Level Grain, First Answer via FIRST_VALUE)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE fact_questions AS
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
  FROM posts_answers AS a
  WHERE a.parent_id IS NOT NULL
),
accepted_answers AS (
  SELECT
    id AS answer_id,
    creation_date AS accepted_answer_at
  FROM posts_answers
)
SELECT
  q.id AS question_id,
  CAST(q.creation_date AS DATE) AS question_date,
  CAST(q.creation_date AS TIMESTAMP) AS creation_date,
  q.owner_user_id,
  u.reputation AS asker_reputation,
  CAST(u.creation_date AS TIMESTAMP) AS user_signup_at,
  q.tags,
  NULLIF(TRIM(STRING_SPLIT(TRIM(q.tags, '|'), '|')[1]), '') AS primary_tag,
  LEN(STRING_SPLIT(TRIM(q.tags, '|'), '|')) AS tag_count,
  COALESCE(fa.observed_answer_count, q.answer_count, 0) AS answer_count,
  (fa.first_answer_id IS NOT NULL) AS is_answered,
  (q.accepted_answer_id IS NOT NULL) AS is_accepted,
  fa.first_answer_id,
  CAST(fa.first_answer_at AS TIMESTAMP) AS first_answer_at,
  q.accepted_answer_id,
  CAST(aa.accepted_answer_at AS TIMESTAMP) AS accepted_answer_at,
  CASE
    WHEN fa.first_answer_at IS NOT NULL AND fa.first_answer_at >= q.creation_date
      THEN (EPOCH(CAST(fa.first_answer_at AS TIMESTAMP)) - EPOCH(CAST(q.creation_date AS TIMESTAMP))) / 60.0
    ELSE NULL
  END AS minutes_to_first_answer,
  CASE
    WHEN aa.accepted_answer_at IS NOT NULL AND aa.accepted_answer_at >= q.creation_date
      THEN (EPOCH(CAST(aa.accepted_answer_at AS TIMESTAMP)) - EPOCH(CAST(q.creation_date AS TIMESTAMP))) / 60.0
    ELSE NULL
  END AS minutes_to_accepted_answer,
  CASE
    WHEN aa.accepted_answer_at IS NOT NULL
      AND (EPOCH(CAST(aa.accepted_answer_at AS TIMESTAMP)) - EPOCH(CAST(q.creation_date AS TIMESTAMP))) <= 86400.0
      THEN TRUE
    ELSE FALSE
  END AS accepted_within_24h,
  q.score,
  q.view_count,
  1 AS question_count
FROM posts_questions AS q
LEFT JOIN users AS u
  ON q.owner_user_id = u.id
LEFT JOIN first_answers AS fa
  ON q.id = fa.question_id
LEFT JOIN accepted_answers AS aa
  ON q.accepted_answer_id = aa.answer_id
WHERE q.tags IS NOT NULL
  AND TRIM(q.tags) != '';


-- -----------------------------------------------------------------------------
-- 2. Exploded Tag Bridge Table via UNNEST(STRING_SPLIT(tags, '|'))
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE bridge_question_tags AS
WITH split_tags AS (
  SELECT
    q.question_id,
    q.question_date,
    LOWER(TRIM(UNNEST(STRING_SPLIT(q.tags, '|')))) AS tag
  FROM fact_questions AS q
),
filtered AS (
  SELECT
    question_id,
    question_date,
    tag,
    ROW_NUMBER() OVER (PARTITION BY question_id) AS tag_position
  FROM split_tags
  WHERE tag != ''
)
SELECT
  question_id,
  question_date,
  tag,
  tag_position,
  COUNT(*) OVER (PARTITION BY question_id) AS tags_per_question,
  1.0 / COUNT(*) OVER (PARTITION BY question_id) AS tag_weight
FROM filtered;


-- -----------------------------------------------------------------------------
-- 3. Bridge Conservation Audit View (Proves 0.00% Post-Count Inflation)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_bridge_conservation_audit AS
WITH fact_totals AS (
  SELECT
    COUNT(*) AS fact_question_rows,
    COUNT(DISTINCT question_id) AS fact_distinct_questions,
    SUM(question_count) AS fact_sum_question_count
  FROM fact_questions
),
bridge_totals AS (
  SELECT
    COUNT(*) AS bridge_raw_rows,
    COUNT(DISTINCT question_id) AS bridge_distinct_questions,
    SUM(tag_weight) AS bridge_conserved_sum,
    AVG(tags_per_question) AS avg_tags_per_question
  FROM bridge_question_tags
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
-- 4. Tag-Level SLA Metrics (Median P50 & P90 Minutes to First Answer)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_tag_sla_metrics AS
SELECT
  b.tag,
  COUNT(DISTINCT b.question_id) AS distinct_questions,
  ROUND(SUM(b.tag_weight), 2) AS fractional_question_share,
  COUNT(DISTINCT CASE WHEN q.is_answered THEN b.question_id END) AS answered_questions,
  ROUND(COUNT(DISTINCT CASE WHEN q.is_answered THEN b.question_id END) * 100.0 / NULLIF(COUNT(DISTINCT b.question_id), 0), 2) AS answer_rate_pct,
  COUNT(DISTINCT CASE WHEN q.is_accepted THEN b.question_id END) AS accepted_questions,
  ROUND(COUNT(DISTINCT CASE WHEN q.is_accepted THEN b.question_id END) * 100.0 / NULLIF(COUNT(DISTINCT b.question_id), 0), 2) AS accepted_rate_pct,
  COUNT(DISTINCT CASE WHEN q.accepted_within_24h THEN b.question_id END) AS accepted_24h_questions,
  ROUND(COUNT(DISTINCT CASE WHEN q.accepted_within_24h THEN b.question_id END) * 100.0 / NULLIF(COUNT(DISTINCT b.question_id), 0), 2) AS accepted_24h_rate_pct,
  ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY q.minutes_to_first_answer), 2) AS median_first_answer_mins,
  ROUND(PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY q.minutes_to_first_answer), 2) AS p90_first_answer_mins,
  ROUND(AVG(q.minutes_to_first_answer), 2) AS avg_first_answer_mins,
  ROUND(AVG(q.score), 2) AS avg_score,
  ROUND(AVG(q.view_count), 1) AS avg_views
FROM bridge_question_tags AS b
INNER JOIN fact_questions AS q
  ON b.question_id = q.question_id
GROUP BY b.tag
ORDER BY distinct_questions DESC;


-- -----------------------------------------------------------------------------
-- 5. Developer Onboarding & 90-Day Contributor Retention Funnel
-- -----------------------------------------------------------------------------
CREATE OR REPLACE TABLE fact_contributor_onboarding AS
WITH dataset_bounds AS (
  SELECT MAX(creation_date) AS max_question_ts
  FROM fact_questions
),
ranked_questions AS (
  SELECT
    q.owner_user_id AS user_id,
    q.question_id AS first_question_id,
    q.creation_date AS first_question_at,
    DATE_TRUNC('month', q.question_date) AS cohort_month,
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
    (q.creation_date <= db.max_question_ts - INTERVAL '90 days') AS is_mature_90d_cohort,
    ROW_NUMBER() OVER (
      PARTITION BY q.owner_user_id
      ORDER BY q.creation_date ASC, q.question_id ASC
    ) AS q_seq
  FROM fact_questions AS q
  CROSS JOIN dataset_bounds AS db
  WHERE q.owner_user_id IS NOT NULL
),
first_questions AS (
  SELECT * EXCLUDE (q_seq)
  FROM ranked_questions
  WHERE q_seq = 1
),
repeat_questions AS (
  SELECT
    fq.user_id,
    COUNT(DISTINCT q2.id) AS repeat_questions_90d
  FROM first_questions AS fq
  INNER JOIN posts_questions AS q2
    ON fq.user_id = q2.owner_user_id
   AND q2.id != fq.first_question_id
   AND CAST(q2.creation_date AS TIMESTAMP) > fq.first_question_at
   AND CAST(q2.creation_date AS TIMESTAMP) <= fq.first_question_at + INTERVAL '90 days'
  GROUP BY fq.user_id
),
repeat_answers AS (
  SELECT
    fq.user_id,
    COUNT(DISTINCT a2.id) AS repeat_answers_90d
  FROM first_questions AS fq
  INNER JOIN posts_answers AS a2
    ON fq.user_id = a2.owner_user_id
   AND CAST(a2.creation_date AS TIMESTAMP) > fq.first_question_at
   AND CAST(a2.creation_date AS TIMESTAMP) <= fq.first_question_at + INTERVAL '90 days'
  GROUP BY fq.user_id
)
SELECT
  fq.*,
  COALESCE(rq.repeat_questions_90d, 0) AS repeat_questions_90d,
  COALESCE(ra.repeat_answers_90d, 0) AS repeat_answers_90d,
  (COALESCE(rq.repeat_questions_90d, 0) + COALESCE(ra.repeat_answers_90d, 0) > 0) AS retained_90d,
  (COALESCE(rq.repeat_questions_90d, 0) > 0) AS retained_question_90d,
  (COALESCE(ra.repeat_answers_90d, 0) > 0) AS retained_answer_90d
FROM first_questions AS fq
LEFT JOIN repeat_questions AS rq
  ON fq.user_id = rq.user_id
LEFT JOIN repeat_answers AS ra
  ON fq.user_id = ra.user_id;


CREATE OR REPLACE VIEW v_onboarding_funnel_retention AS
WITH mature AS (
  SELECT *
  FROM fact_contributor_onboarding
  WHERE is_mature_90d_cohort = TRUE
),
summary AS (
  SELECT
    onboarding_outcome_2way,
    COUNT(*) AS cohort_users,
    SUM(CASE WHEN retained_90d THEN 1 ELSE 0 END) AS retained_90d_users,
    SUM(CASE WHEN retained_question_90d THEN 1 ELSE 0 END) AS repeat_question_users,
    SUM(CASE WHEN retained_answer_90d THEN 1 ELSE 0 END) AS repeat_answer_users,
    ROUND(SUM(CASE WHEN retained_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS retention_90d_pct,
    ROUND(SUM(CASE WHEN retained_question_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS repeat_question_90d_pct,
    ROUND(SUM(CASE WHEN retained_answer_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS repeat_answer_90d_pct
  FROM mature
  GROUP BY onboarding_outcome_2way
)
SELECT
  s.*,
  ROUND(
    s.retention_90d_pct - MAX(CASE WHEN s.onboarding_outcome_2way = 'Accepted >24h / Unanswered' THEN s.retention_90d_pct END) OVER (),
    2
  ) AS retention_delta_pp
FROM summary AS s
ORDER BY retention_90d_pct DESC;


CREATE OR REPLACE VIEW v_onboarding_funnel_4way AS
WITH mature AS (
  SELECT *
  FROM fact_contributor_onboarding
  WHERE is_mature_90d_cohort = TRUE
)
SELECT
  onboarding_outcome_4way,
  COUNT(*) AS cohort_users,
  SUM(CASE WHEN retained_90d THEN 1 ELSE 0 END) AS retained_90d_users,
  ROUND(SUM(CASE WHEN retained_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS retention_90d_pct,
  ROUND(SUM(CASE WHEN retained_question_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS repeat_question_90d_pct,
  ROUND(SUM(CASE WHEN retained_answer_90d THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS repeat_answer_90d_pct
FROM mature
GROUP BY onboarding_outcome_4way
ORDER BY retention_90d_pct DESC;


-- -----------------------------------------------------------------------------
-- 6. Monthly Developer Ecosystem Trends (Zero Bridge Double-Counting)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_monthly_ecosystem_trends AS
SELECT
  CAST(DATE_TRUNC('month', q.question_date) AS DATE) AS question_month,
  COUNT(DISTINCT q.question_id) AS distinct_questions,
  SUM(CASE WHEN q.is_answered THEN 1 ELSE 0 END) AS answered_questions,
  SUM(CASE WHEN q.accepted_within_24h THEN 1 ELSE 0 END) AS accepted_24h_questions,
  ROUND(SUM(CASE WHEN q.is_answered THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS answer_rate_pct,
  ROUND(SUM(CASE WHEN q.accepted_within_24h THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS accepted_24h_rate_pct,
  ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY q.minutes_to_first_answer), 2) AS median_first_answer_mins,
  ROUND(AVG(q.minutes_to_first_answer), 2) AS avg_first_answer_mins
FROM fact_questions AS q
GROUP BY question_month
ORDER BY question_month;
