# SPDX-License-Identifier: Apache-2.0
"""Turnkey Arty A7-35T bring-up & hardware demo runner for Timing Boundary Explorer.

Uses the exact same 8N1 CRC-8/07 UART command protocol in both modes:
  - Hardware mode:  python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target none
  - Sim dry-run:    python fpga/artix7/hw_bringup_demo.py --sim --out fpga/artix7/out_sim

Outputs clearly tag `evidence_class` as `fpga_measured` (--port) or `rtl_simulated` (--sim)
so simulated results can never be mixed up with physical bench measurements.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.protocol_asm import (  # noqa: E402
    build_dual_selftest_spi_target_program,
    build_i2c_write_byte_program,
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


def _run_target_demo(client: ProtocolClient, target: str) -> Optional[Dict[str, Any]]:
    if target == "none":
        return None
    if target == "spi-flash":
        # Send W25Q JEDEC ID command 0x9F + 3 dummy bytes to read manufacturer/device ID
        prog, fifo = build_spi_multibyte_program([0x9F, 0x00, 0x00, 0x00], lsb_first=False)
        client.set_lane_cfg(active_lane=0, la_en=True, lane0_mask=0x0F, lane1_mask=0x00, loopback_mask=0x00)
        client.clear_tx_fifo()
        client.push_tx_fifo(fifo)
        client.load_program(prog)
        res = client.run_trial(4)
        la = client.read_la_capture()
        client.set_lane_cfg(active_lane=0, la_en=False, lane0_mask=0xFF, lane1_mask=0x00)
        return {"target": target, "trial": res, "la_entries": la["count"], "la_overflow": la["overflow"]}
    if target == "i2c-eeprom":
        # Probe 24C02 EEPROM address 0x50 (write byte 0xA0) at ~100 kHz open-drain
        prog = build_i2c_write_byte_program(0xA0, half_cycles=250)
        client.set_lane_cfg(active_lane=0, la_en=False, lane0_mask=0x03, lane1_mask=0x00, loopback_mask=0x00)
        client.load_program(prog)
        res = client.run_trial(0)
        return {"target": target, "trial": res}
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
        # Autonomous 1D SPI timing sweep against attached device
        prog = build_spi_mode0_program(0x9F)
        client.set_lane_cfg(active_lane=0, lane0_mask=0x0F, lane1_mask=0x00, loopback_mask=0x00)
        client.load_program(prog)
        scan = client.run_autonomous_scan(
            param_start=0, param_step=1, num_steps=16, expected_val=0xEF, pass_mode=0
        )
        return {"target": target, "scan": scan}
    raise ValueError(f"Unknown target mode: {target}")


def run_bringup(
    *,
    port: Optional[str],
    baud: int,
    use_sim: bool,
    target: str,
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
        tgt_res = _run_target_demo(client, target) if (not use_sim or target == "none") else None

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
        choices=["none", "spi-flash", "i2c-eeprom", "ws2812b", "spi-scan"],
        default="none",
        help="Optional external target test to execute after bare-board self-tests",
    )
    parser.add_argument("--out", type=Path, help="Directory for JSON + Markdown output")
    args = parser.parse_args()

    rep = run_bringup(
        port=args.port,
        baud=args.baud,
        use_sim=args.sim,
        target=args.target,
        out_dir=args.out,
    )
    print(
        f"BRINGUP OK ({rep['evidence_class']}): "
        f"2D={rep['selftest_2d']['total_pass']}/{rep['selftest_2d']['total_pass']+rep['selftest_2d']['total_fail']} "
        f"BER={rep['selftest_ber']['total_pass']}/{rep['selftest_ber']['total_pass']+rep['selftest_ber']['total_fail']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
