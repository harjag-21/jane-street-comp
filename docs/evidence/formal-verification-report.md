# Exhaustive Invariant & Formal Harness Verification Report

Exhaustive property checking on `src/protocol_sequencer.v` (via `formal/formal_sequencer.v` under `iverilog -g2012 -Wall`) and independent reference model `SequencerRefModel`. Unbounded SymbiYosys SMT k-induction configuration lives in `formal/sequencer_formal_top.v` + `formal/protocol_sequencer.sby` (executed in CI `formal_smt`).

| Proof / Invariant | Domain Covered | Counterexamples | Status |
|---|---|---|---|
| **1. Open-Drain `SHIFT_TX` Safety** | `4096` (`2,048` `0xE800..0xEFFF` x `{0x00, 0xFF}`) | `0` | PASS |
| **2. Illegal-Opcode Hi-Z Fault Containment** | `4577` (`0xE4xx` + unused `0xE6xx` + `0xFxxx`) | `0` | PASS |
| **3. Cycle-Budget Hi-Z Preemption** | `16` (`0x0..0xF` all opcodes) | `0` | PASS |
| **4. `OP_MARK` / Edge-Capture Collision Isolation** | `255` (`0x01..0xFF` masks) | `0` | PASS |
| **5. `WAIT_EDGE_GUARD` Guard-Abort Safety** | `64` (`8` pins x `2` polarities x `4` edge pins) | `0` | PASS |
| **6. Live RTL Verilog Harness (`formal_sequencer.v`)** | All `6` RTL assertions (`RESET` + `4,096` OD + `4,577` illegal + budget + FIFO + `64` guard) | `0` | PASS |

- **RTL Output:** `PASS: formal_sequencer invariants verified (od=4096 illegal=4577 budget=16 guard=64 fifo=OK)`
