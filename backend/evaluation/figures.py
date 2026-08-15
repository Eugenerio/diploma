"""Headless SVG exporters for Gantt, ResourceHistogram, and PERT probability
curve. Pure-Python string assembly — matches the frontend's monochrome style.
"""
from __future__ import annotations

from pathlib import Path

from core.models import ScheduleResult, StochasticResult


def _svg_open(w: int, h: int) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'style="background:#0a0a0a;font-family:monospace">')


def _svg_close() -> str:
    return "</svg>"


def export_gantt_svg(schedule: ScheduleResult, out_path: Path,
                      width: int = 800, row_h: int = 22) -> None:
    tasks = schedule.tasks
    pad_l = 140
    pad_r = 20
    pad_t = 20
    height = pad_t + len(tasks) * row_h + 30
    duration = max(schedule.project_duration, 1)
    inner_w = width - pad_l - pad_r
    cell_w = inner_w / duration

    parts = [_svg_open(width, height)]
    parts.append(f'<text x="16" y="14" fill="#888" font-size="10">§ Gantt — {schedule.project_duration}d, '
                  f'solver={schedule.solver}</text>')

    for i, t in enumerate(tasks):
        y = pad_t + i * row_h
        parts.append(f'<text x="12" y="{y + row_h/2 + 4}" fill="#ccc" font-size="11">{t.id}</text>')
        x = pad_l + t.early_start * cell_w
        bw = max(2, t.duration * cell_w - 2)
        fill = "#e88" if t.is_critical else "#666"
        parts.append(f'<rect x="{x:.1f}" y="{y+3}" width="{bw:.1f}" height="{row_h-8}" fill="{fill}"/>')

    # day ticks every 5
    for d in range(0, duration + 1, 5):
        x = pad_l + d * cell_w
        parts.append(f'<line x1="{x:.1f}" y1="{pad_t-2}" x2="{x:.1f}" '
                     f'y2="{height-20}" stroke="#222" stroke-width="0.5"/>')
        parts.append(f'<text x="{x:.1f}" y="{height-4}" fill="#666" '
                     f'font-size="9" text-anchor="middle">{d}</text>')

    parts.append(_svg_close())
    out_path.write_text("\n".join(parts))


def export_resource_histogram_svg(schedule: ScheduleResult,
                                   capacities: dict[str, int],
                                   out_path: Path,
                                   width: int = 720) -> None:
    resources = list(capacities.keys())
    row_h = 36
    pad_l = 90
    pad_r = 20
    pad_t = 20
    height = pad_t + len(resources) * row_h + 30
    duration = max(schedule.project_duration, 1)
    inner_w = width - pad_l - pad_r
    cell_w = inner_w / duration

    # Compute per-day demand
    demand: dict[str, list[int]] = {r: [0] * duration for r in resources}
    for t in schedule.tasks:
        if not t.resources:
            continue
        for rk, rv in t.resources.items():
            if rk not in demand:
                continue
            for d in range(t.early_start, min(t.early_finish, duration)):
                demand[rk][d] += int(rv)

    parts = [_svg_open(width, height)]
    parts.append('<text x="16" y="14" fill="#888" font-size="10">§ Resources — demand vs capacity</text>')

    for i, r in enumerate(resources):
        cap = capacities[r]
        y = pad_t + i * row_h
        parts.append(f'<text x="8" y="{y + row_h/2 + 4}" fill="#ccc" '
                     f'font-size="11">{r} ({cap})</text>')
        for d, v in enumerate(demand[r]):
            x = pad_l + d * cell_w
            util = v / cap if cap else 0
            if util == 0:
                fill = "#1a1a1a"
            elif util < 1:
                fill = "#555"
            elif util == 1:
                fill = "#bbb"
            else:
                fill = "#e88"
            parts.append(f'<rect x="{x:.1f}" y="{y+4}" '
                         f'width="{max(1, cell_w-1):.1f}" height="{row_h-10}" fill="{fill}"/>')

    parts.append(_svg_close())
    out_path.write_text("\n".join(parts))


def export_pert_curve_svg(stoch: StochasticResult, out_path: Path,
                           width: int = 600, height: int = 240) -> None:
    pad_l = 48
    pad_r = 20
    pad_t = 30
    pad_b = 30
    inner_w = width - pad_l - pad_r
    inner_h = height - pad_t - pad_b

    entries = sorted(stoch.p_by_day.items())
    if not entries:
        out_path.write_text(_svg_open(width, 80) +
                             '<text x="12" y="40" fill="#888" font-size="11">No probability data.</text>' +
                             _svg_close())
        return

    min_day = entries[0][0]
    max_day = entries[-1][0]
    span = max(1, max_day - min_day)

    def x_for(d: int) -> float:
        return pad_l + (d - min_day) / span * inner_w

    def y_for(p: float) -> float:
        return pad_t + (1 - p) * inner_h

    parts = [_svg_open(width, height)]
    parts.append(f'<text x="16" y="14" fill="#888" font-size="10">§ PERT — finish-date distribution '
                 f'(μ {stoch.expected_project_duration:.1f}, σ {stoch.std_dev:.2f})</text>')
    # axes
    parts.append(f'<line x1="{pad_l}" y1="{height-pad_b}" x2="{width-pad_r}" y2="{height-pad_b}" stroke="#444"/>')
    parts.append(f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{height-pad_b}" stroke="#444"/>')
    # CDF path
    pts = " ".join(f"{'M' if i == 0 else 'L'}{x_for(d):.1f},{y_for(p):.1f}"
                   for i, (d, p) in enumerate(entries))
    parts.append(f'<path d="{pts}" fill="none" stroke="#ddd" stroke-width="1.5"/>')
    # expected vline
    ex = stoch.expected_project_duration
    parts.append(f'<line x1="{x_for(int(round(ex))):.1f}" y1="{pad_t}" '
                 f'x2="{x_for(int(round(ex))):.1f}" y2="{height-pad_b}" '
                 f'stroke="#888" stroke-dasharray="3 3"/>')
    # labels
    parts.append(f'<text x="{pad_l}" y="{height-8}" fill="#666" font-size="9">day {min_day}</text>')
    parts.append(f'<text x="{width-pad_r-40}" y="{height-8}" fill="#666" font-size="9">day {max_day}</text>')
    parts.append(f'<text x="4" y="{pad_t+6}" fill="#666" font-size="9">1.0</text>')
    parts.append(f'<text x="4" y="{height-pad_b}" fill="#666" font-size="9">0.0</text>')
    parts.append(_svg_close())
    out_path.write_text("\n".join(parts))
