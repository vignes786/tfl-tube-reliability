"""Static charts for the README, from docs/data/history.json."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BLUE, ORANGE = "#257de0", "#f47230"
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.edgecolor": AXIS, "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.axisbelow": True, "figure.dpi": 150, "savefig.bbox": "tight",
})
SOURCE = "Source: TfL LU Performance Data Almanac (London Datastore, OGL v2.0)."


def title(ax, t, sub):
    ax.set_title(t, loc="left", fontsize=13, fontweight="bold", pad=24)
    ax.text(0, 1.02, sub, transform=ax.transAxes, color=INK2, fontsize=9.5, va="bottom")


def network_trend(h, out):
    fig, ax = plt.subplots(figsize=(8, 4.2))
    yrs, v = h["years"], h["network_annual_lch_m"]
    x = range(len(yrs))
    ax.plot(x, v, color=BLUE, lw=2, solid_capstyle="round")
    ax.scatter(x, v, s=22, color=BLUE, zorder=3, edgecolor="white", linewidth=1.5)
    hd = h["headline"]
    for lab in (hd["first_year"], hd["lowest_year"], hd["last_year"]):
        i = yrs.index(lab)
        ax.annotate(f"{v[i]:.1f}m", (i, v[i]), xytext=(0, 9), textcoords="offset points", ha="center",
                    fontsize=9.5, fontweight="bold")
    ax.set_xticks(list(x)[::3], yrs[::3])
    ax.set_ylim(0, max(v) * 1.15)
    i = yrs.index("2005/06")
    ax.annotate("2005/06: July 2005\nbombings", (i, v[i]), xytext=(12, -4), textcoords="offset points",
                fontsize=8.5, color=INK2, va="top")
    ax.set_ylabel("Lost customer hours (millions)")
    title(ax, "Lost customer hours on the Tube, by financial year",
          f"All lines. Roughly halved by 2012/13, then stayed between {min(v[9:]):.0f}m and "
          f"{max(v[9:]):.0f}m a year.")
    fig.text(0.01, -0.02, SOURCE, color=INK2, fontsize=8)
    fig.savefig(out)
    plt.close(fig)


def lines_ranked(h, out):
    rows = h["lines_recent"]
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 4.4), sharey=False)
    specs = [("lch_m_per_year", "Lost customer hours per year (m)", "{:.1f}"),
             ("lch_per_1000_train_km", "Lost customer hours per 1,000 train-km", "{:.0f}")]
    for ax, (key, label, fmt) in zip(axes, specs):
        r = sorted(rows, key=lambda d: d[key])
        names = [d["line"] for d in r]
        vals = [d[key] for d in r]
        ax.barh(names, vals, height=0.6, color=BLUE)
        for i, val in enumerate(vals):
            ax.text(val, i, " " + fmt.format(val), va="center", fontsize=8.5, color=INK)
        ax.set_xlim(0, max(vals) * 1.18)
        ax.grid(axis="y", visible=False)
        ax.set_title(label, loc="left", fontsize=10, color=INK)
        ax.tick_params(axis="y", length=0)
    fig.suptitle("Which lines lose passengers the most time? (2014/15 to 2018/19)",
                 x=0.01, ha="left", fontsize=13, fontweight="bold")
    fig.text(0.01, 0.9, "Left: total. Right: per train-kilometre run, which allows for line size.",
             color=INK2, fontsize=9.5)
    fig.text(0.01, -0.03, SOURCE + " Circle and Hammersmith & City are reported together.",
             color=INK2, fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, 0.88))
    fig.savefig(out)
    plt.close(fig)


def causes_dumbbell(h, out):
    early, recent = h["network_causes_early_m_per_year"], h["network_causes_recent_m_per_year"]
    causes = sorted(recent, key=lambda c: recent[c])
    fig, ax = plt.subplots(figsize=(8, 4.6))
    for i, c in enumerate(causes):
        a, b = early.get(c, 0), recent[c]
        ax.plot([a, b], [i, i], color=AXIS, lw=2, zorder=1)
    ax.scatter([early.get(c, 0) for c in causes], range(len(causes)), s=60, color=ORANGE, zorder=2,
               edgecolor="white", linewidth=1.5, label=h["early_window"])
    ax.scatter([recent[c] for c in causes], range(len(causes)), s=60, color=BLUE, zorder=3,
               edgecolor="white", linewidth=1.5, label=h["recent_window"])
    ax.set_yticks(range(len(causes)), causes)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Lost customer hours per year (millions)")
    ax.legend(loc="lower right", frameon=False)
    title(ax, "What causes the lost time, then and now",
          "All lines, average per year: first five years of data vs last five years.")
    fig.text(0.01, -0.03, SOURCE + " TfL's 22 cause codes grouped into 11.", color=INK2, fontsize=8)
    fig.savefig(out)
    plt.close(fig)


def main():
    h = json.loads(Path("docs/data/history.json").read_text())
    out = Path("reports/figures")
    out.mkdir(parents=True, exist_ok=True)
    network_trend(h, out / "01_network_lch_trend.png")
    lines_ranked(h, out / "02_lines_ranked.png")
    causes_dumbbell(h, out / "03_causes_then_and_now.png")
    print(f"figures -> {out}")


if __name__ == "__main__":
    main()
