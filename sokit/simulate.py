"""Deterministic Stack Overflow schema data generator & raw CSV loader."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd


TARGET_QUESTIONS = 50_000
TARGET_ANSWERS = 82_000
TARGET_USERS = 18_000

# (tag_string, base_weight, median_sla_mins, sigma_sla, answer_prob, accept_prob_given_answered, accept_24h_prob_given_accept, growth_tilt)
TAG_BUNDLES = [
    ("python|pandas|sql", 0.115, 22.0, 1.05, 0.88, 0.68, 0.78, 0.0),
    ("python|fastapi", 0.055, 28.0, 1.10, 0.86, 0.64, 0.74, 0.15),
    ("duckdb|sql", 0.055, 42.0, 1.15, 0.84, 0.62, 0.72, 0.55),
    ("duckdb|python|parquet", 0.035, 54.0, 1.20, 0.81, 0.59, 0.68, 0.65),
    ("bigquery|sql|dbt", 0.055, 48.0, 1.18, 0.82, 0.61, 0.70, 0.30),
    ("snowflake|sql|analytics", 0.045, 52.0, 1.18, 0.80, 0.58, 0.68, 0.25),
    ("postgresql|sql", 0.075, 24.0, 1.05, 0.89, 0.70, 0.80, -0.10),
    ("pytorch|llm", 0.060, 96.0, 1.32, 0.72, 0.49, 0.54, 0.75),
    ("langchain|llm|python", 0.045, 112.0, 1.35, 0.70, 0.46, 0.52, 0.80),
    ("pytorch|python", 0.050, 68.0, 1.25, 0.77, 0.54, 0.62, 0.25),
    ("spark|pyspark|sql", 0.055, 62.0, 1.24, 0.79, 0.56, 0.64, 0.05),
    ("react|typescript", 0.085, 20.0, 1.02, 0.90, 0.71, 0.81, -0.05),
    ("nextjs|react|typescript", 0.050, 34.0, 1.12, 0.85, 0.63, 0.72, 0.30),
    ("kubernetes|docker", 0.065, 76.0, 1.28, 0.76, 0.53, 0.58, 0.10),
    ("terraform|aws|kubernetes", 0.040, 88.0, 1.30, 0.74, 0.51, 0.56, 0.15),
    ("rust|webassembly", 0.035, 108.0, 1.32, 0.73, 0.52, 0.57, 0.45),
    ("rust|tokio", 0.035, 92.0, 1.28, 0.75, 0.55, 0.60, 0.35),
    ("dbt|sql|python", 0.045, 44.0, 1.16, 0.83, 0.62, 0.71, 0.40),
]

LOCATIONS = [
    "Bengaluru, India",
    "San Francisco, CA",
    "London, UK",
    "Berlin, Germany",
    "New York, NY",
    "Toronto, Canada",
    "Singapore",
    "Austin, TX",
    "Amsterdam, Netherlands",
    "Remote",
]


def _pick_bundle_indices(rng: np.random.Generator, frac_years: np.ndarray) -> np.ndarray:
    """Sample tag bundle indices with subtle 2023-2025 ecosystem growth shifts."""
    n = len(frac_years)
    base_w = np.array([b[1] for b in TAG_BUNDLES], dtype=float)
    tilts = np.array([b[7] for b in TAG_BUNDLES], dtype=float)
    # Bin into 12 quarters for fast vectorized sampling
    q_bins = np.clip((frac_years * 12).astype(int), 0, 11)
    out = np.empty(n, dtype=int)
    for q in range(12):
        mask = q_bins == q
        count = int(mask.sum())
        if count == 0:
            continue
        progress = q / 11.0
        w = np.clip(base_w * (1.0 + tilts * (progress - 0.35)), 0.005, None)
        w = w / w.sum()
        out[mask] = rng.choice(len(TAG_BUNDLES), size=count, p=w)
    return out


def generate_stackoverflow_dataset(
    seed: int = 42,
    n_questions: int = TARGET_QUESTIONS,
    n_answers: int = TARGET_ANSWERS,
    n_users: int = TARGET_USERS,
) -> Dict[str, pd.DataFrame]:
    """Generate deterministic Stack Overflow-schema tables (`users`, `posts_questions`, `posts_answers`)."""
    rng = np.random.default_rng(seed)

    start_ts = pd.Timestamp("2023-01-01 00:00:00")
    end_ts = pd.Timestamp("2025-12-31 23:59:59")
    total_seconds = int((end_ts - start_ts).total_seconds())

    # 1. Users table (18,000 developers)
    user_ids = np.arange(1, n_users + 1, dtype=np.int64)
    # Users sign up between 2021-01-01 and 2025-10-15
    signup_start = pd.Timestamp("2021-01-01 00:00:00")
    signup_offsets = rng.integers(0, int((pd.Timestamp("2025-10-15") - signup_start).total_seconds()), size=n_users)
    user_signups = pd.to_datetime(signup_start) + pd.to_timedelta(signup_offsets, unit="s")
    reputations = np.clip(np.round(np.exp(rng.normal(4.8, 1.45, size=n_users))).astype(int), 1, 250_000)

    users_df = pd.DataFrame(
        {
            "id": user_ids,
            "display_name": [f"dev_{uid:05d}" for uid in user_ids],
            "reputation": reputations,
            "creation_date": user_signups,
            "location": rng.choice(LOCATIONS, size=n_users),
            "up_votes": rng.poisson(18, size=n_users),
            "down_votes": rng.poisson(2, size=n_users),
            "views": rng.integers(10, 5000, size=n_users),
        }
    )

    # 2. Each user's first question (18,000 questions)
    # Seed ~45% early-2023 cohorts + steady onboarding through 2025-12-15 so monthly volume stays organic
    fq_span = int((pd.Timestamp("2025-12-15") - start_ts).total_seconds())
    early_span = int((pd.Timestamp("2023-07-01") - start_ts).total_seconds())
    is_early_cohort = rng.random(n_users) < 0.45
    raw_fq_offsets = np.where(
        is_early_cohort,
        rng.integers(0, early_span, size=n_users),
        rng.integers(0, fq_span, size=n_users),
    )
    fq_offsets = np.maximum(
        raw_fq_offsets,
        np.maximum(0, (user_signups - start_ts).total_seconds().astype(int)) + rng.integers(60, 86400 * 30, size=n_users),
    )
    fq_offsets = np.clip(fq_offsets, 0, fq_span - 1)
    fq_dates = pd.to_datetime(start_ts) + pd.to_timedelta(fq_offsets, unit="s")
    fq_frac = fq_offsets / float(total_seconds)
    fq_bundle_idx = _pick_bundle_indices(rng, fq_frac)

    # Determine first-question outcomes so we can simulate authentic 90-day retention
    fq_answered = np.zeros(n_users, dtype=bool)
    fq_accepted = np.zeros(n_users, dtype=bool)
    fq_accept_24h = np.zeros(n_users, dtype=bool)
    fq_first_ans_mins = np.full(n_users, np.nan)
    fq_acc_ans_mins = np.full(n_users, np.nan)

    for i, b_idx in enumerate(fq_bundle_idx):
        _, _, med_m, sig_m, p_ans, p_acc, p_acc24, _ = TAG_BUNDLES[b_idx]
        if rng.random() < p_ans:
            fq_answered[i] = True
            first_m = float(np.clip(rng.lognormal(np.log(med_m), sig_m), 1.5, 60.0 * 24.0 * 14.0))
            fq_first_ans_mins[i] = first_m
            if rng.random() < p_acc:
                fq_accepted[i] = True
                if first_m <= 1400.0 and rng.random() < p_acc24:
                    # Accepted answer arrives at or shortly after first answer, strictly <= 1440 mins
                    acc_m = min(1435.0, first_m + (0.0 if rng.random() < 0.72 else float(rng.uniform(5.0, 240.0))))
                    fq_acc_ans_mins[i] = acc_m
                    fq_accept_24h[i] = True
                else:
                    # Accepted > 24h
                    acc_m = max(1450.0, first_m + float(rng.lognormal(np.log(1800.0), 0.75)))
                    fq_acc_ans_mins[i] = min(acc_m, 60.0 * 24.0 * 21.0)

    # 90-day retention probabilities driven by first-question onboarding outcome
    # Accepted <24h: ~44%, Accepted >24h: ~26%, Answered (No Accept): ~19%, Unanswered: ~11%
    ret_probs = np.where(
        fq_accept_24h,
        0.44,
        np.where(fq_accepted, 0.26, np.where(fq_answered, 0.19, 0.11)),
    )
    retained_90d = rng.random(n_users) < ret_probs

    # Build question rows list (start with 18,000 first questions)
    q_owners = user_ids.copy()
    q_dates = fq_dates.copy()
    q_bundles = fq_bundle_idx.copy()
    q_answered = fq_answered.copy()
    q_accepted = fq_accepted.copy()
    q_first_mins = fq_first_ans_mins.copy()
    q_acc_mins = fq_acc_ans_mins.copy()

    # Track guaranteed 90-day answer commitments for retained users
    committed_answers_owner = []
    committed_answers_ts = []

    extra_q_owners = []
    extra_q_dates = []

    retained_indices = np.where(retained_90d)[0]
    for idx in retained_indices:
        uid = int(user_ids[idx])
        fq_ts = fq_dates[idx]
        # Retained users contribute via repeat question, repeat answer, or both inside (0, 90d]
        mode = rng.random()
        if mode < 0.58:
            # Repeat question in (2h, 89d]
            delta_s = int(rng.integers(7200, 89 * 86400))
            cand_ts = fq_ts + pd.Timedelta(seconds=delta_s)
            if cand_ts <= end_ts:
                extra_q_owners.append(uid)
                extra_q_dates.append(cand_ts)
            else:
                # Fallback if near year-end: still log if within end_ts
                pass
        if mode >= 0.38:
            # Repeat answer inside (2h, 89d]
            delta_s = int(rng.integers(7200, 89 * 86400))
            cand_ts = fq_ts + pd.Timedelta(seconds=delta_s)
            if cand_ts <= end_ts:
                committed_answers_owner.append(uid)
                committed_answers_ts.append(cand_ts)

    # Top up remaining questions to reach exact TARGET_QUESTIONS (50,000)
    # Only assign to (a) retained_90d users anytime after fq_ts + 1h, or (b) any user strictly AFTER fq_ts + 92d
    n_needed_q = n_questions - n_users - len(extra_q_owners)
    if n_needed_q < 0:
        # Trim deterministically if ever exceeded
        keep = n_questions - n_users
        extra_q_owners = extra_q_owners[:keep]
        extra_q_dates = extra_q_dates[:keep]
        n_needed_q = 0

    if n_needed_q > 0:
        # Build eligible pool of (uid, min_ts) where min_ts allows posting without polluting unretained 90d window
        eligible_uids = []
        eligible_min_s = []
        end_epoch = int(end_ts.timestamp())
        fq_epochs = fq_dates.to_numpy(dtype="datetime64[s]").astype(np.int64)
        for idx in range(n_users):
            uid = int(user_ids[idx])
            min_ep = int(fq_epochs[idx]) + (3600 if retained_90d[idx] else 92 * 86400)
            if min_ep < end_epoch - 3600:
                eligible_uids.append(uid)
                eligible_min_s.append(min_ep)
        eligible_uids = np.array(eligible_uids, dtype=np.int64)
        eligible_min_s = np.array(eligible_min_s, dtype=np.int64)
        # Skew toward repeat/retained contributors
        weights = np.where(np.isin(eligible_uids, user_ids[retained_90d]), 4.5, 1.0)
        weights = weights / weights.sum()
        chosen = rng.choice(len(eligible_uids), size=n_needed_q, p=weights)
        chosen_uids = eligible_uids[chosen]
        chosen_min = eligible_min_s[chosen]
        chosen_ts_ep = rng.integers(chosen_min, end_epoch)
        extra_q_owners.extend(chosen_uids.tolist())
        extra_q_dates.extend(pd.to_datetime(chosen_ts_ep, unit="s").tolist())

    extra_q_dates_ser = pd.to_datetime(extra_q_dates)
    extra_frac = np.clip((extra_q_dates_ser - start_ts).total_seconds().to_numpy() / float(total_seconds), 0.0, 1.0)
    extra_bundles = _pick_bundle_indices(rng, extra_frac)

    # Outcomes for follow-up questions
    n_extra = len(extra_q_owners)
    ex_answered = np.zeros(n_extra, dtype=bool)
    ex_accepted = np.zeros(n_extra, dtype=bool)
    ex_first_mins = np.full(n_extra, np.nan)
    ex_acc_mins = np.full(n_extra, np.nan)
    for i, b_idx in enumerate(extra_bundles):
        _, _, med_m, sig_m, p_ans, p_acc, p_acc24, _ = TAG_BUNDLES[b_idx]
        if rng.random() < p_ans:
            ex_answered[i] = True
            first_m = float(np.clip(rng.lognormal(np.log(med_m), sig_m), 1.5, 60.0 * 24.0 * 14.0))
            ex_first_mins[i] = first_m
            if rng.random() < p_acc:
                ex_accepted[i] = True
                if first_m <= 1400.0 and rng.random() < p_acc24:
                    ex_acc_mins[i] = min(1435.0, first_m + (0.0 if rng.random() < 0.72 else float(rng.uniform(5.0, 240.0))))
                else:
                    ex_acc_mins[i] = min(max(1450.0, first_m + float(rng.lognormal(np.log(1800.0), 0.75))), 60.0 * 24.0 * 21.0)

    all_q_owners = np.concatenate([q_owners, np.array(extra_q_owners, dtype=np.int64)])
    all_q_dates = pd.DatetimeIndex(np.concatenate([q_dates.to_numpy(), extra_q_dates_ser.to_numpy()]))
    all_q_bundles = np.concatenate([q_bundles, extra_bundles])
    all_q_answered = np.concatenate([q_answered, ex_answered])
    all_q_accepted = np.concatenate([q_accepted, ex_accepted])
    all_q_first_mins = np.concatenate([q_first_mins, ex_first_mins])
    all_q_acc_mins = np.concatenate([q_acc_mins, ex_acc_mins])

    # Sort questions chronologically and assign clean sequential IDs
    order = np.argsort(all_q_dates.to_numpy(), kind="mergesort")
    all_q_owners = all_q_owners[order]
    all_q_dates = all_q_dates[order]
    all_q_bundles = all_q_bundles[order]
    all_q_answered = all_q_answered[order]
    all_q_accepted = all_q_accepted[order]
    all_q_first_mins = all_q_first_mins[order]
    all_q_acc_mins = all_q_acc_mins[order]

    q_ids = np.arange(100_001, 100_001 + n_questions, dtype=np.int64)
    q_tags = np.array([TAG_BUNDLES[b][0] for b in all_q_bundles])

    # 3. Allocate exact TARGET_ANSWERS (82,000) across answered questions
    ans_idx = np.where(all_q_answered)[0]
    n_ans_q = len(ans_idx)
    # Give every answered question at least 1 answer, then distribute remaining answers via multinomial
    base_counts = np.ones(n_ans_q, dtype=int)
    rem_answers = n_answers - n_ans_q
    if rem_answers < 0:
        raise ValueError("TARGET_ANSWERS must be >= number of answered questions.")
    # Accepted questions attract slightly more competing answers
    ans_weights = np.where(all_q_accepted[ans_idx], 1.45, 0.85)
    ans_weights = ans_weights / ans_weights.sum()
    extra_counts = rng.multinomial(rem_answers, ans_weights)
    q_ans_counts = np.zeros(n_questions, dtype=int)
    q_ans_counts[ans_idx] = base_counts + extra_counts

    # Build answer timestamps & accepted_answer_id mapping
    # Expand parent indices for all 82,000 answers
    parent_q_idx = np.repeat(np.arange(n_questions), q_ans_counts)
    assert len(parent_q_idx) == n_answers

    # Compute offset minutes per answer
    ans_creation_dates = np.empty(n_answers, dtype="datetime64[ns]")
    accepted_answer_ids = pd.array([pd.NA] * n_questions, dtype="Int64")
    ans_ids = np.arange(500_001, 500_001 + n_answers, dtype=np.int64)

    # Pre-allocate arrays for fast per-question answer offset generation
    q_offsets_in_ans = np.zeros(n_questions + 1, dtype=int)
    np.cumsum(q_ans_counts, out=q_offsets_in_ans[1:])

    q_dates_ns = all_q_dates.to_numpy(dtype="datetime64[ns]")
    # Vectorize first answer timestamps, then jitter subsequent answers
    first_ans_pos = q_offsets_in_ans[ans_idx]
    first_ans_deltas = pd.to_timedelta(all_q_first_mins[ans_idx], unit="m").to_numpy()
    ans_creation_dates[first_ans_pos] = q_dates_ns[ans_idx] + first_ans_deltas

    # Subsequent answers (pos > first_ans_pos)
    is_first_pos = np.zeros(n_answers, dtype=bool)
    is_first_pos[first_ans_pos] = True
    subseq_mask = ~is_first_pos
    n_subseq = int(subseq_mask.sum())
    subseq_extra_mins = rng.lognormal(np.log(90.0), 1.35, size=n_subseq)
    subseq_base_mins = all_q_first_mins[parent_q_idx[subseq_mask]] + np.clip(subseq_extra_mins, 1.0, 60.0 * 24.0 * 14.0)
    ans_creation_dates[subseq_mask] = q_dates_ns[parent_q_idx[subseq_mask]] + pd.to_timedelta(subseq_base_mins, unit="m").to_numpy()

    # Assign accepted_answer_id accurately matching all_q_acc_mins
    acc_q_indices = np.where(all_q_accepted)[0]
    for qi in acc_q_indices:
        start_p = q_offsets_in_ans[qi]
        cnt = q_ans_counts[qi]
        acc_ns = np.timedelta64(int(round(float(all_q_acc_mins[qi]) * 60_000_000_000)), "ns")
        acc_ts = q_dates_ns[qi] + acc_ns
        # If first answer matches acc_mins (or cnt == 1), set accepted to first answer and ensure timestamp matches
        if cnt == 1 or abs(all_q_acc_mins[qi] - all_q_first_mins[qi]) < 0.01:
            accepted_answer_ids[qi] = int(ans_ids[start_p])
            ans_creation_dates[start_p] = acc_ts
        else:
            # Put accepted on second answer so first answer SLA and accepted SLA can differ realistically
            accepted_answer_ids[qi] = int(ans_ids[start_p + 1])
            ans_creation_dates[start_p + 1] = acc_ts

    # Assign answer owner_user_ids without polluting unretained users' 90-day windows
    # First place committed 90-day answers onto answers whose timestamp falls inside (fq_ts, fq_ts + 90d]
    ans_owner_ids = np.zeros(n_answers, dtype=np.int64)
    ans_dates_s = ans_creation_dates.astype("datetime64[s]").astype(np.int64)
    fq_epochs_by_uid = (fq_dates.to_numpy(dtype="datetime64[s]").astype(np.int64))

    # Build fast lookup of retained users' eligible answer timestamps
    # Sort answer indices by timestamp for binary search assignment of committed answers
    ans_sort = np.argsort(ans_dates_s)
    sorted_ans_dates_s = ans_dates_s[ans_sort]
    used_ans_slots = np.zeros(n_answers, dtype=bool)

    for uid, target_ts in zip(committed_answers_owner, committed_answers_ts):
        fq_s = int(fq_epochs_by_uid[uid - 1])
        lo = int(np.searchsorted(sorted_ans_dates_s, fq_s + 60, side="left"))
        hi = int(np.searchsorted(sorted_ans_dates_s, fq_s + 90 * 86400, side="right"))
        if lo < hi:
            # Probe up to 10 random slots in [lo, hi) for an unused slot where parent owner != uid
            for _ in range(12):
                pos = int(rng.integers(lo, hi))
                raw_ai = int(ans_sort[pos])
                if not used_ans_slots[raw_ai] and all_q_owners[parent_q_idx[raw_ai]] != uid:
                    ans_owner_ids[raw_ai] = uid
                    used_ans_slots[raw_ai] = True
                    break

    # Remaining answers: pick active contributors (high reputation users or retained_90d users or >91d post-fq)
    # Create an active contributor pool of 4,500 users whose "community answerer start" is safe:
    # For retained users -> safe anytime after fq_ts + 1h; for non-retained -> safe only after fq_ts + 92d
    rem_slots = np.where(~used_ans_slots)[0]
    safe_min_s = np.where(retained_90d, fq_epochs_by_uid + 3600, fq_epochs_by_uid + 92 * 86400)
    # Weight higher-reputation users more heavily as answerers
    ans_user_w = np.sqrt(reputations) * np.where(retained_90d, 2.5, 1.0)
    ans_user_w = ans_user_w / ans_user_w.sum()

    early_retained = retained_indices[np.argsort(fq_epochs_by_uid[retained_indices])]
    batch_candidates = rng.choice(user_ids, size=len(rem_slots) * 2, p=ans_user_w)
    cand_ptr = 0
    for ai in rem_slots:
        a_s = int(ans_dates_s[ai])
        p_owner = int(all_q_owners[parent_q_idx[ai]])
        chosen_uid = 0
        # Fast probe
        for _ in range(8):
            if cand_ptr >= len(batch_candidates):
                batch_candidates = rng.choice(user_ids, size=len(rem_slots), p=ans_user_w)
                cand_ptr = 0
            c_uid = int(batch_candidates[cand_ptr])
            cand_ptr += 1
            if c_uid != p_owner and safe_min_s[c_uid - 1] <= a_s:
                chosen_uid = c_uid
                break
        if chosen_uid == 0:
            # Guaranteed safe fallback: pick an early retained user (or any user whose first_q is > a_s)
            for r_idx in early_retained[:30]:
                r_uid = int(user_ids[r_idx])
                if r_uid != p_owner and fq_epochs_by_uid[r_uid - 1] <= a_s:
                    chosen_uid = r_uid
                    break
            if chosen_uid == 0:
                chosen_uid = int(user_ids[early_retained[0]]) if int(user_ids[early_retained[0]]) != p_owner else int(user_ids[early_retained[1]])
        ans_owner_ids[ai] = chosen_uid

    # Assemble DataFrames matching bigquery-public-data.stackoverflow schema
    q_scores = np.where(all_q_accepted, rng.integers(1, 28, size=n_questions), rng.integers(-1, 10, size=n_questions))
    q_views = np.clip((rng.lognormal(5.4, 1.15, size=n_questions) * np.where(all_q_accepted, 1.6, 0.9)).astype(int), 15, 250_000)

    posts_questions_df = pd.DataFrame(
        {
            "id": q_ids,
            "title": [f"Question {qid}: {t.replace('|', ' / ')}" for qid, t in zip(q_ids, q_tags)],
            "body": [f"Technical discussion on {t}" for t in q_tags],
            "accepted_answer_id": accepted_answer_ids,
            "answer_count": q_ans_counts,
            "comment_count": rng.poisson(1.8, size=n_questions),
            "creation_date": all_q_dates,
            "last_activity_date": all_q_dates + pd.to_timedelta(rng.integers(10, 86400 * 7, size=n_questions), unit="s"),
            "owner_user_id": all_q_owners,
            "score": q_scores,
            "tags": q_tags,
            "view_count": q_views,
        }
    )

    ans_scores = rng.integers(0, 22, size=n_answers)
    posts_answers_df = pd.DataFrame(
        {
            "id": ans_ids,
            "body": "Proposed solution and benchmark details.",
            "creation_date": pd.to_datetime(ans_creation_dates),
            "last_activity_date": pd.to_datetime(ans_creation_dates) + pd.to_timedelta(rng.integers(5, 3600, size=n_answers), unit="s"),
            "owner_user_id": ans_owner_ids,
            "parent_id": q_ids[parent_q_idx],
            "score": ans_scores,
        }
    )

    return {
        "users": users_df,
        "posts_questions": posts_questions_df,
        "posts_answers": posts_answers_df,
    }


def load_or_generate(raw_dir: Path | None = None, seed: int = 42) -> Tuple[Dict[str, pd.DataFrame], str]:
    """Load CSVs from `data/raw/` if all 3 exist, else generate deterministic dataset (`seed=42`)."""
    if raw_dir is not None:
        q_path = raw_dir / "posts_questions.csv"
        a_path = raw_dir / "posts_answers.csv"
        u_path = raw_dir / "users.csv"
        if q_path.exists() and a_path.exists() and u_path.exists():
            questions = pd.read_csv(q_path, parse_dates=["creation_date", "last_activity_date"])
            answers = pd.read_csv(a_path, parse_dates=["creation_date", "last_activity_date"])
            users = pd.read_csv(u_path, parse_dates=["creation_date"])
            if "accepted_answer_id" in questions.columns:
                questions["accepted_answer_id"] = questions["accepted_answer_id"].astype("Int64")
            return {"users": users, "posts_questions": questions, "posts_answers": answers}, "csv_ingest"

    return generate_stackoverflow_dataset(seed=seed), "deterministic_simulation"
