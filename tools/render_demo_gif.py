# SPDX-License-Identifier: Apache-2.0
"""Render an animated GIF demo from real v3.1-final RTL simulation data.

Uses tools.case_study_spi_flash.run_case_study() (real frozen RTL simulation via
IcarusSimTransport — NOT synthetic data and NOT measured physical silicon) to
generate assets/timing_explorer_demo.gif showing:
  - Left panel: animated SPI Mode-0 waveforms + SCLK low-phase stretch +
    moving sample cursor across the 37 +/- 9 ns jitter band.
  - Right panel: point-by-point empirical 640-trial hardware BER bathtub curve
    (95% Wilson CI) vs closed-form CDF, first raw (sync_mask=0x00) and then with
    per-pin 2-FF MISO synchronization (sync_mask=0x08, +2-cycle shift).

matplotlib, numpy, and Pillow are imported lazily inside render_demo_gif() so
this module stays importable in stdlib-only CI environments.
"""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def _status_color(pass_rate: float) -> str:
    if pass_rate >= 1.0:
        return "#2ca02c"
    if pass_rate >= 0.2:
        return "#d97706"
    return "#d62728"


def _status_label(pass_rate: float) -> str:
    if pass_rate >= 1.0:
        return "PASS"
    if pass_rate > 0.0:
        return "TRANS"
    return "FAIL"


def _draw_waveforms(
    ax: Any,
    np: Any,
    *,
    low_cycles: int,
    sync_on: bool,
    passes: int,
    repeats: int,
    pass_rate: float,
    center_ns: int,
    jitter_ns: int,
    sim_clk_ns: float,
) -> None:
    ax.clear()
    ax.set_xlim(-0.7, 11.7)
    ax.set_ylim(-0.08, 4.78)
    ax.set_xticks(list(range(0, 12, 2)))
    ax.set_xlabel("Time from SCLK falling edge (cycles @ 10 ns/cyc sim)", fontsize=8.5)
    ax.set_yticks([0.95, 1.95, 2.95, 3.95])
    miso_lbl = "MISO*" if sync_on else "MISO"
    ax.set_yticklabels([miso_lbl, "MOSI", "SCLK", "CS#"], fontsize=8.5, fontweight="bold")
    ax.grid(True, axis="x", linestyle=":", alpha=0.35, color="#888888")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.set_title("A. SPI Mode-0 Bus & Sample Cursor", fontsize=9.8, fontweight="bold", pad=6)

    # Jitter band in cycles (raw: 2.8..4.6; 2-FF sync adds +2.0 effective cycles)
    shift = 2.0 if sync_on else 0.0
    j_lo = (center_ns - jitter_ns) / sim_clk_ns + shift
    j_hi = (center_ns + jitter_ns) / sim_clk_ns + shift

    # Shaded regions spanning MISO row up to full cursor context
    ax.axvspan(j_lo, j_hi, ymin=0.14, ymax=0.92, color="#f59e0b", alpha=0.20, zorder=0)
    ax.axvspan(j_hi, 11.7, ymin=0.14, ymax=0.92, color="#22c55e", alpha=0.10, zorder=0)

    # CS# (active low, falls before t=0)
    ax.step([-0.7, -0.35, 11.7], [4.20, 3.70, 3.70], where="post", color="#334155", linewidth=1.8)

    # SCLK (falls at t=0, rises at t=low_cycles)
    ax.step(
        [-0.7, 0.0, float(low_cycles), 11.7],
        [3.20, 2.70, 3.20, 3.20],
        where="post",
        color="#0f766e",
        linewidth=1.9,
    )

    # MOSI (launches new bit at t=0)
    ax.step(
        [-0.7, 0.0, 11.7],
        [1.70, 2.20, 2.20],
        where="post",
        color="#475569",
        linewidth=1.8,
    )

    # MISO (pre-transition low, amber uncertainty envelope, post-transition settled valid high)
    ax.plot([-0.7, j_lo], [0.70, 0.70], color="#1d4ed8", linewidth=1.9)
    ax.plot([j_hi, 11.7], [1.20, 1.20], color="#1d4ed8", linewidth=1.9)
    for t_edge in np.linspace(j_lo, j_hi, 5):
        ax.plot([j_lo, t_edge, t_edge, j_hi], [0.70, 0.70, 1.20, 1.20], color="#1d4ed8", alpha=0.35, linewidth=1.0)
    ax.text(
        (j_lo + j_hi) / 2.0,
        1.39,
        f"{center_ns}±{jitter_ns} ns\n(+2 cyc)" if sync_on else f"{center_ns}±{jitter_ns} ns\njitter",
        ha="center",
        va="bottom",
        fontsize=6.5,
        color="#92400e",
        fontweight="bold",
        zorder=6,
        bbox={"boxstyle": "round,pad=0.14", "fc": "#fef3c7", "ec": "none", "alpha": 0.90},
    )
    if sync_on:
        ax.text(
            -0.45,
            0.55,
            "*MISO after 2-FF sync (+2 cyc)",
            fontsize=6.3,
            color="#9a3412",
            va="top",
        )

    # Active sample cursor
    scolor = _status_color(pass_rate)
    ax.axvline(low_cycles, ymin=0.14, ymax=0.93, color=scolor, linewidth=2.2, linestyle="--", zorder=4)
    ax.scatter([low_cycles], [0.95], s=55, color=scolor, edgecolor="#111111", linewidth=0.8, zorder=5)

    # Status badge centered along bottom margin inside axis
    mode_lbl = "2-FF sync (0x08)" if sync_on else "Raw bypass (0x00)"
    badge = f"{mode_lbl}  |  low_cyc={low_cycles}  |  {passes}/{repeats} ({pass_rate*100:.0f}%) [{_status_label(pass_rate)}]"
    ax.text(
        0.50,
        0.045,
        badge,
        transform=ax.transAxes,
        ha="center",
        va="center",
        fontsize=7.2,
        fontweight="bold",
        color="#ffffff",
        bbox={"boxstyle": "round,pad=0.27", "fc": scolor, "ec": "#1e293b", "lw": 0.7},
    )


