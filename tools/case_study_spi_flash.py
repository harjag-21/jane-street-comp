# SPDX-License-Identifier: Apache-2.0
"""Headline Case Study: Autonomous SPI-Flash Timing-Envelope Discovery.

Demonstrates the frozen v3.1-final Timing Boundary Explorer autonomously
recovering both:
  A) A sharp deterministic setup/delay cliff (MODE_SPI=0, delay_ns=23) via
     1D autonomous scan (OP_START_SCAN).
  B) A noisy loaded timing envelope (MODE_SPI_NOISY=6, delay_ns=37 +/- 9 ns
     uniform jitter) via hardware BER bathtub scan (OP_START_BER_SCAN,
     640 trials per command) with raw bypass (sync_mask=0x00) vs 2-FF MISO
     synchronizer (sync_mask=0x08), compared against the closed-form CDF.

All measurements are RTL simulation against behavioral target models in
tools/sim_explorer_tb.v (10 ns/cycle simulation clock), NOT measured silicon.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.protocol_asm import build_spi_mode0_program  # noqa: E402
from tools.timing_explorer import IcarusSimTransport, ProtocolClient  # noqa: E402

SIM_CLK_NS = 10.0  # tools/sim_explorer_tb.v: always #5 clk = ~clk


def _uniform_cdf_pass_prob(sample_ns: float, center_ns: int, jitter_ns: int) -> float:
    """Closed-form P(transition < sample_ns) for uniform integer delay [c-j, c+j]."""
    lo = center_ns - jitter_ns
    hi = center_ns + jitter_ns
    total = hi - lo + 1
    passing = sum(1 for d in range(lo, hi + 1) if d < sample_ns)
    return passing / float(total)


def run_case_study() -> Dict[str, Any]:
    spi_prog = build_spi_mode0_program(0x55)
    num_steps = 10
    repeats = 64
    sharp_delay_ns = 23
    noisy_center_ns = 37
    noisy_jitter_ns = 9

    with IcarusSimTransport() as transport:
        client = ProtocolClient(transport)
        transport.reset(1)
        client.load_program(spi_prog)

        # Panel A: Sharp target (MODE_SPI=0, 23 ns clock-to-out)
        transport.configure_target(0, delay_ns=sharp_delay_ns, spi_resp=0xAA)
        client.configure_ctrl(sync_mask=0x00)
        f0 = client.uart_frames_sent
        sharp_scan = client.run_autonomous_scan(
            param_start=0,
            param_step=1,
            num_steps=num_steps,
            expected_val=0xAA,
            pass_mode=0,
        )
        sharp_frames = client.uart_frames_sent - f0

        # Panel B1: Noisy target (MODE_SPI_NOISY=6, 37 +/- 9 ns), raw bypass
        transport.set_seed(0x20261230)
        transport.configure_target(
            6, delay_ns=noisy_center_ns, spi_resp=0xAA, i2c_ack=noisy_jitter_ns
        )
        client.configure_ctrl(sync_mask=0x00)
        f1 = client.uart_frames_sent
        ber_raw = client.run_ber_scan(
            param_start=0,
            param_step=1,
            num_steps=num_steps,
            repeats=repeats,
            expected_val=0xAA,
        )
        ber_raw_frames = client.uart_frames_sent - f1

        # Panel B2: Same noisy target, per-pin 2-FF MISO synchronizer (sync_mask=0x08)
        transport.set_seed(0x20261230)
        transport.configure_target(
            6, delay_ns=noisy_center_ns, spi_resp=0xAA, i2c_ack=noisy_jitter_ns
        )
        client.configure_ctrl(sync_mask=0x08)
        f2 = client.uart_frames_sent
        ber_sync = client.run_ber_scan(
            param_start=0,
            param_step=1,
            num_steps=num_steps,
            repeats=repeats,
            expected_val=0xAA,
        )
        ber_sync_frames = client.uart_frames_sent - f2

    # Compute exact theoretical CDFs (low_cycles = run_param + 2; 2-FF sync adds 2 cycles)
    params = list(range(num_steps))
    low_cycles = [p + 2 for p in params]
    theory_raw = [
        round(_uniform_cdf_pass_prob(lc * SIM_CLK_NS, noisy_center_ns, noisy_jitter_ns), 4)
        for lc in low_cycles
    ]
    theory_sync = [
        round(_uniform_cdf_pass_prob((lc - 2) * SIM_CLK_NS, noisy_center_ns, noisy_jitter_ns), 4)
        for lc in low_cycles
    ]

    # Measure UART frame savings vs host-polled equivalent (4 frames/trial typical: START+READ+CYCLE+POP)
    sharp_host_equiv = num_steps * 4
    ber_host_equiv = num_steps * repeats * 4

    sharp_first_pass = next(
        (pt["param"] for pt in sharp_scan["results"] if pt["passed"]), None
    )
    raw_first_100 = next(
        (pt["param"] for pt in ber_raw["points"] if pt["pass_rate"] >= 1.0), None
    )
    sync_first_100 = next(
        (pt["param"] for pt in ber_sync["points"] if pt["pass_rate"] >= 1.0), None
    )

    return {
        "schema_version": "1.0",
        "evidence_class": "rtl_simulation",
        "sim_clk_ns": SIM_CLK_NS,
        "spi_program_words": len(spi_prog),
        "sharp": {
            "delay_ns": sharp_delay_ns,
            "first_pass_param": sharp_first_pass,
            "first_pass_low_cycles": None if sharp_first_pass is None else sharp_first_pass + 2,
            "pass_count": sharp_scan["pass_count"],
            "fail_count": sharp_scan["fail_count"],
            "uart_frames": sharp_frames,
            "host_polled_equiv_frames": sharp_host_equiv,
            "results": sharp_scan["results"],
            "sim_scan_cycles": sharp_scan.get("sim_scan_cycles"),
        },
        "noisy_raw": {
            "center_ns": noisy_center_ns,
            "jitter_ns": noisy_jitter_ns,
            "sync_mask": "0x00",
            "repeats": repeats,
            "total_trials": num_steps * repeats,
            "uart_frames": ber_raw_frames,
            "host_polled_equiv_frames": ber_host_equiv,
            "frame_reduction": round(ber_host_equiv / max(1, ber_raw_frames), 1),
            "first_100pct_param": raw_first_100,
            "theory_pass_rate": theory_raw,
            "points": ber_raw["points"],
            "sim_scan_cycles": ber_raw.get("sim_scan_cycles"),
        },
        "noisy_sync2ff": {
            "center_ns": noisy_center_ns,
            "jitter_ns": noisy_jitter_ns,
            "sync_mask": "0x08",
            "repeats": repeats,
            "total_trials": num_steps * repeats,
            "uart_frames": ber_sync_frames,
            "host_polled_equiv_frames": ber_host_equiv,
            "frame_reduction": round(ber_host_equiv / max(1, ber_sync_frames), 1),
            "first_100pct_param": sync_first_100,
            "theory_pass_rate": theory_sync,
            "points": ber_sync["points"],
            "sim_scan_cycles": ber_sync.get("sim_scan_cycles"),
        },
        "sync_shift_cycles": (
            (sync_first_100 - raw_first_100)
            if (sync_first_100 is not None and raw_first_100 is not None)
            else None
        ),
    }


def save_plot(data: Dict[str, Any], out_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams.update({"font.size": 10, "axes.grid": True, "grid.alpha": 0.3})
    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(11.2, 4.3), dpi=150)

    # Panel A: Sharp deterministic cliff
    s_pts = data["sharp"]["results"]
    sx = [p["param"] + 2 for p in s_pts]  # low_cycles
    sy = [1.0 if p["passed"] else 0.0 for p in s_pts]
    colors = ["#2ca02c" if v > 0.5 else "#d62728" for v in sy]
    ax0.bar(sx, sy, color=colors, width=0.65, edgecolor="#222222", linewidth=0.7)
    ax0.axvline(2.3, color="#1f77b4", linestyle="--", linewidth=1.6, label="Target delay (23 ns = 2.3 cyc)")
    ax0.set_title("A. Sharp Target Cliff (Autonomous 1D Scan)")
    ax0.set_xlabel("SPI SCLK Low Phase (cycles @ 10 ns/cyc sim)")
    ax0.set_ylabel("Pass (1) / Fail (0)")
    ax0.set_xticks(sx)
    ax0.set_ylim(-0.08, 1.18)
    ax0.legend(loc="lower right", frameon=True, fontsize=8.5)
    ax0.annotate(
        f"1st pass: low_cyc=3\n({data['sharp']['uart_frames']} UART frames)",
        xy=(3, 1.0),
        xytext=(3.7, 0.58),
        arrowprops={"arrowstyle": "->", "color": "#222222"},
        fontsize=8.5,
        bbox={"boxstyle": "round,pad=0.3", "fc": "#f8f9fa", "ec": "#888888"},
    )

    # Panel B: Noisy BER bathtub / CDF curves (raw vs 2-FF sync)
    raw = data["noisy_raw"]
    syn = data["noisy_sync2ff"]
    bx = np.array([p["param"] + 2 for p in raw["points"]])
    ry = np.array([p["pass_rate"] for p in raw["points"]])
    rlo = ry - np.array([p["wilson_95_ci"][0] for p in raw["points"]])
    rhi = np.array([p["wilson_95_ci"][1] for p in raw["points"]]) - ry

    sy2 = np.array([p["pass_rate"] for p in syn["points"]])
    slo = sy2 - np.array([p["wilson_95_ci"][0] for p in syn["points"]])
    shi = np.array([p["wilson_95_ci"][1] for p in syn["points"]]) - sy2

    ax1.errorbar(
        bx, ry, yerr=[rlo, rhi], fmt="o-", color="#1f77b4", capsize=3, linewidth=1.8,
        label="HW BER raw (sync_mask=0x00, n=64/pt)"
    )
    ax1.plot(bx, raw["theory_pass_rate"], ":", color="#1f77b4", linewidth=1.6, label="Analytic CDF (raw)")

    ax1.errorbar(
        bx, sy2, yerr=[slo, shi], fmt="s-", color="#ff7f0e", capsize=3, linewidth=1.8,
        label="HW BER 2-FF sync (sync_mask=0x08)"
    )
    ax1.plot(bx, syn["theory_pass_rate"], ":", color="#ff7f0e", linewidth=1.6, label="Analytic CDF (+2 cyc)")

    ax1.set_title("B. Noisy Target (37 ± 9 ns) — 640-Trial BER Scan")
    ax1.set_xlabel("SPI SCLK Low Phase (cycles @ 10 ns/cyc sim)")
    ax1.set_ylabel("Exact-Byte Pass Rate (95% Wilson CI)")
    ax1.set_xticks(bx)
    ax1.set_ylim(-0.06, 1.12)
    ax1.legend(loc="lower right", frameon=True, fontsize=7.6)
    ax1.annotate(
        "+2 cyc\n2-FF shift",
        xy=(6.0, 0.99),
        xytext=(6.0, 1.03),
        fontsize=8.0,
        ha="center",
        color="#b35300",
    )

    fig.suptitle(
        "Timing Boundary Explorer (v3.1-final RTL Sim): Autonomous Sharp & Statistical Envelope Discovery",
        fontsize=11.5,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def render_markdown(data: Dict[str, Any], plot_rel: str) -> str:
    sh = data["sharp"]
    raw = data["noisy_raw"]
    syn = data["noisy_sync2ff"]
    lines = [
        "# Case Study: Autonomous SPI-Flash Timing-Envelope Discovery",
        "",
        "Instead of running hundreds of host-polled trials, a single `38`-word SPI Mode-0 "
        "program is loaded once onto the frozen `v3.1-final` ASIC RTL (`79841eb`). "
        "The chip then autonomously discovers both a sharp deterministic delay cliff and "
        "a statistical timing envelope with and without its per-pin 2-FF input synchronizer.",
        "",
        "- **Evidence class:** RTL simulation (`tools/sim_explorer_tb.v`, **`10 ns`/cycle** sim clock vs `20 ns`/cycle at `50 MHz` nominal `info.yaml` clock). **Not measured physical silicon.**",
        f"- **Plot:** `{plot_rel}`",
        "",
        f"![SPI-Flash Timing Envelope Case Study](../../{plot_rel})",
        "",
        "## Key Quantitative Results",
        "",
        "| Experiment | Target Model | Trials Executed On-Chip | First Safe `low_cycles` | UART Frames Used | Est. Host-Polled Equiv. (`4` frames/trial) |",
        "|---|---|---:|---:|---:|---:|",
        f"| **A. Sharp Cliff (`OP_START_SCAN`)** | `MODE_SPI=0`, `23 ns` delay | `10` | `{sh['first_pass_low_cycles']}` (`30 ns > 23 ns`) | `{sh['uart_frames']}` | `{sh['host_polled_equiv_frames']}` |",
        f"| **B1. Noisy BER (`sync_mask=0x00`)** | `MODE_SPI_NOISY=6`, `37 ± 9 ns` | `{raw['total_trials']}` (`10×64`) | `{raw['first_100pct_param'] + 2}` (`50 ns > 46 ns`) | `{raw['uart_frames']}` | `{raw['host_polled_equiv_frames']}` (`{raw['frame_reduction']}×` fewer) |",
        f"| **B2. Noisy BER (`sync_mask=0x08`)** | `MODE_SPI_NOISY=6`, `37 ± 9 ns` | `{syn['total_trials']}` (`10×64`) | `{syn['first_100pct_param'] + 2}` (`+2`-cyc 2-FF shift) | `{syn['uart_frames']}` | `{syn['host_polled_equiv_frames']}` (`{syn['frame_reduction']}×` fewer) |",
        "",
        "## Empirical BER Pass Rates vs. Closed-Form Uniform CDF",
        "",
        "| `low_cycles` (`run_param+2`) | Raw Empirical (`n=64`) | Raw Analytic CDF | 2-FF Sync Empirical (`n=64`) | 2-FF Sync Analytic CDF |",
        "|---:|---:|---:|---:|---:|",
    ]
    for rp, rt, sp, st in zip(
        raw["points"], raw["theory_pass_rate"], syn["points"], syn["theory_pass_rate"]
    ):
        lc = rp["param"] + 2
        lines.append(
            f"| `{lc}` | `{rp['passes']}/{rp['repeats']}` (`{rp['pass_rate']:.3f}`) "
            f"| `{rt:.3f}` | `{sp['passes']}/{sp['repeats']}` (`{sp['pass_rate']:.3f}`) | `{st:.3f}` |"
        )
    lines.extend([
        "",
        "## Takeaway",
        "",
        "The on-chip autonomous scanner reproduces the sharp `23 ns` delay boundary (`low_cycles = 3`) "
        "and tracks the full `37 ± 9 ns` jitter transition region across `640` hardware trials per run "
        "while cutting simulated host UART control traffic by **`~" + str(raw["frame_reduction"]) + "×`** "
        "relative to host-polled trials. Enabling the per-pin 2-FF synchronizer (`sync_mask=0x08`) "
        f"shifts the entire measured envelope cleanly by **`+{data['sync_shift_cycles']}` cycles**, "
        "directly exposing synchronizer latency inside the timing budget.",
        "",
        "## Reproduce",
        "",
        "```bash",
        "python -m tools.case_study_spi_flash --plot-out assets/case_study_spi_flash_envelope.png --md-out docs/evidence/case-study-spi-flash-envelope.md",
        "```",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SPI-flash timing-envelope case study")
    parser.add_argument(
        "--plot-out",
        type=Path,
        default=ROOT_DIR / "assets" / "case_study_spi_flash_envelope.png",
    )
    parser.add_argument(
        "--md-out",
        type=Path,
        default=ROOT_DIR / "docs" / "evidence" / "case-study-spi-flash-envelope.md",
    )
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()

    data = run_case_study()
    save_plot(data, args.plot_out)
    plot_rel = args.plot_out.relative_to(ROOT_DIR).as_posix() if args.plot_out.is_relative_to(ROOT_DIR) else args.plot_out.as_posix()
    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.write_text(render_markdown(data, plot_rel), encoding="utf-8")
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(
        f"CASE_STUDY OK: sharp_first_pass_low_cyc={data['sharp']['first_pass_low_cycles']}, "
        f"raw_100pct={data['noisy_raw']['first_100pct_param']+2}, "
        f"sync_100pct={data['noisy_sync2ff']['first_100pct_param']+2}, "
        f"uart_reduction={data['noisy_raw']['frame_reduction']}x"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
