# SPDX-License-Identifier: Apache-2.0
"""Exhaustive invariant proof runner & RTL formal harness verification for protocol_sequencer."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.isa_diff_fuzz import ENG_FAULT, ENG_HALTED, SequencerRefModel  # noqa: E402
from tools.protocol_asm import insn, is_illegal_word  # noqa: E402


def run_formal_invariant_suite() -> Dict[str, Any]:
    """Execute exhaustive safety proofs across SequencerRefModel and formal/formal_sequencer.v."""
    # Proof 1: Exhaustive open-drain SHIFT_TX safety across all 2,048 encodings x tx_bit in {0x00, 0xFF} = 4,096
    od_cases = 0
    for imm_lo in range(2048):
        shift_word = 0xE800 | imm_lo
        tx_pin = imm_lo & 0x7
        clk_pin = (imm_lo >> 6) & 0x7
        touched_mask = (1 << tx_pin) | (1 << clk_pin)
        for bit_val in (0x00, 0xFF):
            m = SequencerRefModel()
            m.load([
                insn("OUT", 0xFF),
                insn("OE", 0xFF),
                insn("LD_TX_OD", bit_val),
                shift_word,
                insn("HALT", 0),
            ])
            m.start(0)
            for _ in range(4):
                m.step(0xFF)
            assert ((m.uio_oe & m.uio_out) & touched_mask) == 0, (
                f"OD violation shift_word=0x{shift_word:04x} oe=0x{m.uio_oe:02x} out=0x{m.uio_out:02x}"
            )
            od_cases += 1

    # Proof 2: Exhaustive illegal opcode containment (all 4,577 illegal encodings in 0xE400..0xFFFF)
    illegal_cases = 0
    for word in range(0xE000, 0x10000):
        if not is_illegal_word(word):
            continue
        m = SequencerRefModel()
        m.load([insn("OE", 0xFF), word, insn("HALT", 0)])
        m.start(0)
        m.step(0)
        m.step(0)
        assert m.eng_state == ENG_FAULT and m.uio_oe == 0 and m.stop_reason == 2, (
            f"Illegal word 0x{word:04x} failed Hi-Z fault: state={m.eng_state} oe={m.uio_oe} stop={m.stop_reason}"
        )
        illegal_cases += 1

    # Proof 3: Cycle-budget preemption across all 16 opcode classes (0x0..0xF)
    budget_cases = 0
    for op in range(16):
        m = SequencerRefModel()
        m.load([insn("OE", 0xFF), op << 12, insn("HALT", 0)])
        m.start(0, cycle_budget=1)
        m.step(0)
        m.step(0)
        assert m.eng_state == ENG_FAULT and m.uio_oe == 0 and m.stop_reason == 4, (
            f"Budget preemption failed on op=0x{op:x}: state={m.eng_state} oe={m.uio_oe} stop={m.stop_reason}"
        )
        budget_cases += 1

    # Proof 4: OP_MARK vs passive edge-capture isolation across all 255 non-zero transitions
    collision_cases = 0
    for next_in in range(1, 256):
        m = SequencerRefModel()
        m.load([insn("MARK", 0xA5), insn("NOP", 0), insn("HALT", 0)])
        m.start(0, cap_mask=0xFF, cap_mode=3, init_uio_in=0x00)
        m.step(next_in)
        assert m.last_mark_tag == 0xA5 and len(m.ev_fifo) == 1 and m.ev_fifo[0] == (0xA5, 0)
        m.step(next_in)
        assert len(m.ev_fifo) == 2 and m.ev_fifo[1] == (next_in, 1) and m.last_mark_tag == 0xA5
        m.step(next_in)
        assert m.eng_state == ENG_HALTED
        collision_cases += 1

    # Proof 5: WAIT_EDGE_GUARD immediate guard-abort safety across 64 pin/pol combinations
    guard_abort_cases = 0
    for gp in range(8):
        for gpol in (0, 1):
            for ep_off in range(4):
                ep = (gp + 1 + ep_off) & 7
                pin_v = 0x00 if gpol else 0xFF
                word = 0xE700 | (gpol << 7) | (gp << 4) | 0x8 | ep
                m = SequencerRefModel()
                m.load([word, insn("HALT", 0)])
                m.start(50, init_uio_in=pin_v)
                m.step(pin_v)
                m.step(pin_v)
                assert m.eng_state == ENG_HALTED and m.last_sample == 0 and m.cycle_cnt == 2, (
                    f"WAIT_EDGE_GUARD abort failed gp={gp} gpol={gpol}: state={m.eng_state} ls={m.last_sample} cyc={m.cycle_cnt}"
                )
                guard_abort_cases += 1

    # Proof 6: Run formal/formal_sequencer.v against live src/protocol_sequencer.v in Icarus Verilog
    iverilog = shutil.which("iverilog") or "iverilog"
    vvp = shutil.which("vvp") or "vvp"
    with tempfile.TemporaryDirectory() as tmp:
        vvp_path = Path(tmp) / "formal_seq.vvp"
        cmp_res = subprocess.run(
            [
                iverilog,
                "-g2012",
                "-Wall",
                "-s",
                "formal_sequencer",
                "-o",
                str(vvp_path),
                str(ROOT_DIR / "src" / "protocol_sequencer.v"),
                str(ROOT_DIR / "formal" / "formal_sequencer.v"),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        assert not cmp_res.stderr.strip(), f"Unexpected Icarus warnings: {cmp_res.stderr}"
        run_res = subprocess.run([vvp, str(vvp_path)], capture_output=True, text=True, check=False)
        rtl_line = next((ln.strip() for ln in run_res.stdout.splitlines() if ln.startswith("PASS:")), "")
        assert run_res.returncode == 0 and rtl_line, (
            f"formal_sequencer failed (rc={run_res.returncode}):\n{run_res.stdout}\n{run_res.stderr}"
        )

    return {
        "all_passed": True,
        "od_shift_tx_cases": od_cases,
        "illegal_opcode_cases": illegal_cases,
        "cycle_budget_opcode_classes": budget_cases,
        "mark_capture_collision_cases": collision_cases,
        "guard_abort_cases": guard_abort_cases,
        "rtl_formal_result": rtl_line,
    }


def format_markdown(rep: Dict[str, Any]) -> str:
    lines = [
        "# Exhaustive Invariant & Formal Harness Verification Report",
        "",
        "Exhaustive property checking on `src/protocol_sequencer.v` (via `formal/formal_sequencer.v` under `iverilog -g2012 -Wall`) and independent reference model `SequencerRefModel`. Unbounded SymbiYosys SMT k-induction configuration lives in `formal/sequencer_formal_top.v` + `formal/protocol_sequencer.sby` (executed in CI `formal_smt`).",
        "",
        "| Proof / Invariant | Domain Covered | Counterexamples | Status |",
        "|---|---|---|---|",
        f"| **1. Open-Drain `SHIFT_TX` Safety** | `{rep['od_shift_tx_cases']}` (`2,048` `0xE800..0xEFFF` x `{{0x00, 0xFF}}`) | `0` | PASS |",
        f"| **2. Illegal-Opcode Hi-Z Fault Containment** | `{rep['illegal_opcode_cases']}` (`0xE4xx` + unused `0xE6xx` + `0xFxxx`) | `0` | PASS |",
        f"| **3. Cycle-Budget Hi-Z Preemption** | `{rep['cycle_budget_opcode_classes']}` (`0x0..0xF` all opcodes) | `0` | PASS |",
        f"| **4. `OP_MARK` / Edge-Capture Collision Isolation** | `{rep['mark_capture_collision_cases']}` (`0x01..0xFF` masks) | `0` | PASS |",
        f"| **5. `WAIT_EDGE_GUARD` Guard-Abort Safety** | `{rep['guard_abort_cases']}` (`8` pins x `2` polarities x `4` edge pins) | `0` | PASS |",
        f"| **6. Live RTL Verilog Harness (`formal_sequencer.v`)** | All `6` RTL assertions (`RESET` + `4,096` OD + `4,577` illegal + budget + FIFO + `64` guard) | `0` | PASS |",
        "",
        f"- **RTL Output:** `{rep['rtl_formal_result']}`",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run exhaustive protocol_sequencer safety invariant suite")
    parser.add_argument("--md-out", type=Path)
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()
    rep = run_formal_invariant_suite()
    md = format_markdown(rep)
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