def _draw_ber_panel(
    ax: Any,
    np: Any,
    data: Dict[str, Any],
    *,
    raw_count: int,
    sync_count: int,
    active_mode: str,
    active_idx: Optional[int],
    show_shift_arrow: bool,
    show_raw_callout: bool,
) -> None:
    ax.clear()
    raw = data["noisy_raw"]
    syn = data["noisy_sync2ff"]
    bx = np.array([p["param"] + 2 for p in raw["points"]])
    ry = np.array([p["pass_rate"] for p in raw["points"]])
    rlo = ry - np.array([p["wilson_95_ci"][0] for p in raw["points"]])
    rhi = np.array([p["wilson_95_ci"][1] for p in raw["points"]]) - ry
    rt = np.array(raw["theory_pass_rate"])

    sy = np.array([p["pass_rate"] for p in syn["points"]])
    slo = sy - np.array([p["wilson_95_ci"][0] for p in syn["points"]])
    shi = np.array([p["wilson_95_ci"][1] for p in syn["points"]]) - sy
    st = np.array(syn["theory_pass_rate"])

    ax.set_xlim(1.4, 11.6)
    ax.set_ylim(-0.07, 1.19)
    ax.set_xticks(bx)
    ax.set_xlabel("SPI SCLK Low Phase (cycles @ 10 ns/cyc sim)", fontsize=8.5)
    ax.set_ylabel("Exact-Byte Pass Rate (95% Wilson CI)", fontsize=8.5)
    ax.grid(True, alpha=0.30, color="#888888")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.set_title(
        f"B. {raw['total_trials']}-Trial BER Bathtub ({raw['uart_frames']} UART frames)",
        fontsize=9.8,
        fontweight="bold",
        pad=6,
    )

    if raw_count > 0:
        ax.plot(bx[:raw_count], rt[:raw_count], ":", color="#1f77b4", linewidth=1.4, label="Analytic CDF (raw)")
        ax.errorbar(
            bx[:raw_count],
            ry[:raw_count],
            yerr=[rlo[:raw_count], rhi[:raw_count]],
            fmt="o-",
            color="#1f77b4",
            capsize=2.5,
            markersize=4.5,
            linewidth=1.7,
            label="HW BER raw (0x00, n=64)",
        )

    if sync_count > 0:
        ax.plot(bx[:sync_count], st[:sync_count], ":", color="#ea580c", linewidth=1.4, label="Analytic CDF (+2 cyc)")
        ax.errorbar(
            bx[:sync_count],
            sy[:sync_count],
            yerr=[slo[:sync_count], shi[:sync_count]],
            fmt="s-",
            color="#ea580c",
            capsize=2.5,
            markersize=4.3,
            linewidth=1.7,
            label="HW BER 2-FF sync (0x08)",
        )

    # Highlight active point being swept
    if active_idx is not None:
        if active_mode == "raw" and active_idx < raw_count:
            ax.scatter(
                [bx[active_idx]],
                [ry[active_idx]],
                s=95,
                facecolors="none",
                edgecolors=_status_color(float(ry[active_idx])),
                linewidths=2.0,
                zorder=6,
            )
        elif active_mode == "sync" and active_idx < sync_count:
            ax.scatter(
                [bx[active_idx]],
                [sy[active_idx]],
                s=95,
                facecolors="none",
                edgecolors=_status_color(float(sy[active_idx])),
                linewidths=2.0,
                zorder=6,
            )

    if show_raw_callout:
        raw_100 = raw["first_100pct_param"] + 2
        ax.annotate(
            f"100% @ {raw_100} cyc\n{raw['uart_frames']} vs {raw['host_polled_equiv_frames']:,} frames\n({raw['frame_reduction']:.0f}x fewer)",
            xy=(raw_100, 1.0),
            xytext=(7.9, 0.56),
            arrowprops={"arrowstyle": "->", "color": "#1e3a8a", "lw": 1.1},
            fontsize=7.2,
            ha="center",
            bbox={"boxstyle": "round,pad=0.28", "fc": "#eff6ff", "ec": "#1f77b4", "lw": 0.8},
        )

    if show_shift_arrow:
        x0 = raw["first_100pct_param"] + 2
        x1 = syn["first_100pct_param"] + 2
        shift_cyc = data["sync_shift_cycles"]
        ax.annotate(
            "",
            xy=(x1, 1.055),
            xytext=(x0, 1.055),
            arrowprops={"arrowstyle": "<->", "color": "#9a3412", "lw": 1.8},
        )
        ax.text(
            (x0 + x1) / 2.0,
            1.092,
            f"+{shift_cyc} cyc 2-FF sync shift",
            ha="center",
            va="bottom",
            fontsize=7.6,
            fontweight="bold",
            color="#9a3412",
        )
        ax.text(
            8.95,
            0.60,
            f"{raw['uart_frames']} vs {raw['host_polled_equiv_frames']:,} UART frames\n({raw['frame_reduction']:.0f}x fewer than host-polled)",
            ha="center",
            va="center",
            fontsize=6.7,
            fontweight="bold",
            color="#1e3a8a",
            bbox={"boxstyle": "round,pad=0.25", "fc": "#eff6ff", "ec": "#60a5fa", "lw": 0.75},
        )

    ax.legend(loc="lower right", frameon=True, fontsize=6.7, framealpha=0.92)


