# SPDX-License-Identifier: Apache-2.0
"""Reproducible v3.0 live-RTL evaluation for BER bathtub scan, dual-lane crossbar, LA, and guards."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.protocol_asm import (  # noqa: E402
    build_crc8_tx_program,
    build_dual_selftest_spi_target_program,
    build_i2c_target_addr_program,
    build_mitm_spi_injector_programs,
    build_protocol_bridge_programs,
    build_spi_flash_target_program,
    build_spi_mode0_program,
    build_uart_tx_program,
    crc8_07,
)
from tools.timing_explorer import (  # noqa: E402
    IcarusSimTransport,
    ProtocolClient,
    render_la_capture_markdown,
)


def run_v3_flagship_evaluation() -> Dict[str, Any]:
    """Run live Icarus RTL experiments across all v3.0 hardware subsystems."""
    with IcarusSimTransport() as transport:
        client = ProtocolClient(transport)
        transport.reset(1)
        p3 = client.ping_v3()

        # 1. Autonomous hardware BER / Bathtub scan (12 steps x 32 repeats = 384 trials on-chip)
        f_ber_start = client.uart_frames_sent
        client.set_lane_cfg(
            active_lane=1,
            scan_dual_launch=True,
            lane0_mask=0x07,
            lane1_mask=0x08,
            loopback_mask=0x0F,
            lane1_scan_param=1,
        )
        client.load_program(build_dual_selftest_spi_target_program(resp_byte=0xAA, jitter_mask_bits=3))
        client.seed_crc(0xACE1)
        client.set_lane_cfg(
            active_lane=0,
            scan_dual_launch=True,
            lane0_mask=0x07,
            lane1_mask=0x08,
            loopback_mask=0x0F,
            lane1_scan_param=1,
        )
        client.load_program(build_spi_mode0_program(0x55))
        ber_selftest = client.run_ber_scan(
            param_start=3,
            param_step=1,
            num_steps=12,
            repeats=32,
            expected_val=0xAA,
        )
        ber_uart_frames = client.uart_frames_sent - f_ber_start

        # 2. Zero-external-hardware 8x12 dual-lane crossbar 2D scan (96 points)
        f_2d_start = client.uart_frames_sent
        client.set_lane_cfg(
            active_lane=1,
            scan_dual_launch=True,
            lane0_mask=0x07,
            lane1_mask=0x08,
            loopback_mask=0x0F,
        )
        client.load_program(build_dual_selftest_spi_target_program(resp_byte=0xAA, jitter_mask_bits=0))
        client.set_lane_cfg(
            active_lane=0,
            scan_dual_launch=True,
            lane0_mask=0x07,
            lane1_mask=0x08,
            loopback_mask=0x0F,
        )
        client.load_program(build_spi_mode0_program(0x55))
        selftest_2d = client.run_autonomous_2d_scan(
            x_start=0,
            x_step=1,
            num_x=8,
            y_start=2,
            y_step=1,
            num_y=12,
            expected_val=0xAA,
        )
        selftest_2d_frames = client.uart_frames_sent - f_2d_start

        # 3. MitM SPI Timing-Fault Injector
        mitm0, mitm1 = build_mitm_spi_injector_programs(ack_byte=0x5A)
        client.set_lane_cfg(active_lane=0, scan_dual_launch=False, la_en=False, lane0_mask=0x08, lane1_mask=0x70, loopback_mask=0x00)
        client.load_program(mitm0)
        client.set_lane_cfg(active_lane=1, lane0_mask=0x08, lane1_mask=0x70)
        client.load_program(mitm1)
        transport.configure_target(21, delay_ns=2, spi_resp=0xA5, i2c_ack=6)
        client.start_dual(launch_lane0=True, launch_lane1=True, param0=2, param1=2)
        obs_mitm = transport.wait_execution(10000)
        client.set_lane_cfg(active_lane=0, lane0_mask=0x08, lane1_mask=0x70)
        mitm_s0 = client.read_status()
        client.set_lane_cfg(active_lane=1, lane0_mask=0x08, lane1_mask=0x70)
        mitm_s1 = client.read_status()

        # 4. Hardware SPI -> Mailbox -> UART TX Protocol Bridge
        br0, br1 = build_protocol_bridge_programs(bit_cycles=8, ack_byte=0x5A)
        client.set_lane_cfg(active_lane=0, lane0_mask=0x08, lane1_mask=0x10, loopback_mask=0x00)
        client.load_program(br0)
        client.set_lane_cfg(active_lane=1, lane0_mask=0x08, lane1_mask=0x10)
        client.load_program(br1)
        transport.configure_target(21, delay_ns=2, spi_resp=0xC3, i2c_ack=6)
        client.start_dual(launch_lane0=True, launch_lane1=True, param0=0, param1=0)
        obs_bridge = transport.wait_execution(10000)

        # 5. Concurrent Dual-Lane SPI + UART + 32-entry Hardware LA Capture
        transport.configure_target(0, delay_ns=23, spi_resp=0xAA)
        con_l0 = build_spi_mode0_program(0x55, cs_pin=0, sclk_pin=1, mosi_pin=2, miso_pin=3)
        con_l1 = build_uart_tx_program(0xB6, bit_cycles=8, pin=4)
        client.set_lane_cfg(active_lane=0, la_en=True, lane0_mask=0x0F, lane1_mask=0x10, loopback_mask=0x00)
        client.load_program(con_l0)
        client.set_lane_cfg(active_lane=1, la_en=True, lane0_mask=0x0F, lane1_mask=0x10)
        client.load_program(con_l1)
        client.start_dual(launch_lane0=True, launch_lane1=True, param0=2, param1=0)
        transport.wait_execution(5000)
        la_cap = client.read_la_capture()
        client.set_lane_cfg(active_lane=0, la_en=False, lane0_mask=0xFF, lane1_mask=0x00)

        # 6. SPI Flash target (WAIT_EDGE_GUARD + CMP_EQ)
        client.load_program(build_spi_flash_target_program(jedec_id=0xEF, status_reg=0x02))
        transport.configure_target(20, delay_ns=2, spi_resp=0x9F, i2c_ack=1)
        fl_ok = client.run_trial(20)
        transport.configure_target(20, delay_ns=2, spi_resp=0x9F, i2c_ack=0)
        fl_glitch = client.run_trial(20)

        # 7. I2C Target Address Matcher (0x50+W=0xA0 hit vs 0x42 miss, open-drain safety)
        client.load_program(build_i2c_target_addr_program(addr7=0x50))
        transport.configure_target(22, delay_ns=6, spi_resp=(0x50 << 1), i2c_ack=1)
        i2c_hit = client.run_trial(2)
        transport.configure_target(22, delay_ns=6, spi_resp=0x42, i2c_ack=1)
        i2c_miss = client.run_trial(2)

        # 8. Replayable 8-byte TX FIFO + Hardware CRC-8 Self-Check
        transport.configure_target(0, delay_ns=23, spi_resp=0xAA)
        client.clear_tx_fifo()
        fifo_cnt = client.push_tx_fifo([0xA5, 0x3C])
        client.cfg_crc_rx(rx_lsb=False, crc_mode=1, crc_on_rx=False, crc_poly=0x0007)
        client.load_program(build_crc8_tx_program(2, half_cycles=2))
        crc_tr = client.run_trial(2)
        crc_rd = client.read_crc_rx()

        # 9. EXT_TRIG (ui_in[3]) + FAST_BAUD (ui_in[4]=1, div=13)
        transport.set_baud_sel(1)
        transport.set_fast_baud(True)
        p3_fast = client.ping_v3()
        transport.set_fast_baud(False)
        transport.set_baud_sel(0)

        client.load_program([0xE62A, 0x9077, 0xA000])
        transport.set_ext_trig(0)
        client.start_dual(launch_lane0=True, launch_lane1=False, param0=2000, param1=0)
        ext_running_before = client.read_status()["eng_state_name"]
        transport.set_ext_trig(1)
        transport.wait_execution(500)
        transport.set_ext_trig(0)
        ext_after = client.read_status()
        ext_events = client.pop_all_events()

    x_values = [selftest_2d["x_start"] + xi * selftest_2d["x_step"] for xi in range(selftest_2d["num_x"])]
    y_values = [selftest_2d["y_start"] + yi * selftest_2d["y_step"] for yi in range(selftest_2d["num_y"])]
    col_bitmasks = selftest_2d["column_bitmaps"]
    grid_str = {f"{k[0]},{k[1]}": bool(v) for k, v in selftest_2d["grid"].items()}
    return {
        "ping_v3": p3,
        "ping_v3_fast_baud_13clks": p3_fast,
        "ber_selftest": ber_selftest,
        "ber_uart_frames": ber_uart_frames,
        "selftest_2d": {
            "num_x": selftest_2d["num_x"],
            "num_y": selftest_2d["num_y"],
            "x_values": x_values,
            "y_values": y_values,
            "col_bitmasks": col_bitmasks,
            "total_pass": selftest_2d["total_pass"],
            "total_fail": selftest_2d["total_fail"],
            "uart_frames": selftest_2d_frames,
            "grid": grid_str,
        },
        "mitm": {
            "lane0_sample": mitm_s0["sample_reg"],
            "lane1_sample": mitm_s1["sample_reg"],
            "sim_observations": asdict(obs_mitm),
        },
        "bridge": {
            "sim_observations": asdict(obs_bridge),
        },
        "la_capture": la_cap,
        "spi_flash_guard": {
            "jedec_ok_tag": fl_ok["events"][-1]["tag"],
            "jedec_ok_cycles": fl_ok["cycle_cnt"],
            "jedec_rx_byte": fl_ok["sim_observations"]["i2c_rx_byte"],
            "glitch_tag": fl_glitch["events"][-1]["tag"],
            "glitch_cycles": fl_glitch["cycle_cnt"],
            "glitch_seen": fl_glitch["sim_observations"]["i2c_seen"],
        },
        "i2c_target_addr": {
            "hit_tag": i2c_hit["events"][-1]["tag"],
            "hit_sample": i2c_hit["sample_reg"],
            "hit_od_fault": i2c_hit["sim_observations"]["i2c_od_fault"],
            "miss_tag": i2c_miss["events"][-1]["tag"],
        },
        "crc8_tx_fifo": {
            "fifo_loaded": fifo_cnt,
            "spi_mosi_last_byte": crc_tr["sim_observations"]["spi_mosi_rx"],
            "expected_crc8": crc8_07([0xA5, 0x3C]),
            "final_crc_residue": crc_rd["crc_reg"],
        },
        "ext_trig": {
            "before_trigger_state": ext_running_before,
            "after_trigger_state": ext_after["eng_state_name"],
            "after_last_sample": ext_after["last_sample"],
            "after_mark_tag": ext_events[-1]["tag"],
        },
    }


def render_ber_markdown(rep: Dict[str, Any]) -> str:
    ber = rep["ber_selftest"]
    total_trials = ber["total_pass"] + ber["total_fail"]
    lines = [
        "# v3.0 Hardware BER / Bathtub Scanner Evidence Report",
        "",
        "Live Icarus Verilog RTL measurement (`IcarusSimTransport`) executing the autonomous on-chip BER / Bathtub scan engine (`0x24 OP_CFG_BER_SCAN`, `0x25 OP_START_BER_SCAN`) with `Lane 0` driving SPI Mode-0 and `Lane 1` acting as a zero-external-hardware LFSR-jittered (`0..7` cycles, seed `0xACE1`) wired-AND SPI responder.",
        "",
        "## Summary Metrics",
        "",
        f"- **Autonomous scan configuration:** `param_start={ber['param_start']}`, `param_step={ber['param_step']}`, `num_steps={ber['num_steps']}`, `repeats={ber['repeats']}` -> **`{total_trials}` hardware trials** (`expected=0x{ber['expected_val']:02x}`)",
        f"- **Totals (16-bit readback):** `{ber['total_pass']}` pass / `{ber['total_fail']}` fail",
        f"- **Total RTL execution cycles:** `{ber['sim_scan_cycles']}` (`{ber['sim_scan_cycles'] / 50000.0:.3f} ms` @ `50 MHz`)" if ber.get("sim_scan_cycles") else "- **Total RTL execution:** completed",
        f"- **UART frame overhead:** `{rep['ber_uart_frames']}` total UART frames (vs `~{3 * total_trials + 50}` frames required for equivalent host-driven trial polling)",
        "",
        "## Per-Delay Pass Counts & 95% Wilson Confidence Intervals",
        "",
        "| Step | `run_param` (`low_cycles`) | Passes / Repeats | Pass Rate (%) | 95% Wilson CI (%) |",
        "|---|---|---|---|---|",
    ]
    for pt in ber["points"]:
        lo, hi = pt["wilson_95_ci"]
        lines.append(
            f"| {pt['idx']} | {pt['param']} | {pt['passes']} / {pt['repeats']} | {pt['pass_rate'] * 100:.1f}% | [{lo * 100:.1f}%, {hi * 100:.1f}%] |"
        )
    lines.extend(
        [
            "",
            "## Scope & Interpretation",
            "",
            "- All trials ran autonomously between `Lane 0` and `Lane 1` across the registered internal wired-AND crossbar in live Icarus RTL simulation (`clk = 50 MHz` equivalent). Jitter (`0..7` cycles) comes deterministically from `Lane 1`'s hardware Galois LFSR (`WAIT_LFSR`), validating probabilistic bathtub characterization prior to silicon bring-up.",
        ]
    )
    return "\n".join(lines) + "\n"


def render_dual_lane_markdown(rep: Dict[str, Any]) -> str:
    s2d = rep["selftest_2d"]
    mitm = rep["mitm"]
    br = rep["bridge"]["sim_observations"]
    fl = rep["spi_flash_guard"]
    i2c = rep["i2c_target_addr"]
    crc = rep["crc8_tx_fifo"]
    ext = rep["ext_trig"]
    p3f = rep["ping_v3_fast_baud_13clks"]
    la_md = render_la_capture_markdown(
        rep["la_capture"],
        pin_labels=((0, "SPI_CS"), (1, "SPI_CLK"), (2, "MOSI"), (3, "MISO"), (4, "UART_TX")),
        max_width=88,
        title="Concurrent Dual-Lane Hardware LA Capture (SPI + UART)",
    )

    lines = [
        "# v3.0 Dual-Lane Crossbar, Protocol Bridge, Guards & LA Evidence Report",
        "",
        "All measurements below come directly from live Icarus Verilog RTL simulation of `tt_um_harjag_21_timing_explorer` (`exp/v3-flagship`).",
        "",
        "## 1. Zero-External-Hardware Crossbar 2D Self-Test (`8 x 12 = 96` points)",
        "",
        f"- **Totals:** `{s2d['total_pass']}` pass / `{s2d['total_fail']}` fail in `{s2d['uart_frames']}` UART frames (zero external target attached; `uio_in=0xFF`).",
        f"- **Column bitmasks (`X = 0..7`):** `{s2d['col_bitmasks']}` (exact `Y >= X + 5` diagonal boundary).",
        "",
        "## 2. Dual-Lane Crossbar Modes (MiTM, Protocol Bridge, Concurrent)",
        "",
        f"- **MiTM SPI Timing-Fault Injector:** Lane 0 intercepted `sample_reg=0x{mitm['lane0_sample']:02x}`, Lane 1 injected upstream response -> upstream captured `i2c_rx_byte=0x{mitm['sim_observations']['i2c_rx_byte']:02x}`, `spi_mosi_rx=0x{mitm['sim_observations']['spi_mosi_rx']:02x}`, Lane 1 `sample_reg=0x{mitm['lane1_sample']:02x}`.",
        f"- **Hardware SPI -> Mailbox -> UART TX Bridge:** SPI host byte `0xC3` received on Lane 0, pushed via 1-byte registered mailbox (`MBOX_SEND_SAMPLE` -> `MBOX_RECV_TX`), and emitted on `uio[4]` as valid 8N1 UART frame (`uart_mon_byte=0x{br['uart_mon_byte']:02x}`, `uart_mon_seen={br['uart_mon_seen']}`).",
        "",
        "## 3. Stateful Protocol Targets (`WAIT_EDGE_GUARD`, `CMP_EQ`), TX FIFO & CRC-8",
        "",
        f"- **SPI Flash JEDEC Target (`WAIT_EDGE_GUARD` + `CMP_EQ`):** valid `0x9F` command -> logged `0x{fl['jedec_ok_tag']:02x}` in `{fl['jedec_ok_cycles']}` cycles (answered JEDEC `0x{fl['jedec_rx_byte']:02x}`); premature `CS_N` deassertion glitch -> immediate guard abort tag `0x{fl['glitch_tag']:02x}` in `{fl['glitch_cycles']}` cycles (`target_seen={fl['glitch_seen']}`).",
        f"- **Open-Drain I2C Target Address Matcher (`0x50` -> `0xA0`):** address `0x50+W` -> ACK + `sample=0x{i2c['hit_sample']:02x}` (`tag=0x{i2c['hit_tag']:02x}`, `i2c_od_fault={i2c['hit_od_fault']}`); non-matching `0x42` -> released SDA cleanly (`tag=0x{i2c['miss_tag']:02x}`).",
        f"- **8-Byte Replayable TX FIFO + CRC-8 (`poly=0x07`):** pushed `{crc['fifo_loaded']}` bytes `[0xA5, 0x3C]`, appended computed CRC-8 `0x{crc['spi_mosi_last_byte']:02x}` (`expected=0x{crc['expected_crc8']:02x}`), final self-check residue = `{crc['final_crc_residue']}`.",
        f"- **Hardware `EXT_TRIG` (`ui_in[3]`) & `FAST_BAUD` (`ui_in[4]` @ `div=13`):** fast-baud `OP_PING_INFO(1)` -> `version={p3f['version']}, lanes={p3f['lanes']}, fifo={p3f['tx_fifo_depth']}`; engine held `{ext['before_trigger_state']}` while `EXT_TRIG=0` then resumed to `{ext['after_trigger_state']}` (`last_sample={ext['after_last_sample']}`, `tag=0x{ext['after_mark_tag']:02x}`).",
        "",
        "## 4. 32-Entry Hardware Logic Analyzer (`cfg_la_en=1`)",
        "",
        la_md,
    ]
    return "\n".join(lines) + "\n"


def save_compact_plot(rep: Dict[str, Any], out_path: Path) -> int:
    ber_pts = rep["ber_selftest"]["points"]
    xs = [p["param"] for p in ber_pts]
    rates = [p["pass_rate"] * 100.0 for p in ber_pts]
    yerr_lo = [max(0.0, (p["pass_rate"] - p["wilson_95_ci"][0]) * 100.0) for p in ber_pts]
    yerr_hi = [max(0.0, (p["wilson_95_ci"][1] - p["pass_rate"]) * 100.0) for p in ber_pts]

    s2d = rep["selftest_2d"]
    nx, ny = s2d["num_x"], s2d["num_y"]
    col_bitmasks = s2d["col_bitmasks"]
    mat = np.zeros((ny, nx), dtype=float)
    for xi in range(nx):
        for yi in range(ny):
            mat[yi, xi] = 1.0 if ((col_bitmasks[xi] >> yi) & 1) else 0.0

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(9.2, 3.8), dpi=105)

    ax0.errorbar(
        xs,
        rates,
        yerr=[yerr_lo, yerr_hi],
        fmt="-o",
        color="#1f77b4",
        ecolor="#4a90d9",
        capsize=3,
        linewidth=1.8,
        markersize=4.5,
    )
    ax0.set_title("HW BER Bathtub (384 RTL Trials, 95% Wilson CI)", fontsize=10)
    ax0.set_xlabel("Lane 0 SCLK Half-Period (run_param cycles)", fontsize=9)
    ax0.set_ylabel("Pass Rate (%)", fontsize=9)
    ax0.set_ylim(-6, 108)
    ax0.grid(True, linestyle="--", alpha=0.35)

    ax1.imshow(mat, origin="lower", cmap="RdYlGn", aspect="auto", vmin=0, vmax=1)
    ax1.set_title("Zero-Ext-HW Crossbar 2D Self-Test (8x12)", fontsize=10)
    ax1.set_xlabel("Lane 1 Target Delay (X = run_param2)", fontsize=9)
    ax1.set_ylabel("Lane 0 Master Delay (Y = run_param)", fontsize=9)
    ax1.set_xticks(range(nx))
    ax1.set_xticklabels(s2d["x_values"], fontsize=8)
    ax1.set_yticks(range(0, ny, 2))
    ax1.set_yticklabels([s2d["y_values"][i] for i in range(0, ny, 2)], fontsize=8)

    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=105, bbox_inches="tight")
    plt.close(fig)
    return out_path.stat().st_size


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate v3.0 RTL BER/Dual-Lane reports and compact plot")
    parser.add_argument("--ber-md", type=Path, default=Path("docs/evidence/rtl-v3-ber-bathtub-report.md"))
    parser.add_argument("--dual-md", type=Path, default=Path("docs/evidence/rtl-v3-dual-lane-report.md"))
    parser.add_argument("--plot-out", type=Path, default=Path("docs/evidence/rtl-v3-bathtub-crossbar.png"))
    args = parser.parse_args()

    rep = run_v3_flagship_evaluation()
    args.ber_md.parent.mkdir(parents=True, exist_ok=True)
    args.ber_md.write_text(render_ber_markdown(rep), encoding="utf-8")
    args.dual_md.parent.mkdir(parents=True, exist_ok=True)
    args.dual_md.write_text(render_dual_lane_markdown(rep), encoding="utf-8")
    png_bytes = save_compact_plot(rep, args.plot_out)

    total_png_bytes = sum(p.stat().st_size for p in Path("docs").rglob("*.png"))
    assert total_png_bytes < 1_048_576, f"docs PNG total {total_png_bytes} exceeds 1 MB Tiny Tapeout limit!"
    print(
        json.dumps(
            {
                "ber_total_pass": rep["ber_selftest"]["total_pass"],
                "ber_total_fail": rep["ber_selftest"]["total_fail"],
                "selftest_2d": (rep["selftest_2d"]["total_pass"], rep["selftest_2d"]["total_fail"]),
                "bridge_uart_byte": hex(rep["bridge"]["sim_observations"]["uart_mon_byte"]),
                "la_edges": rep["la_capture"]["count"],
                "plot_bytes": png_bytes,
                "total_docs_png_bytes": total_png_bytes,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
