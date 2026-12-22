#!/usr/bin/env python
"""Draw the entity relationship diagram (docs/er_diagram.png) with matplotlib.

Notation
  PK  primary key        FK  foreign key        UQ  uniqueness constraint
  1 .. 0..N / 0..1 / 1  cardinality at the two ends of the relationship
  Every foreign key is NOT NULL, so child rows have total participation;
  review_resolution and resolution_audit exist only for a resolved case.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "er_diagram.png"

TITLE_BG = "#1f3864"
BODY_BG = "#eef2f9"
BORDER = "#1f3864"
EDGE = "#444444"

TITLE_H = 6.0
LINE_H = 4.6
FONT = 6.6

# One entry per entity: name -> (x, y_top, width, columns)
TABLES: dict[str, tuple[float, float, float, list[str]]] = {
    # ---- column 1 ----
    "import_batch": (6, 132, 44, [
        "PK batch_id",
        "started_at, finished_at",
        "market_file, market_sha256",
        "price_file, price_sha256",
        "counts: markets_* , prices_*",
        "status: running | completed | failed",
    ]),
    "market": (6, 88, 44, [
        "PK market_id  (source ID)",
        "market_name, country_iso3",
        "admin1, admin2  (NULL allowed)",
        "latitude, longitude  (NULL allowed)",
        "is_test  (false = source row)",
        "FK first_batch_id -> import_batch",
    ]),
    "import_rejection": (6, 42, 44, [
        "PK rejection_id",
        "FK batch_id -> import_batch",
        "source_file, line_number",
        "reason",
        "raw_row  (JSONB)",
    ]),
    # ---- column 2 ----
    "commodity": (64, 132, 44, [
        "PK commodity_id  (source ID)",
        "commodity_name  UQ",
        "category",
    ]),
    "price_series": (64, 102, 44, [
        "PK series_id",
        "FK commodity_id -> commodity",
        "unit, price_type, currency",
        "UQ (commodity_id, unit, price_type, currency)",
    ]),
    "price_observation": (64, 68, 44, [
        "PK observation_id",
        "FK series_id -> price_series",
        "FK market_id -> market",
        "obs_date, obs_month  (derived)",
        "price_flag, price, usd_price",
        "is_test  (false = source row)",
        "FK source_batch_id -> import_batch",
        "UQ (obs_date, market_id, series_id,",
        "       price_flag, is_test)",
    ]),
    # ---- column 3 ----
    "review_case": (126, 132, 44, [
        "PK case_id",
        "FK observation_id -> price_observation",
        "reason, priority  (normal | high)",
        "status  (open | resolved)",
        "opened_by, opened_at, resolved_at",
        "partial UQ: one open case per observation",
        "CHECK: open <=> resolved_at IS NULL",
    ]),
    "review_resolution": (126, 86, 44, [
        "PK resolution_id",
        "FK case_id -> review_case  UQ",
        "reviewer, decision",
        "   keep | follow_up | insufficient_evidence",
        "reason, resolved_at",
    ]),
    "resolution_audit": (126, 50, 44, [
        "PK audit_id",
        "FK case_id -> review_case",
        "FK resolution_id -> review_resolution",
        "reviewer, decision, resolved_at",
        "recorded_at, db_user  (session_user)",
        "written by trigger trg_review_resolution_audit",
    ]),
}


def box_height(lines: list[str]) -> float:
    return TITLE_H + len(lines) * LINE_H


def bottom(name: str) -> float:
    _, y_top, _, lines = TABLES[name]
    return y_top - box_height(lines)


def draw_table(ax, name: str) -> None:
    x, y_top, width, lines = TABLES[name]
    height = box_height(lines)
    ax.add_patch(Rectangle((x, y_top - height), width, height, facecolor=BODY_BG,
                           edgecolor=BORDER, linewidth=1.2, zorder=2))
    ax.add_patch(Rectangle((x, y_top - TITLE_H), width, TITLE_H, facecolor=TITLE_BG,
                           edgecolor=BORDER, linewidth=1.2, zorder=3))
    ax.text(x + width / 2, y_top - TITLE_H / 2, name, ha="center", va="center", color="white",
            fontsize=9.0, fontweight="bold", zorder=4, family="DejaVu Sans")
    for i, line in enumerate(lines):
        y = y_top - TITLE_H - (i + 0.62) * LINE_H
        color, weight = "#111111", "normal"
        if line.startswith("PK"):
            weight = "bold"
        elif line.startswith("FK") or line.startswith("partial UQ"):
            color = "#1f3864"
        elif line.startswith("CHECK") or line.startswith("written by") or line.startswith("UQ"):
            color = "#555555"
        ax.text(x + 1.3, y, line, ha="left", va="center", fontsize=FONT, color=color,
                fontweight=weight, zorder=4, family="DejaVu Sans")


def main() -> None:
    fig, ax = plt.subplots(figsize=(15.5, 11.8), dpi=150)
    ax.set_xlim(0, 176)
    ax.set_ylim(-14, 148)
    ax.axis("off")

    ax.text(3, 145.5,
            "Ethiopian Market Price Monitor - Entity Relationship Diagram "
            "(CS2030 Fall 2026, Section B Group 6)",
            fontsize=12.5, fontweight="bold", color="#1f3864", va="center")
    ax.text(3, 141.0,
            "PK = primary key, FK = foreign key, UQ = unique, CHECK = table constraint.   "
            "Edge labels: 1 = exactly one, 0..N = zero or more, 0..1 = zero or one, 1..N = one or more. "
            "Every FK is NOT NULL, so child rows have total participation; review_resolution exists only "
            "for a resolved case (partial on the parent).",
            fontsize=6.6, color="#333333", va="center")

    for name in TABLES:
        draw_table(ax, name)

    def line(points, color=EDGE, width=1.3):
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        ax.plot(xs, ys, color=color, linewidth=width, zorder=1, solid_capstyle="round")

    def card(x, y, text, dx=0.8, dy=0.9):
        ax.text(x + dx, y + dy, text, fontsize=7.0, color="#b02020", fontweight="bold",
                ha="left", va="bottom", zorder=5, family="DejaVu Sans")

    # commodity 1 -> 1..N price_series  (vertical at x = 86)
    line([(86, bottom("commodity")), (86, TABLES["price_series"][1])])
    card(86, (bottom("commodity") + TABLES["price_series"][1]) / 2, "1", dy=0.6)
    ax.text(86.8, (bottom("commodity") + TABLES["price_series"][1]) / 2 - 2.2, "1..N",
            fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # price_series 1 -> 0..N price_observation (vertical at x = 86)
    top_obs = TABLES["price_observation"][1]
    line([(86, bottom("price_series")), (86, top_obs)])
    card(86, (bottom("price_series") + top_obs) / 2, "1", dy=0.6)
    ax.text(86.8, (bottom("price_series") + top_obs) / 2 - 2.2, "0..N",
            fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # import_batch 1 -> 0..N market (vertical at x = 28)
    line([(28, bottom("import_batch")), (28, TABLES["market"][1])])
    card(28, (bottom("import_batch") + TABLES["market"][1]) / 2, "1", dy=0.4)
    ax.text(28.8, (bottom("import_batch") + TABLES["market"][1]) / 2 - 2.6, "0..N",
            fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # import_batch 1 -> 0..N price_observation (gap between column 1 and 2)
    line([(50, 112), (64, 52)])
    card(50.5, 113.5, "1")
    ax.text(60.0, 47.5, "0..N", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # market 1 -> 0..N price_observation
    line([(50, 74), (64, 34)])
    card(50.5, 75.5, "1")
    ax.text(60.0, 30.0, "0..N", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # import_batch 1 -> 0..N import_rejection (route on the far left)
    top_rej = TABLES["import_rejection"][1]
    line([(6, 104), (2.8, 104), (2.8, 30), (6, 30)])
    ax.text(3.2, 106.0, "1", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)
    ax.text(3.2, 32.5, "0..N", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # price_observation 1 -> 0..N review_case (gap between column 2 and 3)
    line([(108, 55), (126, 111)])
    ax.text(108.4, 56.5, "1", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)
    ax.text(122.0, 113.5, "0..N", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # review_case 1 -> 0..1 review_resolution (vertical at x = 148)
    line([(148, bottom("review_case")), (148, TABLES["review_resolution"][1])])
    mid = (bottom("review_case") + TABLES["review_resolution"][1]) / 2
    card(148, mid, "1", dy=0.4)
    ax.text(148.8, mid - 2.6, "0..1", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # review_resolution 1 -> 1 resolution_audit (vertical at x = 148)
    line([(148, bottom("review_resolution")), (148, TABLES["resolution_audit"][1])])
    mid = (bottom("review_resolution") + TABLES["resolution_audit"][1]) / 2
    card(148, mid, "1", dy=0.4)
    ax.text(148.8, mid - 2.6, "1", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5)

    # review_case 1 -> 0..N resolution_audit (route on the far right)
    line([(170, 112), (173.5, 112), (173.5, 30), (170, 30)])
    ax.text(171.2, 107.0, "1", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5, ha="left")
    ax.text(171.2, 26.0, "0..N", fontsize=7.0, color="#b02020", fontweight="bold", zorder=5, ha="left")

    # Relationship summary in the free space below price_observation
    summary = (
        "Relationships (parent -> child), all FKs NOT NULL:\n"
        "  import_batch 1 -> 0..N market (first_batch_id)\n"
        "  import_batch 1 -> 0..N price_observation (source_batch_id)\n"
        "  import_batch 1 -> 0..N import_rejection (batch_id)\n"
        "  commodity 1 -> 1..N price_series (commodity_id)\n"
        "  price_series 1 -> 0..N price_observation (series_id)\n"
        "  market 1 -> 0..N price_observation (market_id)\n"
        "  price_observation 1 -> 0..N review_case (one open case max)\n"
        "  review_case 1 -> 0..1 review_resolution (only if resolved)\n"
        "  review_case 1 -> 0..N resolution_audit (one per resolution)\n"
        "  review_resolution 1 -> 1 resolution_audit\n\n"
        "Views: v_observation_detail, v_report_price, v_review_case_status,\n"
        "v_review_queue, v_review_history; materialized view: mv_monthly_series_summary."
    )
    ax.text(4, -13, summary, fontsize=5.9, color="#222222", va="bottom", ha="left",
            family="DejaVu Sans", linespacing=1.35,
            bbox=dict(boxstyle="round,pad=0.55", facecolor="#f7f9fc", edgecolor="#bbbbbb", linewidth=0.8))

    plt.tight_layout()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"Saved {OUT}")


if __name__ == "__main__":
    main()
