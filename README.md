<div align="center">

# Developer Ecosystem & Contributor Retention Warehouse (Stack Overflow)

[![Python CI](https://github.com/PritamPalit-official/stackoverflow-contributor-funnel-warehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/PritamPalit-official/stackoverflow-contributor-funnel-warehouse/actions/workflows/ci.yml)
![BigQuery](https://img.shields.io/badge/Google%20BigQuery-Standard%20SQL-4285F4?logo=googlecloud&logoColor=white)
![DuckDB](https://img.shields.io/badge/DuckDB-Local%20Warehouse%20Mirror-FFF000?logo=duckdb&logoColor=black)
![Streamlit](https://img.shields.io/badge/Streamlit-Interactive%20Explorer-FF4B4B?logo=streamlit&logoColor=white)

Dual-engine **BigQuery + DuckDB** product & community analytics warehouse for **`bigquery-public-data.stackoverflow`**, modeling multi-tag `UNNEST` bridge tables with **0.00% post-count inflation**, `FIRST_VALUE` + `PERCENTILE_CONT` response SLAs, and the **First Question → Accepted Answer <24h → 90-Day Repeat Contributor Retention** onboarding funnel.


**Live Streamlit App:** [https://pritampalit-official-stackoverflow-contributor-funne-app-agbkw9.streamlit.app/](https://pritampalit-official-stackoverflow-contributor-funne-app-agbkw9.streamlit.app/)
</div>

---

## 1. Warehouse Architecture (`so_warehouse`)

| Table / View | Grain & Design | Key SQL Techniques |
| --- | --- | --- |
| `fact_questions` | `question_id` PK (`PARTITION BY question_date`, `CLUSTER BY primary_tag, is_answered`) | `FIRST_VALUE()` window over `posts_answers` for chronologically earliest response & `<24h` accepted SLA flag |
| `bridge_question_tags` | `(question_id, tag)` exploded via `UNNEST(SPLIT(tags, '\|'))` | Fractional `tag_weight = 1.0 / COUNT(*) OVER (PARTITION BY question_id)` for additive zero-inflation reporting |
| `v_bridge_conservation_audit` | 1-row integrity check | Proves `SUM(tag_weight) == fact_question_rows` (`0.00%` inflation) vs unguarded naive bridge joins (`+148.87%`) |
| `v_tag_sla_metrics` | `tag` grain | `PERCENTILE_CONT(0.5)` & `PERCENTILE_CONT(0.9)` response SLAs, answer rate, and `<24h` accepted rate per tag |
| `fact_contributor_onboarding` | `user_id` PK (first question per developer) | `ROW_NUMBER()` first-question detection + 90-day post-window activity check with right-censoring guard (`is_mature_90d_cohort`) |
| `v_onboarding_funnel_retention` | 2-way & 4-way onboarding cohorts | Quantifies 90-day repeat contributor retention lift (`Accepted <24h` vs `Accepted >24h / Unanswered`) |
| `v_monthly_ecosystem_trends` | `question_month` grain | Monthly deduplicated question throughput & `<24h` resolution velocity |

---

## 2. Verified Warehouse Findings (`50,000` Questions / `82,000` Answers, `seed=42`)

> **Offline Reproducibility:** The local `sokit` DuckDB mirror runs deterministically offline (`50,000` questions, `82,000` answers, `18,000` users; `seed=42`) or ingests raw CSVs dropped into `data/raw/`. The BigQuery script (`sql/bigquery_stackoverflow.sql`) targets `bigquery-public-data.stackoverflow` directly.

- **Zero Bridge-Table Inflation (`v_bridge_conservation_audit`):** Exploding multi-tag strings (`python|pandas|sql`, `duckdb|sql`, `pytorch|llm`) produces **`124,435`** bridge rows (`2.5891` avg tags/question). An unguarded BI join inflates post counts by **`+148.87%`**, whereas `SUM(tag_weight)` conserves **`50,000.00`** and `COUNT(DISTINCT question_id)` yields **`50,000`** (**`0.00%` inflation**).
- **Tech Tag Response SLAs (`v_tag_sla_metrics`):**
  - **Fastest ecosystems:** `#pandas` (**`24.17 min`** P50 / `144.01 min` P90), `#react` & `#typescript` (**`27.78 min`** P50 / `184.47 min` P90), `#postgresql` (**`28.20 min`** P50 / `156.72 min` P90).
  - **Modern data stack:** `#sql` (**`39.90 min`** P50 / `269.97 min` P90), `#python` (**`42.93 min`** P50 / `361.86 min` P90), `#dbt` (**`51.97 min`** P50 / `315.11 min` P90), `#duckdb` (**`53.98 min`** P50 / `376.45 min` P90), `#bigquery` (**`55.01 min`** P50 / `328.06 min` P90).
  - **Tail bottlenecks:** `#langchain` (**`125.82 min`** P50 / `1,399.59 min` P90), `#llm` (**`120.23 min`** P50 / `1,180.77 min` P90), `#rust` (**`115.96 min`** P50 / `966.58 min` P90), `#pytorch` (**`97.14 min`** P50 / `896.89 min` P90).
- **Developer Onboarding Funnel (`n = 17,062` mature 90-day cohorts):**
  - **Accepted Answer `<24h`:** **`44.00%`** 90-day repeat contributor retention (`2,554 / 5,804`; `34.72%` repeat questions, `38.13%` answers).
  - **Accepted `>24h` / Unanswered:** **`17.73%`** 90-day repeat contributor retention (`1,996 / 11,258`) — yielding a **`+26.27 pp` retention lift (`2.48x` multiplier)**.
  - **4-Way Decay Curve:** `Accepted <24h` (**`44.00%`**) → `Accepted >24h` (**`25.03%`**) → `Answered (No Accept)` (**`18.36%`**) → `Unanswered` (**`10.77%`**).

| Tag SLA Bottlenecks & Bridge Audit | Onboarding & 90-Day Retention Funnel | Monthly Volume & Emerging Tag Shifts |
| :---: | :---: | :---: |
| ![Tag SLA and Bridge Audit](images/tag_sla_and_bridge_audit.png) | ![Onboarding Retention Funnel](images/onboarding_retention_funnel.png) | ![Ecosystem Cohort Trends](images/ecosystem_cohort_trends.png) |

---

## 3. Repository Structure & Quickstart

```text
stackoverflow-contributor-funnel-warehouse/
├── sql/
│   ├── bigquery_stackoverflow.sql   # Production BigQuery SQL (UNNEST SPLIT, FIRST_VALUE, PERCENTILE_CONT)
│   └── duckdb_stackoverflow.sql     # Offline DuckDB executable mirror
├── sokit/
│   ├── simulate.py                  # Deterministic 50k question / 82k answer generator (seed=42) + CSV loader
│   ├── warehouse.py                 # DuckDB runner, snapshot builder, and CSV exporter
│   ├── charts.py                    # 3 executive PNG visualizations (images/)
│   └── pipeline.py                  # CLI entrypoint (`python -m sokit.pipeline`)
├── docs/
│   └── looker_studio_spec.md        # Looker Studio calculated fields & dashboard layout blueprint
├── tests/
│   └── test_so_warehouse.py         # Unit tests (0% bridge inflation, FIRST_VALUE SLA, 90d retention delta)
├── assets/readout_snapshot.json     # Verified pipeline output snapshot
└── app.py                           # Interactive Streamlit explorer
```

```bash
py -3.11 -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# 1. Run DuckDB warehouse pipeline, export CSVs (data/export/), & render charts
python -m sokit.pipeline

# 2. Run unit test suite
pytest -v

# 3. Launch interactive Streamlit explorer
streamlit run app.py
```
