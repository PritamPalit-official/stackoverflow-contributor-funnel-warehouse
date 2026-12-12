"""Publication-quality chart generator for the Stack Overflow Contributor Funnel Warehouse."""

from __future__ import annotations

from pathlib import Path
from typing import List

import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd

from sokit.warehouse import StackOverflowWarehouse


plt.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
        "axes.edgecolor": "#D0D7DE",
        "axes.linewidth": 0.8,
        "axes.grid": True,
        "grid.color": "#EAECEF",
        "grid.linestyle": "--",
        "grid.linewidth": 0.6,
        "figure.facecolor": "#FFFFFF",
        "axes.facecolor": "#FFFFFF",
    }
)


def _plot_tag_sla_and_bridge(wh: StackOverflowWarehouse, out_path: Path) -> None:
    tag_df = wh.get_tag_sla_metrics().head(14).copy()
    tag_df = tag_df.sort_values("median_first_answer_mins", ascending=True)
    audit = wh.get_bridge_conservation_audit().iloc[0]

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(15.5, 6.8), gridspec_kw={"width_ratios": [1.45, 1.0]}
    )

    # Panel 1: Dumbbell chart for P50 vs P90 minutes-to-first-answer
    y_pos = np.arange(len(tag_df))
    p50 = tag_df["median_first_answer_mins"].to_numpy()
    p90 = tag_df["p90_first_answer_mins"].to_numpy()
    tags = tag_df["tag"].tolist()

    for idx, (m50, m90) in enumerate(zip(p50, p90)):
        ax1.plot([m50, m90], [idx, idx], color="#94A3B8", linewidth=2.2, zorder=2)

    ax1.scatter(p50, y_pos, color="#0F766E", s=72, zorder=3, label="Median (P50) First Answer")
    ax1.scatter(p90, y_pos, color="#EA580C", s=72, zorder=3, label="P90 First Answer")

    max_p90 = float(p90.max())
    for idx, (m50, m90, tag) in enumerate(zip(p50, p90, tags)):
        ax1.text(
            m90 + max_p90 * 0.025,
            idx,
            f"P50: {m50:.0f}m | P90: {m90:.0f}m",
            va="center",
            ha="left",
            fontsize=8.5,
            color="#1E293B",
        )

    ax1.set_yticks(y_pos)
    ax1.set_yticklabels([f"#{t}" for t in tags], fontsize=9.5, fontweight="normal", color="#0F172A")
    ax1.set_xlim(0, max_p90 * 1.42)
    ax1.set_xlabel("Minutes to First Answer (FIRST_VALUE + PERCENTILE_CONT)", fontsize=10, color="#334155")
    ax1.set_title("Tech Tag Response SLA: Median (P50) vs P90 Tail", fontsize=12, fontweight="bold", pad=12, color="#0F172A")
    ax1.legend(loc="lower right", frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", fontsize=9)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Panel 2: Bridge Conservation Audit
    fact_n = float(audit["fact_question_rows"])
    naive_n = float(audit["bridge_raw_rows"])
    conserved_n = float(audit["bridge_conserved_sum"])
    distinct_n = float(audit["bridge_distinct_questions"])
    naive_inf = float(audit["naive_join_inflation_pct"])

    labels = [
        "fact_questions\n(True Grain)",
        "Naive Bridge JOIN\n(Double-Counted)",
        "SUM(tag_weight)\n(Conserved Bridge)",
        "COUNT(DISTINCT id)\n(Deduplicated)",
    ]
    values = [fact_n, naive_n, conserved_n, distinct_n]
    colors = ["#1D4ED8", "#DC2626", "#0F766E", "#059669"]

    bars = ax2.bar(labels, values, color=colors, width=0.56, zorder=3)
    ax2.axhline(fact_n, color="#1D4ED8", linestyle=":", linewidth=1.4, zorder=2, label=f"True Total = {int(fact_n):,}")

    for i, (bar, val) in enumerate(zip(bars, values)):
        if i == 1:
            txt = f"{int(val):,}\n(+{naive_inf:.1f}% inflation)"
            txt_color = "#B91C1C"
        elif i == 2:
            txt = f"{val:,.0f}\n(0.00% inflation)"
            txt_color = "#0F766E"
        elif i == 3:
            txt = f"{int(val):,}\n(0.00% inflation)"
            txt_color = "#047857"
        else:
            txt = f"{int(val):,}\n(Baseline)"
            txt_color = "#1E40AF"
        ax2.text(
            bar.get_x() + bar.get_width() / 2.0,
            val + naive_n * 0.025,
            txt,
            ha="center",
            va="bottom",
            fontsize=8.8,
            fontweight="bold",
            color=txt_color,
        )

    ax2.set_ylim(0, naive_n * 1.24)
    ax2.yaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))
    ax2.set_ylabel("Question Count Total", fontsize=10, color="#334155")
    ax2.set_title("Bridge Table Conservation Audit (UNNEST Safety)", fontsize=12, fontweight="bold", pad=12, color="#0F172A")
    ax2.tick_params(axis="x", labelsize=8.8)
    ax2.legend(loc="upper right", frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", fontsize=9)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(
        "Stack Overflow Warehouse: Multi-Tag SLA Bottlenecks & Zero-Inflation Bridge Audit",
        fontsize=14,
        fontweight="bold",
        color="#0F172A",
        y=0.98,
    )
    plt.tight_layout(rect=[0, 0.01, 1, 0.94])
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def _plot_onboarding_funnel(wh: StackOverflowWarehouse, out_path: Path) -> None:
    f2 = wh.get_onboarding_funnel_2way().copy()
    f4 = wh.get_onboarding_funnel_4way().copy()

    # Ensure deterministic ordering
    order_2 = ["Accepted <24h", "Accepted >24h / Unanswered"]
    f2["onboarding_outcome_2way"] = pd.Categorical(f2["onboarding_outcome_2way"], categories=order_2, ordered=True)
    f2 = f2.sort_values("onboarding_outcome_2way")

    order_4 = ["Accepted <24h", "Accepted >24h", "Answered (No Accept)", "Unanswered"]
    f4["onboarding_outcome_4way"] = pd.Categorical(f4["onboarding_outcome_4way"], categories=order_4, ordered=True)
    f4 = f4.sort_values("onboarding_outcome_4way")

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15.0, 6.2), gridspec_kw={"width_ratios": [1.0, 1.25]})

    # Panel 1: 2-Way Retention Comparison
    x2 = np.arange(len(f2))
    rets2 = f2["retention_90d_pct"].to_numpy()
    cohorts2 = f2["cohort_users"].to_numpy()
    colors2 = ["#0F766E", "#64748B"]

    bars2 = ax1.bar(x2, rets2, color=colors2, width=0.50, zorder=3)
    for bar, ret, n_u in zip(bars2, rets2, cohorts2):
        ax1.text(
            bar.get_x() + bar.get_width() / 2.0,
            ret + 1.2,
            f"{ret:.2f}%\n(n={int(n_u):,})",
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="bold",
            color="#0F172A",
        )

    delta_pp = float(rets2[0] - rets2[1])
    mult = float(rets2[0] / rets2[1]) if rets2[1] > 0 else 0.0
    ax1.annotate(
        f"+{delta_pp:.2f} pp lift ({mult:.2f}x retention)",
        xy=(0.24, rets2[0] * 0.97),
        xytext=(0.60, max(rets2) * 1.16),
        ha="center",
        fontsize=10,
        fontweight="bold",
        color="#0F766E",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#ECFDF5", edgecolor="#0F766E", lw=1.2),
        arrowprops=dict(arrowstyle="->", color="#0F766E", lw=1.3),
    )

    ax1.set_xticks(x2)
    ax1.set_xticklabels(f2["onboarding_outcome_2way"].tolist(), fontsize=10, fontweight="normal")
    ax1.set_ylim(0, max(rets2) * 1.32)
    ax1.set_ylabel("90-Day Repeat Contributor Retention (%)", fontsize=10, color="#334155")
    ax1.set_title("First Question SLA vs 90-Day Retention (Mature Cohorts)", fontsize=11.5, fontweight="bold", pad=12)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Panel 2: 4-Way Granular Funnel Decomposition
    x4 = np.arange(len(f4))
    width = 0.26
    r_total = f4["retention_90d_pct"].to_numpy()
    r_q = f4["repeat_question_90d_pct"].to_numpy()
    r_a = f4["repeat_answer_90d_pct"].to_numpy()

    b1 = ax2.bar(x4 - width, r_total, width=width, color="#1D4ED8", label="Any 90d Repeat Post", zorder=3)
    b2 = ax2.bar(x4, r_q, width=width, color="#0EA5E9", label="Repeat Question (90d)", zorder=3)
    b3 = ax2.bar(x4 + width, r_a, width=width, color="#F59E0B", label="First/Repeat Answer (90d)", zorder=3)

    for bars, col in [(b1, "#1E3A8A"), (b2, "#0369A1"), (b3, "#B45309")]:
        for bar in bars:
            h = bar.get_height()
            ax2.text(
                bar.get_x() + bar.get_width() / 2.0,
                h + 0.8,
                f"{h:.1f}%",
                ha="center",
                va="bottom",
                fontsize=8.2,
                fontweight="bold",
                color=col,
            )

    ax2.set_xticks(x4)
    ax2.set_xticklabels(
        [f"{lbl}\n(n={int(n):,})" for lbl, n in zip(f4["onboarding_outcome_4way"], f4["cohort_users"])],
        fontsize=9,
    )
    ax2.set_ylim(0, max(r_total) * 1.22)
    ax2.set_ylabel("90-Day Contributor Rate (%)", fontsize=10, color="#334155")
    ax2.set_title("Retention Decomposition: Repeat Askers vs New Answerers", fontsize=11.5, fontweight="bold", pad=12)
    ax2.legend(loc="upper right", frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", fontsize=8.8)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(
        "Developer Onboarding Funnel: Fast Accepted Answers Drive 90-Day Contributor Retention",
        fontsize=14,
        fontweight="bold",
        color="#0F172A",
        y=0.98,
    )
    plt.tight_layout(rect=[0, 0.01, 1, 0.94])
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def _plot_ecosystem_trends(wh: StackOverflowWarehouse, out_path: Path) -> None:
    monthly = wh.get_monthly_trends().copy()
    monthly["question_month"] = pd.to_datetime(monthly["question_month"])

    # Compute fractional tag share in 2023 vs 2025 via conserved tag_weight (0% bridge inflation)
    tag_shift = wh.query(
        """
        WITH yr_totals AS (
          SELECT
            EXTRACT(YEAR FROM question_date) AS yr,
            SUM(tag_weight) AS total_weighted_questions
          FROM bridge_question_tags
          WHERE EXTRACT(YEAR FROM question_date) IN (2023, 2025)
          GROUP BY yr
        ),
        tag_yr AS (
          SELECT
            b.tag,
            EXTRACT(YEAR FROM b.question_date) AS yr,
            SUM(b.tag_weight) AS weighted_q
          FROM bridge_question_tags AS b
          WHERE EXTRACT(YEAR FROM b.question_date) IN (2023, 2025)
          GROUP BY b.tag, yr
        ),
        pivoted AS (
          SELECT
            ty.tag,
            MAX(CASE WHEN ty.yr = 2023 THEN ty.weighted_q * 100.0 / yt.total_weighted_questions ELSE 0 END) AS share_2023_pct,
            MAX(CASE WHEN ty.yr = 2025 THEN ty.weighted_q * 100.0 / yt.total_weighted_questions ELSE 0 END) AS share_2025_pct
          FROM tag_yr AS ty
          INNER JOIN yr_totals AS yt ON ty.yr = yt.yr
          GROUP BY ty.tag
        )
        SELECT
          tag,
          ROUND(share_2023_pct, 2) AS share_2023_pct,
          ROUND(share_2025_pct, 2) AS share_2025_pct,
          ROUND(share_2025_pct - share_2023_pct, 2) AS delta_pp
        FROM pivoted
        ORDER BY ABS(share_2025_pct - share_2023_pct) DESC
        LIMIT 10;
        """
    )
    tag_shift = tag_shift.sort_values("delta_pp", ascending=True)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15.2, 6.2), gridspec_kw={"width_ratios": [1.2, 1.0]})

    # Panel 1: Monthly Distinct Questions + Accepted <24h Rate
    dates = monthly["question_month"]
    q_counts = monthly["distinct_questions"]
    acc24_rate = monthly["accepted_24h_rate_pct"]

    ax1.bar(dates, q_counts, width=20, color="#CBD5E1", edgecolor="#94A3B8", alpha=0.85, label="Distinct Questions / Month", zorder=2)
    ax1.set_ylabel("Distinct Questions (fact_questions grain)", fontsize=10, color="#334155")
    ax1.set_ylim(0, float(q_counts.max()) * 1.32)
    ax1.yaxis.set_major_formatter(mticker.StrMethodFormatter("{x:,.0f}"))

    ax1_r = ax1.twinx()
    ax1_r.plot(dates, acc24_rate, color="#0F766E", marker="o", markersize=3.8, linewidth=2.1, label="Accepted <24h Rate (%)", zorder=4)
    ax1_r.set_ylabel("Accepted <24h Rate (%)", fontsize=10, color="#0F766E")
    ax1_r.set_ylim(0, max(55.0, float(acc24_rate.max()) * 1.30))
    ax1_r.grid(False)

    ax1.set_title("Monthly Question Volume & <24h Accepted Rate (2023–2025)", fontsize=11.5, fontweight="bold", pad=12)
    ax1.tick_params(axis="x", rotation=25, labelsize=8.8)
    ax1.spines["top"].set_visible(False)
    ax1_r.spines["top"].set_visible(False)

    lines_1, labels_1 = ax1.get_legend_handles_labels()
    lines_2, labels_2 = ax1_r.get_legend_handles_labels()
    ax1.legend(lines_1 + lines_2, labels_1 + labels_2, loc="upper right", frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", fontsize=8.8)

    # Panel 2: Fractional Tag Share Shift (2023 -> 2025)
    y_idx = np.arange(len(tag_shift))
    deltas = tag_shift["delta_pp"].to_numpy()
    bar_colors = ["#0F766E" if d >= 0 else "#E11D48" for d in deltas]

    ax2.barh(y_idx, deltas, color=bar_colors, height=0.58, zorder=3)
    ax2.axvline(0.0, color="#334155", linewidth=1.0, zorder=2)

    max_abs = max(0.5, float(np.max(np.abs(deltas))))
    for idx, (d, s23, s25) in enumerate(zip(deltas, tag_shift["share_2023_pct"], tag_shift["share_2025_pct"])):
        offset = max_abs * 0.04
        if d >= 0:
            ax2.text(d + offset, idx, f"+{d:.2f} pp ({s23:.1f}%→{s25:.1f}%)", va="center", ha="left", fontsize=8.4, color="#0F172A")
        else:
            ax2.text(d - offset, idx, f"{d:.2f} pp ({s23:.1f}%→{s25:.1f}%)", va="center", ha="right", fontsize=8.4, color="#0F172A")

    ax2.set_yticks(y_idx)
    ax2.set_yticklabels([f"#{t}" for t in tag_shift["tag"]], fontsize=9.5, fontweight="normal")
    ax2.set_xlim(-max_abs * 1.75, max_abs * 1.85)
    ax2.set_xlabel("Conserved Tag Share Shift (pp, 2023 → 2025)", fontsize=10, color="#334155")
    ax2.set_title("Ecosystem Tag Mix Shift (Conserved SUM(tag_weight))", fontsize=11.5, fontweight="bold", pad=12)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.suptitle(
        "Developer Ecosystem Dynamics: Monthly Resolution Throughput & Emerging Tag Shifts",
        fontsize=14,
        fontweight="bold",
        color="#0F172A",
        y=0.98,
    )
    plt.tight_layout(rect=[0, 0.01, 1, 0.94])
    fig.savefig(out_path, dpi=160)
    plt.close(fig)


def generate_all_charts(wh: StackOverflowWarehouse, images_dir: Path) -> List[Path]:
    """Generate the 3 core PNG visualizations inside `images_dir`."""
    images_dir = Path(images_dir)
    images_dir.mkdir(parents=True, exist_ok=True)

    p1 = images_dir / "tag_sla_and_bridge_audit.png"
    p2 = images_dir / "onboarding_retention_funnel.png"
    p3 = images_dir / "ecosystem_cohort_trends.png"

    _plot_tag_sla_and_bridge(wh, p1)
    _plot_onboarding_funnel(wh, p2)
    _plot_ecosystem_trends(wh, p3)
    return [p1, p2, p3]
