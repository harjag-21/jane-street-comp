# SPDX-License-Identifier: Apache-2.0
"""Post-Freeze Protocol Porting Study: 3 Unplanned Protocols on Frozen v3.1-final RTL.

Compiles 3 distinct protocols added strictly after v3.1-final (79841eb) silicon
freeze using ProtocolDSL (zero bytes changed in src/ or info.yaml):
  1. NEC IR Baseband Pulse-Distance (addr=0x00, cmd=0x45, run_param-scalable)
  2. IEEE 802.3 Manchester 1.000 Mbps Self-Clocked Frame (1010 preamble + 0xA53C)
  3. Microwire 93C46 3-Wire EEPROM Read (active-HIGH CS, odd 9-bit command, 16-bit RX)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.protocol_dsl import ProtocolDSL, ProtocolProgram  # noqa: E402


def build_nec_ir_program(addr: int = 0x00, cmd: int = 0x45) -> ProtocolProgram:
    """NEC IR baseband pulse-distance frame (LSB-first: addr, ~addr, cmd, ~cmd).

    Timing scales with ``run_param``: 1 unit = 7 * (run_param + 1) cycles on
    the 7-word inline wait block (at 50 MHz, ``run_param=4017`` -> 28,126 cyc =
    562.52 us, +0.004% error). Reserves ``uio[7]`` (oe=1) as scratch loopback.
    Baseband envelope only; physical IR LEDs need an external 38 kHz carrier.
    """
    a = addr & 0xFF
    c = cmd & 0xFF
    frame = [a, (~a) & 0xFF, c, (~c) & 0xFF]

    dsl = ProtocolDSL(
        "nec_ir_baseband",
        lane_cfg={"active_lane": 0, "lane0_mask": 0x81, "lane1_mask": 0x00, "loopback_mask": 0x80},
        metadata={
            "protocol": "NEC IR Baseband Pulse-Distance",
            "addr": a,
            "cmd": c,
            "frame_bytes": frame,
            "dsl_source_lines": 22,
        },
    )
    dsl.fifo_push(frame)
    dsl.out(0x00).oe(0x81)
    # 16u AGC mark (16 * 7 = 112 WAIT_PARAM iterations)
    dsl.out(0x01).set_count(0, 112).label("agc").wait_param(0).loop(0, "agc")
    # 8u leader space (8 * 7 = 56 WAIT_PARAM iterations)
    dsl.out(0x00).set_count(0, 56).label("ldr").wait_param(0).loop(0, "ldr")
    # 4 bytes x 8 bits = 32 bits LSB-first (ctr1 = bytes, ctr0 = bits)
    dsl.set_count(1, 4).label("b_loop").load_tx_fifo(lsb=True).set_count(0, 8)
    dsl.label("bit_loop").shift_tx(7, 7, 7, 0, shift=True).sample(7, shift=False)
    # 1u mark (7 * WAIT_PARAM 0)
    dsl.out(0x01)
    for _ in range(7):
        dsl.wait_param(0)
    # Base 1u space (7 * WAIT_PARAM 0)
    dsl.out(0x00)
    for _ in range(7):
        dsl.wait_param(0)
    # Bit '1' adds +2u space (total 3u)
    dsl.jz("bit_done")
    for _ in range(14):
        dsl.wait_param(0)
    dsl.label("bit_done").loop(0, "bit_loop").loop(1, "b_loop")
    # Trailing 1u stop mark + return low
    dsl.out(0x01)
    for _ in range(7):
        dsl.wait_param(0)
    dsl.out(0x00).mark(0x45).halt()
    return dsl.compile(verify=True, run_param=20)


def build_manchester_1mbps_program(
    payload: tuple[int, int] = (0xA5, 0x3C),
    half_cycles: int = 25,
) -> ProtocolProgram:
    """IEEE 802.3 Manchester 1.000 Mbps TX (half_cycles=25 @ 50 MHz).

    Convention: ``0`` = HIGH->LOW mid-bit edge, ``1`` = LOW->HIGH mid-bit edge.
    Sends 4-bit ``1010`` preamble + 16-bit MSB-first payload with exact
    ``half_cycles`` timing across every half-bit (including byte boundaries).
    Reserves ``uio[7]`` (oe=1) as scratch loopback for 1-cycle branching.
    """
    if half_cycles < 10:
        raise ValueError("half_cycles must be >= 10")
    p16 = ((payload[0] & 0xFF) << 8) | (payload[1] & 0xFF)
    packed20 = (0xA << 16) | p16  # 4-bit 1010 preamble + 16-bit payload
    fifo = [(packed20 >> 12) & 0xFF, (packed20 >> 4) & 0xFF, (packed20 << 4) & 0xF0]

    def _emit_man_bit(dsl: ProtocolDSL, tag: str, post_overhead: int, loop_ctr: int | None, loop_tgt: str | None) -> None:
        dsl.shift_tx(7, 7, 7, 0, shift=True).sample(7, shift=False)
        dsl.jz(f"{tag}_z")
        dsl.out(0x00).wait_cycles(half_cycles - 1)
        dsl.out(0x01).wait_cycles(half_cycles - 1 - 1 - post_overhead)  # OUT(1)+JMP(1)+post
        dsl.jmp(f"{tag}_n")
        dsl.label(f"{tag}_z")
        dsl.out(0x01).wait_cycles(half_cycles - 1)
        dsl.out(0x00).wait_cycles(half_cycles - 1 - post_overhead)      # OUT(1)+post
        dsl.label(f"{tag}_n")
        if loop_ctr is not None and loop_tgt is not None:
            dsl.loop(loop_ctr, loop_tgt)

    dsl = ProtocolDSL(
        "manchester_1mbps",
        lane_cfg={"active_lane": 0, "lane0_mask": 0x81, "lane1_mask": 0x00, "loopback_mask": 0x80},
        metadata={
            "protocol": "Manchester 1.000 Mbps (4b Pre + 16b Data)",
            "preamble_hex": 0xA,
            "payload_16": p16,
            "half_cycles": half_cycles,
            "dsl_source_lines": 22,
        },
    )
    dsl.fifo_push(fifo)
    dsl.out(0x00).oe(0x81)
    dsl.wait_cycles(half_cycles)
    # 2 full bytes (16 bits), zero-jitter byte seam via separate bit-7 emission
    dsl.set_count(1, 2).label("b_loop").load_tx_fifo(lsb=False).set_count(0, 7)
    dsl.label("i_bit")
    _emit_man_bit(dsl, "i", post_overhead=4, loop_ctr=0, loop_tgt="i_bit")  # LOOP0+SHIFT+SAMPLE+JZ
    _emit_man_bit(dsl, "e", post_overhead=6, loop_ctr=1, loop_tgt="b_loop")  # LOOP1+LD+SET+SHIFT+SAMPLE+JZ
    # Final 4 tail bits (LSB nibble of payload)
    dsl.load_tx_fifo(lsb=False).set_count(0, 4).label("t_bit")
    _emit_man_bit(dsl, "t", post_overhead=4, loop_ctr=0, loop_tgt="t_bit")
    dsl.out(0x00).mark(0x1E).halt()
    return dsl.compile(verify=True)


def build_microwire_93c46_read_program(
    addr6: int = 0x15,
    half_cycles: int = 10,
) -> ProtocolProgram:
    """Microwire 93C46 3-Wire EEPROM Read (active-HIGH CS, odd 9-bit command, 16-bit RX).

    Pin map: ``CS = uio[0]`` (active HIGH), ``SK = uio[1]``, ``DI = uio[2]``, ``DO = uio[3]``.
    Command: ``Start(1) + OP(10 READ) + A[5:0]`` = 9 bits MSB-first.
    """
    if half_cycles < 3:
        raise ValueError("half_cycles must be >= 3")
    cmd9 = (0b110 << 6) | (addr6 & 0x3F)
    b0 = (cmd9 >> 1) & 0xFF
    b1 = (cmd9 & 0x1) << 7

    dsl = ProtocolDSL(
        "microwire_93c46_read",
        lane_cfg={"active_lane": 0, "lane0_mask": 0x07, "lane1_mask": 0x00, "loopback_mask": 0x00},
        metadata={
            "protocol": "Microwire 93C46 Read (Active-HIGH CS, 9b cmd)",
            "addr6": addr6 & 0x3F,
            "cmd9": cmd9,
            "half_cycles": half_cycles,
            "dsl_source_lines": 25,
        },
    )
    dsl.out(0x00).oe(0x07)  # Drive CS, SK, DI; DO=uio[3] input
    dsl.wait_cycles(half_cycles)
    dsl.out(0x01)           # CS=1 (active HIGH!)
    dsl.wait_cycles(half_cycles)
    # 8 MSBs of 9-bit command (preserves CS=1 on uio[0])
    dsl.load_tx(b0, lsb=False).set_count(0, 8).label("cmd8")
    dsl.shift_tx(2, 2, 1, 0, shift=False).wait_cycles(half_cycles - 1)
    dsl.shift_tx(2, 2, 1, 1, shift=True).wait_cycles(half_cycles - 2)
    dsl.loop(0, "cmd8")
    # 9th command bit (LSB of addr6)
    dsl.load_tx(b1, lsb=False)
    dsl.shift_tx(2, 2, 1, 0, shift=False).wait_cycles(half_cycles - 1)
    dsl.shift_tx(2, 2, 1, 1, shift=True).wait_cycles(half_cycles - 1)
    # Dummy 0 clock pulse (93C46 pulls DO=0 during dummy bit)
    dsl.out(0x01).wait_cycles(half_cycles - 1).out(0x03).wait_cycles(half_cycles - 1)
    # Read DATA[15:8] on rising SK edge
    dsl.set_count(0, 8).label("rx_hi")
    dsl.out(0x01).wait_cycles(half_cycles - 1)
    dsl.out_sample(0x03, 3, shift=True).wait_cycles(half_cycles - 2)
    dsl.loop(0, "rx_hi").mark_sample()
    # Read DATA[7:0] on rising SK edge
    dsl.set_count(0, 8).label("rx_lo")
    dsl.out(0x01).wait_cycles(half_cycles - 1)
    dsl.out_sample(0x03, 3, shift=True).wait_cycles(half_cycles - 2)
    dsl.loop(0, "rx_lo").mark_sample()
    # Deassert active-HIGH CS
    dsl.out(0x00).halt()
    return dsl.compile(verify=True)


def build_all_unseen_programs() -> Dict[str, ProtocolProgram]:
    return {
        "nec_ir_baseband": build_nec_ir_program(),
        "manchester_1mbps": build_manchester_1mbps_program(),
        "microwire_93c46_read": build_microwire_93c46_read_program(),
    }


def emit_unseen_hex(out_path: Path) -> Dict[str, ProtocolProgram]:
    progs = build_all_unseen_programs()
    mem = [0] * 256  # 3x64 imem + 32 fifo + 32 meta
    order = ["nec_ir_baseband", "manchester_1mbps", "microwire_93c46_read"]
    for slot, key in enumerate(order):
        for i, w in enumerate(progs[key].words):
            mem[slot * 64 + i] = w & 0xFFFF
    # TX FIFO bytes: nec @ 192..195, manchester @ 200..202
    for i, b in enumerate(progs["nec_ir_baseband"].tx_fifo):
        mem[192 + i] = b & 0xFF
    for i, b in enumerate(progs["manchester_1mbps"].tx_fifo):
        mem[200 + i] = b & 0xFF
    # Metadata @ 224..
    nec_m = progs["nec_ir_baseband"].metadata
    man_m = progs["manchester_1mbps"].metadata
    mw_m = progs["microwire_93c46_read"].metadata
    mem[224] = progs["nec_ir_baseband"].word_count
    mem[225] = len(progs["nec_ir_baseband"].tx_fifo)
    for i in range(4):
        mem[226 + i] = nec_m["frame_bytes"][i]
    mem[230] = progs["manchester_1mbps"].word_count
    mem[231] = len(progs["manchester_1mbps"].tx_fifo)
    mem[232] = man_m["payload_16"]
    mem[233] = progs["microwire_93c46_read"].word_count
    mem[234] = mw_m["cmd9"]

    lines = ["// Auto-generated by tools/unseen_protocol_challenge.py --emit-hex. Do not edit by hand."]
    for slot, key in enumerate(order):
        lines.append(f"// slot {slot} ({slot*64}..{slot*64+63}): {key} ({progs[key].word_count} words)")
        for i in range(64):
            lines.append(f"{mem[slot*64 + i]:04x}")
    lines.append("// TX FIFO slots (192..223)")
    for i in range(192, 224):
        lines.append(f"{mem[i]:04x}")
    lines.append("// Lengths and golden expectations (224..255)")
    for i in range(224, 256):
        lines.append(f"{mem[i]:04x}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return progs


def run_unseen_eval(
    *,
    vec_path: Path,
    md_out: Path | None = None,
    json_out: Path | None = None,
) -> Dict[str, Any]:
    progs = emit_unseen_hex(vec_path)
    with tempfile.TemporaryDirectory(prefix="unseen_eval_") as tmpdir:
        vvp_path = Path(tmpdir) / "tb_unseen_protocols.vvp"
        comp = subprocess.run(
            [
                "iverilog", "-g2012", "-Wall", "-s", "tb_unseen_protocols",
                "-o", str(vvp_path),
                str(ROOT_DIR / "src" / "project.v"),
                str(ROOT_DIR / "src" / "protocol_sequencer.v"),
                str(ROOT_DIR / "test" / "tb_unseen_protocols.v"),
            ],
            capture_output=True, text=True, check=False,
        )
        diag = (comp.stdout + comp.stderr).strip()
        if comp.returncode != 0 or diag:
            raise RuntimeError(f"iverilog failed or warned (rc={comp.returncode}):\n{diag}")
        sim = subprocess.run(
            ["vvp", str(vvp_path), f"+VEC={vec_path}"],
            capture_output=True, text=True, check=False,
        )
        sim_out = sim.stdout.strip()
        if sim.returncode != 0 or "PASS:" not in sim_out:
            raise RuntimeError(f"tb_unseen_protocols failed (rc={sim.returncode}):\n{sim_out}\n{sim.stderr}")

    ok_lines = [ln.strip() for ln in sim_out.splitlines() if ln.startswith("OK [")]
    pass_line = next(ln.strip() for ln in sim_out.splitlines() if ln.startswith("PASS:"))
    report = {
        "schema_version": "1.0",
        "frozen_rtl_commit": "79841eb",
        "protocol_count": 3,
        "iverilog_wall_warnings": 0,
        "pass_line": pass_line,
        "ok_lines": ok_lines,
        "programs": {k: v.to_dict() for k, v in progs.items()},
    }
    if md_out is not None:
        rows = [
            "| Protocol | DSL Lines | Words / 64 | TX FIFO (B) | Safety Verdict | Key Honest Notes |",
            "|---|---:|---:|---:|---|---|",
            f"| **NEC IR Baseband** | `~22` | `{progs['nec_ir_baseband'].word_count}` | `4` | `{progs['nec_ir_baseband'].safety['verdict']}` | `run_param`-scalable (`4017` -> `562.52 µs`, `+0.004%` @ `50 MHz`); baseband envelope (needs external 38 kHz IR carrier); drives `uio[7]` scratch loopback |",
            f"| **Manchester `1.000 Mbps`** | `~20` | `{progs['manchester_1mbps'].word_count}` | `3` | `{progs['manchester_1mbps'].safety['verdict']}` | IEEE 802.3 bi-phase (`25` cyc/half-bit @ `50 MHz`); drives `uio[7]` scratch loopback |",
            f"| **Microwire `93C46` Read** | `~25` | `{progs['microwire_93c46_read'].word_count}` | `0` | `{progs['microwire_93c46_read'].safety['verdict']}` | Active-HIGH `CS`, odd 9-bit command (`0x195`), dummy `0` bit, 16-bit read (`0xBEEF`) |",
        ]
        md_lines = [
            "# Post-Freeze Protocol Porting Study (3 Unplanned Protocols)",
            "",
            "To test whether the frozen `v3.1-final` microsequencer (`79841eb`) cleanly handles "
            "genuinely distinct protocol styles never targeted during RTL design, 3 additional "
            "protocols were authored in `tools/protocol_dsl.py` with **zero bytes changed in `src/` or `info.yaml`**:",
            "",
            "- **Pulse-distance timing:** NEC IR baseband (`9 ms` / `4.5 ms` leader + `1u`/`3u` bit encoding).",
            "- **Self-clocked bi-phase coding:** IEEE 802.3 Manchester (`1.000 Mbps`, no separate clock pin).",
            "- **Active-HIGH CS + odd bit-length command:** Microwire `93C46` 3-wire EEPROM (9-bit command + dummy `0` + 16-bit read).",
            "",
            "> **Honest framing:** Because these were authored by the project team (not an external blind evaluator), "
            "this is framed as a **post-freeze porting study** rather than an independent blind benchmark.",
            "",
            "## Compiled Footprint & Safety",
            "",
            *rows,
            "",
            "## Independent Pin-Level Verilog Decoder Output",
            "",
            "```text",
            *ok_lines,
            pass_line,
            "```",
            "",
            "## Reproduce",
            "",
            "```bash",
            "python -m tools.unseen_protocol_challenge --md-out docs/evidence/unseen-protocol-challenge.md",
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
    parser = argparse.ArgumentParser(description="Compile and verify 3 post-freeze unplanned protocols")
    parser.add_argument("--vec-out", type=Path, default=ROOT_DIR / "test" / "unseen_vectors.hex")
    parser.add_argument("--md-out", type=Path)
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()
    rep = run_unseen_eval(vec_path=args.vec_out, md_out=args.md_out, json_out=args.json_out)
    print(rep["pass_line"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
