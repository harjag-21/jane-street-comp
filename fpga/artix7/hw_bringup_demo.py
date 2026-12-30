# SPDX-License-Identifier: Apache-2.0
"""Turnkey Arty A7-35T bring-up & hardware demo runner for Timing Boundary Explorer.

Uses the exact same 8N1 CRC-8/07 UART command protocol in both modes:
  - Hardware mode:  python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target none
  - Sim dry-run:    python fpga/artix7/hw_bringup_demo.py --sim --target spi-flash --out fpga/artix7/out_sim

Outputs clearly tag `evidence_class` as `fpga_measured` (--port) or `rtl_simulated` (--sim)
so simulated results can never be mixed up with physical bench measurements.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.protocol_asm import (  # noqa: E402
    build_dual_selftest_spi_target_program,
    build_i2c_write_byte_program,
    build_i2c_write_multibyte_program,
    build_spi_mode0_program,
    build_spi_multibyte_program,
)
from tools.protocol_dsl import build_ws2812b_tx_program  # noqa: E402
from tools.timing_explorer import (  # noqa: E402
    IcarusSimTransport,
    ProtocolClient,
    SerialTransport,
)


def _run_bareboard_checks(client: ProtocolClient, is_sim: bool) -> Dict[str, Any]:
    ping0 = client.ping()
    ping3 = client.ping_v3()

    # Zero-external-hardware crossbar 2D self-test (Lane 0 SPI <-> Lane 1 Target)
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
    scan2d = client.run_autonomous_2d_scan(
        x_start=0,
        x_step=1,
        num_x=4 if is_sim else 8,
        y_start=2,
        y_step=1,
        num_y=8,
        expected_val=0xAA,
    )

    # Hardware BER bathtub self-test with Lane 1 LFSR jitter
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
    ber = client.run_ber_scan(
        param_start=3,
        param_step=1,
        num_steps=10,
        repeats=16 if is_sim else 32,
        expected_val=0xAA,
    )

    # Restore default pin routing
    client.set_lane_cfg(active_lane=0, scan_dual_launch=False, lane0_mask=0xFF, lane1_mask=0x00, loopback_mask=0x00)
    return {
        "ping_v2": ping0,
        "ping_v3": ping3,
        "selftest_2d": {
            "num_x": scan2d["num_x"],
            "num_y": scan2d["num_y"],
            "total_pass": scan2d["total_pass"],
            "total_fail": scan2d["total_fail"],
        },
        "selftest_ber": {
            "num_steps": ber["num_steps"],
            "repeats": ber["repeats"],
            "total_pass": ber["total_pass"],
            "total_fail": ber["total_fail"],
            "counts": [pt["passes"] for pt in ber["points"]],
        },
    }


def _run_target_demo(
    client: ProtocolClient,
    transport: Any,
    target: str,
    *,
    is_sim: bool,
    expect_val: int,
    i2c_addr: int,
) -> Optional[Dict[str, Any]]:
    if target == "none":
        return None

    exp_byte = expect_val & 0xFF
    i2c_write_byte = ((i2c_addr & 0x7F) << 1)

    if target == "spi-flash":
        # Configure deterministic SPI model when running in --sim mode
        if is_sim:
            transport.configure_target(0, delay_ns=23, spi_resp=exp_byte)
        # build_spi_multibyte_program returns (words, ld_tx_addrs), NOT a TX FIFO payload.
        # Each byte is encoded inline via LD_TX and emitted into MARK_SAMPLE events.
        prog, _ld_tx_addrs = build_spi_multibyte_program([0x9F, 0x00, 0x00, 0x00], lsb_first=False)
        client.set_lane_cfg(active_lane=0, la_en=True, lane0_mask=0x0F, lane1_mask=0x00, loopback_mask=0x00)
        client.load_program(prog)
        res = client.run_trial(4)
        la = client.read_la_capture()
        client.set_lane_cfg(active_lane=0, la_en=False, lane0_mask=0xFF, lane1_mask=0x00, loopback_mask=0x00)
        rx_bytes = [int(ev["tag"]) & 0xFF for ev in res["events"]]
        jedec_bytes = rx_bytes[1:4] if len(rx_bytes) >= 4 else rx_bytes[1:]
        return {
            "target": target,
            "rx_bytes": rx_bytes,
            "jedec_id_hex": "0x" + "".join(f"{b:02X}" for b in jedec_bytes) if jedec_bytes else None,
            "manufacturer_hex": f"0x{jedec_bytes[0]:02X}" if len(jedec_bytes) >= 1 else None,
            "memory_type_hex": f"0x{jedec_bytes[1]:02X}" if len(jedec_bytes) >= 2 else None,
            "capacity_hex": f"0x{jedec_bytes[2]:02X}" if len(jedec_bytes) >= 3 else None,
            "trial": res,
            "la_entries": la["count"],
            "la_overflow": la["overflow"],
        }

    if target == "i2c-eeprom":
        if is_sim:
            transport.configure_target(2, i2c_ack=1)
        # Probe I2C 7-bit address (default 0x50 -> 0xA0 write byte) at ~100 kHz open-drain
        prog = build_i2c_write_byte_program(i2c_write_byte, half_cycles=250)
        client.set_lane_cfg(active_lane=0, la_en=False, lane0_mask=0x03, lane1_mask=0x00, loopback_mask=0x00)
        client.load_program(prog)
        res = client.run_trial(0)
        client.set_lane_cfg(active_lane=0, lane0_mask=0xFF, lane1_mask=0x00, loopback_mask=0x00)
        ev_tags = [int(ev["tag"]) & 0xFF for ev in res["events"]]
        return {
            "target": target,
            "i2c_addr_7bit": f"0x{i2c_addr & 0x7F:02X}",
            "i2c_write_byte": f"0x{i2c_write_byte:02X}",
            "acked": ev_tags == [0xA0],
            "ev_tags": ev_tags,
            "trial": res,
        }

    if target == "ws2812b":
        # Green-Red-Blue soft teal glow on first WS2812B LED (uio[0]=DIN, uio[7]=scratch)
        prog = build_ws2812b_tx_program(grb_bytes=(0x20, 0x05, 0x18))
        client.set_lane_cfg(active_lane=0, lane0_mask=0x81, lane1_mask=0x00, loopback_mask=0x80)
        client.clear_tx_fifo()
        client.push_tx_fifo(prog.tx_fifo)
        client.load_program(prog.words)
        res = client.run_trial(0)
        client.set_lane_cfg(active_lane=0, lane0_mask=0xFF, lane1_mask=0x00, loopback_mask=0x00)
        return {"target": target, "trial": res}

    if target == "spi-scan":
        if is_sim:
            # sim_explorer_tb.v MODE_SPI is a 1-byte target; real W25Q flash needs 2 bytes [0x9F, 0x00]
            transport.configure_target(0, delay_ns=23, spi_resp=exp_byte)
            prog = build_spi_mode0_program(0x9F)
        else:
            prog, _ld_tx_addrs = build_spi_multibyte_program([0x9F, 0x00], lsb_first=False)
        client.set_lane_cfg(active_lane=0, la_en=False, lane0_mask=0x0F, lane1_mask=0x00, loopback_mask=0x00)
        client.configure_ctrl(sync_mask=0x00)
        client.load_program(prog)
        scan = client.run_autonomous_scan(
            param_start=0, param_step=1, num_steps=16, expected_val=exp_byte, pass_mode=0
        )
        client.set_lane_cfg(active_lane=0, lane0_mask=0xFF, lane1_mask=0x00, loopback_mask=0x00)
        first_pass = next((pt["param"] for pt in scan["results"] if pt["passed"]), None)
        return {
            "target": target,
            "expected_hex": f"0x{exp_byte:02X}",
            "first_pass_param": first_pass,
            "scan": scan,
        }

    if target == "spi-ber":
        if is_sim:
            # sim_explorer_tb.v MODE_SPI_NOISY is a 1-byte target; real W25Q flash needs 2 bytes [0x9F, 0x00]
            transport.set_seed(0x20261230)
            transport.configure_target(6, delay_ns=37, spi_resp=exp_byte, i2c_ack=9)
            prog = build_spi_mode0_program(0x9F)
        else:
            prog, _ld_tx_addrs = build_spi_multibyte_program([0x9F, 0x00], lsb_first=False)
        repeats = 16 if is_sim else 32
        client.set_lane_cfg(active_lane=0, la_en=False, lane0_mask=0x0F, lane1_mask=0x00, loopback_mask=0x00)
        client.load_program(prog)

        client.configure_ctrl(sync_mask=0x00)
        ber_raw = client.run_ber_scan(
            param_start=0, param_step=1, num_steps=12, repeats=repeats, expected_val=exp_byte
        )
        if is_sim:
            transport.set_seed(0x20261230)
            transport.configure_target(6, delay_ns=37, spi_resp=exp_byte, i2c_ack=9)
        client.configure_ctrl(sync_mask=0x08)
        ber_sync = client.run_ber_scan(
            param_start=0, param_step=1, num_steps=12, repeats=repeats, expected_val=exp_byte
        )
        client.configure_ctrl(sync_mask=0x00)
        client.set_lane_cfg(active_lane=0, lane0_mask=0xFF, lane1_mask=0x00, loopback_mask=0x00)

        raw_100 = next((pt["param"] for pt in ber_raw["points"] if pt["pass_rate"] >= 1.0), None)
        sync_100 = next((pt["param"] for pt in ber_sync["points"] if pt["pass_rate"] >= 1.0), None)
        shift_cyc = (sync_100 - raw_100) if (raw_100 is not None and sync_100 is not None) else None
        return {
            "target": target,
            "expected_hex": f"0x{exp_byte:02X}",
            "repeats": repeats,
            "raw_first_100pct_param": raw_100,
            "sync_first_100pct_param": sync_100,
            "sync_shift_cycles": shift_cyc,
            "ber_raw": ber_raw,
            "ber_sync2ff": ber_sync,
        }

    if target == "i2c-sweep":
        if is_sim:
            transport.configure_target(2, i2c_ack=1)
        prog, _ld_tx_addrs = build_i2c_write_multibyte_program([i2c_write_byte], half_cycles=None)
        client.set_lane_cfg(active_lane=0, la_en=False, lane0_mask=0x03, lane1_mask=0x00, loopback_mask=0x00)
        client.load_program(prog)
        sweep_params = [248, 120, 62, 40, 25, 16, 10]
        curves: Dict[str, List[Dict[str, Any]]] = {}
        for label, smask in (("raw_0x00", 0x00), ("sync2ff_0x03", 0x03)):
            client.configure_ctrl(sync_mask=smask)
            rows: List[Dict[str, Any]] = []
            for p in sweep_params:
                res = client.run_trial(p)
                ev_tags = [int(ev["tag"]) & 0xFF for ev in res["events"]]
                # Approx SCL kHz at 50 MHz core clock (~2*(p+2) + ~6 loop overhead cycles)
                approx_khz = round(50000.0 / (2.0 * (p + 2) + 6.0), 1)
                rows.append({
                    "run_param": p,
                    "approx_scl_khz_50m": approx_khz,
                    "ev_tags": ev_tags,
                    "acked": ev_tags == [0xA0],
                    "cycle_cnt": res["cycle_cnt"],
                })
            curves[label] = rows
        client.configure_ctrl(sync_mask=0x00)
        client.set_lane_cfg(active_lane=0, lane0_mask=0xFF, lane1_mask=0x00, loopback_mask=0x00)
        return {
            "target": target,
            "i2c_addr_7bit": f"0x{i2c_addr & 0x7F:02X}",
            "i2c_write_byte": f"0x{i2c_write_byte:02X}",
            "sweep_params": sweep_params,
            "curves": curves,
        }

    raise ValueError(f"Unknown target mode: {target}")


def run_bringup(
    *,
    port: Optional[str],
    baud: int,
    use_sim: bool,
    target: str,
    expect_val: int = 0xEF,
    i2c_addr: int = 0x50,
    out_dir: Optional[Path],
) -> Dict[str, Any]:
    if bool(port) == bool(use_sim):
        raise ValueError("Specify exactly one of --port <serial> or --sim")

    if use_sim:
        transport: Any = IcarusSimTransport()
        evidence_class = "rtl_simulated"
    else:
        assert port is not None
        transport = SerialTransport(port=port, baud=baud, timeout=2.0)
        evidence_class = "fpga_measured"

    with transport:
        transport.reset(1)
        client = ProtocolClient(transport)
        base = _run_bareboard_checks(client, is_sim=use_sim)
        tgt_res = _run_target_demo(
            client,
            transport,
            target,
            is_sim=use_sim,
            expect_val=expect_val,
            i2c_addr=i2c_addr,
        )

    report: Dict[str, Any] = {
        "schema_version": "1.0",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "evidence_class": evidence_class,
        "port": port if port else "icarus_sim",
        "baud": baud if port else None,
        "target_mode": target,
        **base,
        "target_result": tgt_res,
    }

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "bringup_result.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
        md = [
            f"# Arty A7-35T Bring-Up Report (`{evidence_class}`)",
            "",
            f"- **Timestamp (UTC):** `{report['timestamp_utc']}`",
            f"- **Transport:** `{report['port']}`" + (f" @ `{baud}` baud" if port else ""),
            f"- **Evidence class:** **`{evidence_class}`**",
            f"- **v2 / v3 Ping:** `prog_depth={base['ping_v2']['prog_depth']}`, `version={base['ping_v3']['version']}`, `lanes={base['ping_v3']['lanes']}`, `tx_fifo={base['ping_v3']['tx_fifo_depth']}`",
            f"- **Crossbar 2D Self-Test (`{base['selftest_2d']['num_x']}×{base['selftest_2d']['num_y']}`):** `{base['selftest_2d']['total_pass']}` pass / `{base['selftest_2d']['total_fail']}` fail",
            f"- **Hardware BER Bathtub Self-Test (`{base['selftest_ber']['num_steps']}×{base['selftest_ber']['repeats']}`):** `{base['selftest_ber']['total_pass']}` pass, counts = `{base['selftest_ber']['counts']}`",
            f"- **Target mode:** `{target}`",
            "",
        ]
        (out_dir / "bringup_report.md").write_text("\n".join(md), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Turnkey Arty A7-35T bring-up & demo runner")
    parser.add_argument("--port", help="Serial port (e.g. COM5 or /dev/ttyUSB1)")
    parser.add_argument("--baud", type=int, default=115200, help="UART baud rate (default 115200)")
    parser.add_argument("--sim", action="store_true", help="Dry-run against Icarus RTL simulation")
    parser.add_argument(
        "--target",
        choices=["none", "spi-flash", "i2c-eeprom", "ws2812b", "spi-scan", "spi-ber", "i2c-sweep"],
        default="none",
        help="Optional external target test to execute after bare-board self-tests",
    )
    parser.add_argument(
        "--expect",
        type=lambda s: int(s, 0),
        default=0xEF,
        help="Expected SPI byte for spi-scan / spi-ber / sim spi-flash (default 0xEF)",
    )
    parser.add_argument(
        "--i2c-addr",
        type=lambda s: int(s, 0),
        default=0x50,
        help="7-bit I2C target address for i2c-eeprom / i2c-sweep (default 0x50 -> 0xA0 write)",
    )
    parser.add_argument("--out", type=Path, help="Directory for JSON + Markdown output")
    args = parser.parse_args()

    rep = run_bringup(
        port=args.port,
        baud=args.baud,
        use_sim=args.sim,
        target=args.target,
        expect_val=args.expect,
        i2c_addr=args.i2c_addr,
        out_dir=args.out,
    )
    print(
        f"BRINGUP OK ({rep['evidence_class']}): "
        f"2D={rep['selftest_2d']['total_pass']}/{rep['selftest_2d']['total_pass']+rep['selftest_2d']['total_fail']} "
        f"BER={rep['selftest_ber']['total_pass']}/{rep['selftest_ber']['total_pass']+rep['selftest_ber']['total_fail']} "
        f"target={rep['target_mode']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
