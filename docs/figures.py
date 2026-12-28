"""Draw the figures in the documentation, with traces itself.

    poetry run python docs/figures.py

writes the PNG files to docs/_static/img/.
"""

from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402

from traces import UNKNOWN, TimeSeries  # noqa: E402

OUT = Path(__file__).parent / "_static" / "img"
SURFACE = "#ffffff"
TEXT = "#191919"
MUTED = "#666666"
GRID = "#e5e5e5"
UNKNOWN_FILL = "#9c9c9c"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"

plt.rcParams.update(
    {
        "font.size": 10,
        "axes.edgecolor": MUTED,
        "axes.labelcolor": TEXT,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "figure.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "savefig.dpi": 150,
    }
)


def number(value):
    return int(value) if isinstance(value, bool) else value


def draw(ax, ts, start, end, color, label=None, dots=True):
    """The step function from start to end: a line where the value is
    known, a hatched band where it's UNKNOWN, and a dot for each
    measurement.
    """
    previous = None
    for t0, t1, value in ts.iterperiods(start, end):
        if value is UNKNOWN:
            ax.axvspan(
                t0,
                t1,
                facecolor="none",
                edgecolor=UNKNOWN_FILL,
                hatch="///",
                linewidth=0,
            )
            previous = None
            continue
        y = number(value)
        ax.plot(
            [t0, t1], [y, y], color=color, linewidth=2, solid_capstyle="butt"
        )
        if previous is not None:
            ax.plot(
                [t0, t0], [previous, y], color=color, linewidth=1, alpha=0.5
            )
        previous = y
    if dots:
        for t, value in ts:
            if start <= t <= end:
                y = 0 if value is UNKNOWN else number(value)
                marker = "X" if value is UNKNOWN else "o"
                ax.plot(
                    t,
                    y,
                    marker,
                    markersize=8,
                    color=UNKNOWN_FILL if value is UNKNOWN else color,
                    markeredgecolor=SURFACE,
                    markeredgewidth=2,
                    zorder=3,
                )
    if label:
        ax.set_ylabel(label, rotation=0, ha="right", va="center")
    ax.set_xlim(start, end)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def note(ax, x, y, text, **kwargs):
    box = {
        "boxstyle": "round,pad=0.2",
        "facecolor": SURFACE,
        "edgecolor": "none",
    }
    ax.annotate(text, (x, y), color=TEXT, fontsize=9, bbox=box, **kwargs)


def step_function():
    """A series is its measurements and the step function they make."""
    measurements = {2: 3, 4: 5, 6: UNKNOWN, 8: 4}
    fig, axes = plt.subplots(2, 1, figsize=(7, 4.2), sharex=True)
    for ax, default in zip(axes, (UNKNOWN, 1), strict=True):
        ts = TimeSeries(measurements, default=default)
        draw(ax, ts, 0, 11, BLUE)
        ax.set_ylim(-0.5, 6.5)
        ax.set_title(
            repr(ts), loc="left", fontsize=9, color=TEXT, family="monospace"
        )
    note(
        axes[0],
        0.1,
        0.1,
        "default is UNKNOWN:\nnot known before\nthe first measurement",
    )
    note(axes[0], 6.1, 5.2, "UNKNOWN\nfrom 6 to 8")
    note(axes[0], 8.4, 4.4, "the last value\nholds from then on")
    note(axes[1], 0.2, 1.4, "default=1")
    axes[1].set_xlabel("time")
    fig.tight_layout()
    fig.savefig(OUT / "step_function.png")
    plt.close(fig)


def compact():
    """Two records of the same function."""
    a = TimeSeries({0: 1, 3: 1, 5: 3, 7: 3, 9: 2}, default=0)
    b = TimeSeries(a.items(), default=0)
    b.compact()
    fig, axes = plt.subplots(2, 1, figsize=(7, 3.4), sharex=True)
    for ax, ts in zip(axes, (a, b), strict=True):
        draw(ax, ts, -1, 11, BLUE)
        ax.set_ylim(-0.5, 5.5)
        ax.set_title(
            repr(ts), loc="left", fontsize=9, color=TEXT, family="monospace"
        )
    note(
        axes[1],
        1.0,
        4.0,
        "a == b is False: different measurements\n"
        "a.equals(b) is True: the same value at all times",
    )
    axes[1].set_xlabel("time")
    fig.tight_layout()
    fig.savefig(OUT / "compact.png")
    plt.close(fig)


def time_by_time():
    """Operators work at each time, and keep every time of both."""
    a = TimeSeries({0: 1, 4: 3, 7: 2})
    b = TimeSeries({2: 2, 6: UNKNOWN, 8: 1}, default=0)
    rows = [
        ("a", a, BLUE),
        ("b", b, ORANGE),
        ("a + b", a + b, AQUA),
        ("a > b", a > b, AQUA),
    ]
    fig, axes = plt.subplots(len(rows), 1, figsize=(7, 5.6), sharex=True)
    for ax, (name, ts, color) in zip(axes, rows, strict=True):
        draw(ax, ts, -1, 10, color, label=name)
    for ax in axes[:3]:
        ax.set_ylim(-0.5, 5.5)
    axes[3].set_ylim(-0.3, 1.3)
    axes[3].set_yticks([0, 1], ["False", "True"])
    note(axes[2], 6.1, 4.0, "UNKNOWN + 3\nis UNKNOWN")
    note(axes[2], -0.9, 3.2, "UNKNOWN + 0")
    axes[-1].set_xlabel("time: a measurement wherever a or b has one")
    fig.tight_layout()
    fig.savefig(OUT / "time_by_time.png")
    plt.close(fig)


def reduction():
    """A reduction is over a range of time, and UNKNOWN time is a choice."""
    ts = TimeSeries({1: 2, 3: 4, 6: UNKNOWN, 7: 1})
    fig, ax = plt.subplots(figsize=(7, 2.8))
    ax.axvspan(0, 10, color=BLUE, alpha=0.06, linewidth=0)
    draw(ax, ts, -1, 11, BLUE)
    excluded = ts.mean(0, 10, unknown="exclude")
    ax.plot([0, 10], [excluded, excluded], "--", color=ORANGE, linewidth=1.5)
    note(ax, 0.1, 4.6, "ts.mean(0, 10) raises: UNKNOWN from 0 to 1 and 6 to 7")
    note(
        ax,
        7.2,
        excluded + 0.25,
        f'unknown="exclude": {excluded:.3g}',
    )
    ax.set_ylim(-0.5, 5.5)
    ax.set_xlabel("time; the shaded range is start=0 to end=10")
    fig.tight_layout()
    fig.savefig(OUT / "reduction.png")
    plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    step_function()
    compact()
    time_by_time()
    reduction()
