# SPDX-License-Identifier: Apache-2.0
"""Compile 7 zero-RTL-change post-fab stretch protocols via ProtocolDSL and verify
them against the frozen v3.1-final RTL using independent pin-level Verilog decoders.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List

from tools.protocol_dsl import (
    build_all_postfab_programs,
    emit_postfab_hex,
    render_summary_markdown,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_postfab_eval(
    *,
    vec_path: Path,
    md_out: Path | None = None,
    json_out: Path | None = None,
) -> Dict[str, Any]:
    progs = emit_postfab_hex(vec_path)

    with tempfile.TemporaryDirectory(prefix="postfab_eval_") as tmpdir:
        vvp_path = Path(tmpdir) / "tb_postfab_protocols.vvp"
        compile_cmd = [
            "iverilog",
            "-g2012",
            "-Wall",
            "-s",
            "tb_postfab_protocols",
            "-o",
            str(vvp_path),
            str(REPO_ROOT / "src" / "project.v"),
            str(REPO_ROOT / "src" / "protocol_sequencer.v"),
            str(REPO_ROOT / "test" / "tb_postfab_protocols.v"),
        ]
        comp = subprocess.run(compile_cmd, capture_output=True, text=True, check=False)
        comp_diag = (comp.stdout + comp.stderr).strip()
        if comp.returncode != 0:
            raise RuntimeError(f"iverilog failed (rc={comp.returncode}):\n{comp_diag}")
        if comp_diag:
            raise RuntimeError(f"iverilog produced unexpected -Wall warnings:\n{comp_diag}")

        sim = subprocess.run(
            ["vvp", str(vvp_path), f"+VEC={vec_path}"],
            capture_output=True,
            text=True,
            check=False,
        )
        sim_out = sim.stdout.strip()
        if sim.returncode != 0 or "PASS:" not in sim_out:
            raise RuntimeError(
                f"tb_postfab_protocols failed (rc={sim.returncode}):\n{sim_out}\n{sim.stderr}"
            )

    ok_lines: List[str] = [ln.strip() for ln in sim_out.splitlines() if ln.startswith("OK [")]
    pass_line = next(ln.strip() for ln in sim_out.splitlines() if ln.startswith("PASS:"))
    report: Dict[str, Any] = {
        "schema_version": "1.0",
        "frozen_rtl_commit": "79841eb",
        "frozen_tag": "v3.1-final",
        "protocol_count": 7,
        "program_count": len(progs),
        "iverilog_wall_warnings": 0,
        "pass_line": pass_line,
        "ok_lines": ok_lines,
        "programs": {k: v.to_dict() for k, v in progs.items()},
    }

    if md_out is not None:
        md_lines = [
            "# Post-Fab Stretch Protocols Report (`v3.1-final`, Zero RTL Changes)",
            "",
            "All **7** protocols below were compiled from declarative Python (`tools/protocol_dsl.py`) "
            "into the frozen `64 × 16` Timing Boundary Explorer ISA (`src/` and `info.yaml` untouched "
            "relative to `v3.1-final` / `79841eb`) and verified by an **independent pin-level Verilog "
            "testbench** (`test/tb_postfab_protocols.v`) driving real 8N1 CRC-8 UART frames at `50 MHz` "
            "(`20 ns`/cycle).",
            "",
            "- **Simulation scope:** RTL (`iverilog -g2012 -Wall`, `0` warnings); does not claim fabricated silicon.",
            "- **Verification vector artifact:** `test/postfab_vectors.hex` (auto-generated from `tools/protocol_dsl.py`).",
            "- **Result:** " + f"`{pass_line}`",
            "",
            "## Compiled Programs & Static Safety Verdicts",
            "",
            render_summary_markdown(progs),
            "",
            "## Independent Pin-Level Verilog Decoder Output",
            "",
            "```text",
            *ok_lines,
            pass_line,
            "```",
            "",
            "## Protocol-Specific Wire Checks Enforced",
            "",
            "| # | Protocol | Engine Features Exercised (On-Chip vs Host-Compiled) | Strict Independent Checks |",
            "|---:|---|---|---|",
            "| 1 | USB 1.1 Low-Speed (`1.515 Mbps`, `+1.01%`) | **On-chip:** dual-lane lockstep `OP_START_DUAL(mask=3)`, TX FIFO, LSB-first, `SE0+J`; **host-compiled into TX FIFO:** NRZI, 6-bit bit-stuffing, `CRC-5` | Complementary `D+/D-` every bit, NRZI decode, bit-destuff, `SYNC=0x80`, `PID=0xE1`, `CRC-5` residual `0x0C`, `SE0=66 cyc`, `EOP J=33 cyc`, lane `MARK` tags `0xA1`/`0xB1` |",
            "| 2 | CAN 2.0A Standard Frame (`1.000 Mbps`) | **On-chip:** strict open-drain `LD_TX_FIFO(od=1)`, MSB-first, live `ACK` slot + EOF; **host-compiled into TX FIFO:** 5-bit bit-stuffing, `CRC-15` | Cycle-by-cycle `!(uio_oe[0] && uio_out[0])`, bit-destuff, `ID=0x123`, `DLC=2`, `DATA=0xA5,0x3C`, independent `CRC-15=0x77D3`, `CRC_DELIM=1`, dominant `ACK` (`MARK 0xAC`), `ACK_DELIM + 7× EOF` |",
            "| 3 | IEEE 802.3 Clause 22 MDIO Read (`2.50 MHz MDC`) | 32-bit loop preamble, `SHIFT_TX`, Hi-Z turnaround (`TA` bit-1 not checked for missing-PHY error), `OUT_SAMPLE` | 32 preamble `1`s, exact 14-bit header `0x18A2` (`ST=01, OP=10, PHY=5, REG=2`), `TA` Hi-Z verified (`uio_oe[0]==0`), PHY response `0x5A3C` captured in two `MARK_SAMPLE` events |",
            "| 4 | Philips I2S 16-bit Stereo TX (`6.25 MHz BCLK`) | 4-byte TX FIFO, `SHIFT_TX` preserving `WS` pin | Exact 1-BCLK `WS`-to-MSB Philips delay on both channels, decoded `L=0x1234`, `R=0xABCD` |",
            "| 5 | WS2812B 1-Wire RGB LED (GRB) | Reserves `uio[7]` as actively driven (`uio_oe[7]=1`) scratch loopback (`loopback_mask=0x80`) for `SHIFT_TX -> SAMPLE -> JZ` | All 24 pulses decoded to `0xA53CF0`, `T0H=400 ns`, `T1H=800 ns`, `T0L/T1L` within spec, final reset pulse `50 µs` (`>= 2500` cycles) |",
            "| 6 | Quad-SPI 4-Bit Nibble TX/RX (`12.50 MHz SCLK`) | Wide 4-pin `OUT`, direction turnaround `OE 0x3F -> 0x30`, multi-pin `SAMPLE` | Two 4-bit TX nibbles match `0xA5`, target returns `0xC9` across two 4-bit RX nibbles matching `MARK_SAMPLE` |",
            "| 7 | SPI + Hardware `CRC-16-CCITT` (`poly=0x1021`, `init=0xFFFF`) | **On-chip HW `CRC-16`** (`OP_CFG_CRC_RX(mode=2)`), TX FIFO, dual `CRC_TO_TX_HI` | 4 payload bytes (`\"1234\"`) + `CRC=0x5349`, independent Verilog CRC-16 residue `0x0000`, on-chip `crc_reg_o == 0x0000` |",
            "",
            "> **Honest encoding boundary:** `CRC-8` (`crc8-tx`) and `CRC-16-CCITT` (`#7` above) compute CRC **in hardware on-chip**. `USB 1.1 LS` (NRZI, 6-bit bit-stuffing, `CRC-5`) and `CAN 2.0A` (5-bit bit-stuffing, `CRC-15`) pre-encode payloads host-side in `tools/protocol_dsl.py` into the 8-byte `TX FIFO` while the ASIC executes cycle-exact dual-lane lockstep / strict open-drain framing and live `ACK` sampling. `WS2812B` reserves `uio[7]` (`oe=1`) for scratch loopback, and `MDIO` releases `MDIO` to Hi-Z during `TA=Z0` without flagging a missing PHY on `TA` bit 1.",
            "",
            "## Reproduce",
            "",
            "```bash",
            "python -m tools.postfab_stretch_eval --md-out docs/evidence/rtl-v31-postfab-stretch-protocols.md",
            "```",
            "",
        ]
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text("\n".join(md_lines), encoding="utf-8")

    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify 7 post-fab stretch protocols on frozen v3.1 RTL")
    parser.add_argument(
        "--vec-out",
        type=Path,
        default=REPO_ROOT / "test" / "postfab_vectors.hex",
        help="Output path for $readmemh vector file",
    )
    parser.add_argument("--md-out", type=Path, help="Optional Markdown report output path")
    parser.add_argument("--json-out", type=Path, help="Optional JSON report output path")
    args = parser.parse_args()

    # Sanity-build before emitting to surface any DSL errors clearly.
    _ = build_all_postfab_programs()
    report = run_postfab_eval(vec_path=args.vec_out, md_out=args.md_out, json_out=args.json_out)
    print(report["pass_line"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
