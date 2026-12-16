"""Pure-Python SVG chart generation (no external plotting service or libraries)."""

from __future__ import annotations

import math
from html import escape

from lastgang.analyze import AnnualPriceAnalysis, percentile

PALETTE = [
    "#1d4ed8",  # blue
    "#0f766e",  # teal
    "#d97706",  # amber
    "#dc2626",  # red
    "#7c3aed",  # violet
    "#475569",  # slate
    "#059669",  # emerald
    "#be185d",  # pink
]

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _nice_step(span: float, target_ticks: int = 6) -> float:
    if span <= 0:
        return 10.0
    raw = span / target_ticks
    mag = 10 ** math.floor(math.log10(raw))
    for mult in (1.0, 2.0, 2.5, 5.0, 10.0):
        if raw <= mult * mag:
            return mult * mag
    return 10.0 * mag


def render_price_duration_curve_svg(
    series_by_label: dict[str, list[float]],
    title: str = "Day-Ahead Price Duration Curve (DE-LU)",
    width: int = 920,
    height: int = 480,
) -> str:
    """Render a standalone SVG price duration curve (sorted descending vs % of hours)."""
    if not series_by_label:
        raise ValueError("series_by_label must not be empty")

    margin_l, margin_r, margin_t, margin_b = 76, 150, 62, 58
    plot_w = width - margin_l - margin_r
    plot_h = height - margin_t - margin_b

    all_sorted: list[float] = []
    curves: list[tuple[str, list[float]]] = []
    for label, vals in series_by_label.items():
        if not vals:
            continue
        desc = sorted(vals, reverse=True)
        curves.append((label, desc))
        all_sorted.extend(desc)

    all_sorted.sort()
    raw_min, raw_max = all_sorted[0], all_sorted[-1]
    # Clip visual y-range to [P0.5, P99.5] while always showing 0 and 100 EUR/MWh.
    p_lo = min(0.0, percentile(all_sorted, 0.005))
    p_hi = max(120.0, percentile(all_sorted, 0.995))
    step = _nice_step(p_hi - p_lo, 6)
    y_min = math.floor(p_lo / step) * step
    y_max = math.ceil(p_hi / step) * step

    def sx(frac: float) -> float:
        return margin_l + frac * plot_w

    def sy(val: float) -> float:
        clamped = max(y_min, min(y_max, val))
        return margin_t + (y_max - clamped) / (y_max - y_min) * plot_h

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{escape(title)}">',
        f"<title>{escape(title)}</title>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<style>'
        'text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;fill:#1e293b}'
        '.title{font-size:17px;font-weight:700}'
        '.sub{font-size:11.5px;fill:#475569}'
        '.axis{font-size:11px;fill:#475569}'
        '.legend{font-size:11.5px;fill:#1e293b}'
        '</style>',
        f'<text x="{margin_l}" y="28" class="title">{escape(title)}</text>',
        f'<text x="{margin_l}" y="46" class="sub">'
        f'Sorted hourly prices (clipped to [{y_min:.0f}, {y_max:.0f}] EUR/MWh; full range [{raw_min:.1f}, {raw_max:.1f}])'
        '</text>',
    ]

    # Horizontal grid + y ticks
    y_val = y_min
    while y_val <= y_max + 1e-6:
        yy = sy(y_val)
        parts.append(
            f'<line x1="{margin_l}" y1="{yy:.1f}" x2="{margin_l + plot_w}" y2="{yy:.1f}" '
            f'stroke="#e2e8f0" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{margin_l - 8}" y="{yy + 4:.1f}" text-anchor="end" class="axis">{y_val:.0f}</text>'
        )
        y_val += step

    # Vertical grid + x ticks (0%, 20%, ..., 100%)
    for pct in range(0, 101, 20):
        xx = sx(pct / 100.0)
        parts.append(
            f'<line x1="{xx:.1f}" y1="{margin_t}" x2="{xx:.1f}" y2="{margin_t + plot_h}" '
            f'stroke="#f1f5f9" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{xx:.1f}" y="{margin_t + plot_h + 18}" text-anchor="middle" class="axis">{pct}%</text>'
        )

    # Reference lines: 0 EUR/MWh and 100 EUR/MWh
    for ref_val, color, label in [(0.0, "#dc2626", "0 EUR/MWh"), (100.0, "#d97706", "100 EUR/MWh")]:
        if y_min <= ref_val <= y_max:
            yy = sy(ref_val)
            parts.append(
                f'<line x1="{margin_l}" y1="{yy:.1f}" x2="{margin_l + plot_w}" y2="{yy:.1f}" '
                f'stroke="{color}" stroke-width="1.2" stroke-dasharray="5,4"/>'
            )
            parts.append(
                f'<text x="{margin_l + plot_w - 4}" y="{yy - 4:.1f}" text-anchor="end" '
                f'style="font-size:10px;fill:{color}">{label}</text>'
            )

    # Plot border
    parts.append(
        f'<rect x="{margin_l}" y="{margin_t}" width="{plot_w}" height="{plot_h}" '
        f'fill="none" stroke="#94a3b8" stroke-width="1"/>'
    )

    # Curves (downsampled to 220 points each)
    samples = 220
    for idx, (label, desc) in enumerate(curves):
        color = PALETTE[idx % len(PALETTE)]
        n = len(desc)
        pts: list[str] = []
        if n <= samples:
            indices = list(range(n))
        else:
            indices = [round(i * (n - 1) / (samples - 1)) for i in range(samples)]
        for i in indices:
            frac = i / max(1, n - 1)
            pts.append(f"{sx(frac):.1f},{sy(desc[i]):.1f}")
        parts.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{" ".join(pts)}"/>'
        )
        # Legend entry
        ly = margin_t + 16 + idx * 20
        lx = margin_l + plot_w + 16
        parts.append(f'<line x1="{lx}" y1="{ly - 4}" x2="{lx + 20}" y2="{ly - 4}" stroke="{color}" stroke-width="2.5"/>')
        parts.append(f'<text x="{lx + 26}" y="{ly}" class="legend">{escape(label)}</text>')

    # Axis titles
    parts.append(
        f'<text x="{margin_l + plot_w / 2:.1f}" y="{height - 14}" text-anchor="middle" class="axis">'
        'Share of hours in period (sorted descending)</text>'
    )
    parts.append(
        f'<text x="18" y="{margin_t + plot_h / 2:.1f}" text-anchor="middle" class="axis" '
        f'transform="rotate(-90 18 {margin_t + plot_h / 2:.1f})">Price (EUR/MWh)</text>'
    )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def render_monthly_negative_hours_svg(
    analyses: list[AnnualPriceAnalysis],
    title: str = "Monthly Negative-Price Hours (DE-LU)",
    width: int = 920,
    height: int = 440,
    max_years: int = 5,
) -> str:
    """Render a standalone grouped bar SVG chart of monthly negative-price hours."""
    if not analyses:
        raise ValueError("analyses must not be empty")

    shown = sorted(analyses, key=lambda a: a.year)[-max_years:]
    margin_l, margin_r, margin_t, margin_b = 68, 120, 62, 54
    plot_w = width - margin_l - margin_r
    plot_h = height - margin_t - margin_b

    grid_data: dict[int, dict[int, float]] = {}
    max_val = 0.0
    for a in shown:
        m_map = {m.month: m.negative_hours for m in a.monthly}
        grid_data[a.year] = m_map
        for v in m_map.values():
            if v > max_val:
                max_val = v

    step = _nice_step(max(max_val, 10.0), 5)
    y_max = max(step, math.ceil(max_val / step) * step)

    def sy(val: float) -> float:
        return margin_t + (y_max - val) / y_max * plot_h

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{escape(title)}">',
        f"<title>{escape(title)}</title>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<style>'
        'text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;fill:#1e293b}'
        '.title{font-size:17px;font-weight:700}'
        '.sub{font-size:11.5px;fill:#475569}'
        '.axis{font-size:11px;fill:#475569}'
        '.legend{font-size:11.5px;fill:#1e293b}'
        '</style>',
        f'<text x="{margin_l}" y="28" class="title">{escape(title)}</text>',
        f'<text x="{margin_l}" y="46" class="sub">'
        f'Hours with day-ahead price &lt; 0 EUR/MWh by month ({shown[0].year}-{shown[-1].year})'
        '</text>',
    ]

    # Y gridlines
    y_val = 0.0
    while y_val <= y_max + 1e-6:
        yy = sy(y_val)
        parts.append(
            f'<line x1="{margin_l}" y1="{yy:.1f}" x2="{margin_l + plot_w}" y2="{yy:.1f}" '
            f'stroke="#e2e8f0" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{margin_l - 8}" y="{yy + 4:.1f}" text-anchor="end" class="axis">{y_val:.0f}</text>'
        )
        y_val += step

    # Bars
    n_years = len(shown)
    group_w = plot_w / 12.0
    inner_pad = group_w * 0.14
    bar_w = (group_w - 2 * inner_pad) / max(1, n_years)

    for m_idx in range(12):
        month = m_idx + 1
        gx = margin_l + m_idx * group_w
        parts.append(
            f'<text x="{gx + group_w / 2:.1f}" y="{margin_t + plot_h + 18}" '
            f'text-anchor="middle" class="axis">{MONTH_LABELS[m_idx]}</text>'
        )
        for y_idx, a in enumerate(shown):
            val = grid_data[a.year].get(month, 0.0)
            if val <= 0:
                continue
            bx = gx + inner_pad + y_idx * bar_w
            by = sy(val)
            bh = (margin_t + plot_h) - by
            color = PALETTE[y_idx % len(PALETTE)]
            parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{max(1.0, bar_w - 1.2):.1f}" '
                f'height="{bh:.1f}" fill="{color}" rx="1.5"/>'
            )

    # Border
    parts.append(
        f'<rect x="{margin_l}" y="{margin_t}" width="{plot_w}" height="{plot_h}" '
        f'fill="none" stroke="#94a3b8" stroke-width="1"/>'
    )

    # Legend
    for y_idx, a in enumerate(shown):
        color = PALETTE[y_idx % len(PALETTE)]
        lx = margin_l + plot_w + 16
        ly = margin_t + 16 + y_idx * 22
        parts.append(f'<rect x="{lx}" y="{ly - 10}" width="12" height="12" fill="{color}" rx="2"/>')
        parts.append(f'<text x="{lx + 18}" y="{ly}" class="legend">{a.year}</text>')

    parts.append(
        f'<text x="18" y="{margin_t + plot_h / 2:.1f}" text-anchor="middle" class="axis" '
        f'transform="rotate(-90 18 {margin_t + plot_h / 2:.1f})">Negative-price hours</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"