def render_demo_gif(
    data: Dict[str, Any],
    out_path: Path,
    preview_frame: Optional[Path] = None,
) -> Dict[str, Any]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from PIL import Image

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8.5})

    raw_pts = data["noisy_raw"]["points"]
    syn_pts = data["noisy_sync2ff"]["points"]
    n_pts = len(raw_pts)
    center_ns = data["noisy_raw"]["center_ns"]
    jitter_ns = data["noisy_raw"]["jitter_ns"]
    sim_clk_ns = data["sim_clk_ns"]

    fig, (ax0, ax1) = plt.subplots(
        1, 2, figsize=(8.8, 3.9), dpi=100, gridspec_kw={"width_ratios": [1.02, 1.08]}
    )
    fig.patch.set_facecolor("#ffffff")
    fig.suptitle(
        "Timing Boundary Explorer (v3.1-final RTL Sim) — Autonomous 640-Trial BER Discovery",
        fontsize=10.6,
        fontweight="bold",
        y=0.965,
        color="#0f172a",
    )
    fig.text(
        0.5,
        0.018,
        "Data: frozen v3.1-final RTL simulation (tools/case_study_spi_flash.py, 10 ns/cyc sim clk) — NOT measured silicon",
        ha="center",
        va="bottom",
        fontsize=7.0,
        color="#475569",
        style="italic",
    )
    fig.subplots_adjust(left=0.075, right=0.975, top=0.84, bottom=0.175, wspace=0.25)

    rgb_frames: List[Any] = []
    durations: List[int] = []

    def capture(duration_ms: int, save_preview: bool = False) -> None:
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=100, facecolor="#ffffff")
        if save_preview and preview_frame is not None:
            preview_frame.parent.mkdir(parents=True, exist_ok=True)
            preview_frame.write_bytes(buf.getvalue())
        buf.seek(0)
        rgb_frames.append(Image.open(buf).convert("RGB"))
        durations.append(duration_ms)

    # Phase 1: Reveal raw bypass curve point-by-point
    for i in range(n_pts):
        pt = raw_pts[i]
        lc = pt["param"] + 2
        _draw_waveforms(
            ax0, np, low_cycles=lc, sync_on=False, passes=pt["passes"], repeats=pt["repeats"],
            pass_rate=pt["pass_rate"], center_ns=center_ns, jitter_ns=jitter_ns, sim_clk_ns=sim_clk_ns,
        )
        _draw_ber_panel(
            ax1, np, data, raw_count=i + 1, sync_count=0, active_mode="raw", active_idx=i,
            show_shift_arrow=False, show_raw_callout=False,
        )
        capture(260)

    # Phase 1 hold frame highlighting frame-reduction win
    raw_hold_idx = data["noisy_raw"]["first_100pct_param"]
    pt = raw_pts[raw_hold_idx]
    _draw_waveforms(
        ax0, np, low_cycles=raw_hold_idx + 2, sync_on=False, passes=pt["passes"], repeats=pt["repeats"],
        pass_rate=pt["pass_rate"], center_ns=center_ns, jitter_ns=jitter_ns, sim_clk_ns=sim_clk_ns,
    )
    _draw_ber_panel(
        ax1, np, data, raw_count=n_pts, sync_count=0, active_mode="raw", active_idx=raw_hold_idx,
        show_shift_arrow=False, show_raw_callout=True,
    )
    capture(950)

    # Phase 2: Reveal 2-FF MISO synchronizer curve point-by-point
    for j in range(n_pts):
        pt = syn_pts[j]
        lc = pt["param"] + 2
        _draw_waveforms(
            ax0, np, low_cycles=lc, sync_on=True, passes=pt["passes"], repeats=pt["repeats"],
            pass_rate=pt["pass_rate"], center_ns=center_ns, jitter_ns=jitter_ns, sim_clk_ns=sim_clk_ns,
        )
        _draw_ber_panel(
            ax1, np, data, raw_count=n_pts, sync_count=j + 1, active_mode="sync", active_idx=j,
            show_shift_arrow=False, show_raw_callout=False,
        )
        capture(260)

    # Finale hold frame showing +2-cycle 2-FF shift cleanly
    syn_hold_idx = data["noisy_sync2ff"]["first_100pct_param"]
    pt = syn_pts[syn_hold_idx]
    _draw_waveforms(
        ax0, np, low_cycles=syn_hold_idx + 2, sync_on=True, passes=pt["passes"], repeats=pt["repeats"],
        pass_rate=pt["pass_rate"], center_ns=center_ns, jitter_ns=jitter_ns, sim_clk_ns=sim_clk_ns,
    )
    _draw_ber_panel(
        ax1, np, data, raw_count=n_pts, sync_count=n_pts, active_mode="sync", active_idx=syn_hold_idx,
        show_shift_arrow=True, show_raw_callout=False,
    )
    capture(2400, save_preview=True)

    plt.close(fig)

    # Build shared 64-color palette sampling red (FAIL), amber (TRANS), and finale (PASS/blue/orange)
    sample_indices = [0, min(2, len(rgb_frames) - 1), len(rgb_frames) // 2, len(rgb_frames) - 1]
    strip_h = sum(rgb_frames[k].height for k in sample_indices)
    palette_src = Image.new("RGB", (rgb_frames[0].width, strip_h))
    y_off = 0
    for k in sample_indices:
        palette_src.paste(rgb_frames[k], (0, y_off))
        y_off += rgb_frames[k].height
    palette_img = palette_src.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    frames = [im.quantize(palette=palette_img, dither=Image.Dither.NONE) for im in rgb_frames]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        out_path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=1,
    )
    return {
        "out_path": str(out_path),
        "frames": len(frames),
        "size_bytes": out_path.stat().st_size,
        "width": frames[0].width,
        "height": frames[0].height,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Render animated BER discovery GIF from real RTL sim data")
    parser.add_argument("--json-in", type=Path, help="Optional precomputed case_study_spi_flash JSON")
    parser.add_argument("--out", type=Path, default=ROOT_DIR / "assets" / "timing_explorer_demo.gif")
    parser.add_argument("--preview-frame", type=Path, help="Optional PNG path for final-frame visual inspection")
    args = parser.parse_args()

    if args.json_in:
        data = json.loads(args.json_in.read_text(encoding="utf-8"))
    else:
        from tools.case_study_spi_flash import run_case_study

        data = run_case_study()

    info = render_demo_gif(data, args.out, preview_frame=args.preview_frame)
    print(
        f"DEMO_GIF OK: {info['out_path']} ({info['width']}x{info['height']}, "
        f"{info['frames']} frames, {info['size_bytes']} bytes)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
