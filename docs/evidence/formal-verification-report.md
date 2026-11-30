# Exhaustive Invariant & Formal Harness Verification Report

Exhaustive property checking on `src/protocol_sequencer.v` (via `formal/formal_sequencer.v` under `iverilog -g2012 -Wall`) and independent reference model `SequencerRefModel`.

| Proof / Invariant | Domain Covered | Counterexamples | Status |
|---|---|---|---|
| **1. Open-Drain `SHIFT_TX` Safety** | `4096` (`2,048` `0xE800..0xEFFF` x `{0, 1}`) | `0` | PASS |
| **2. Illegal-Opcode Hi-Z Fault Containment** | `5120` (`0xE400..0xE7FF` + `0xF000..0xFFFF`) | `0` | PASS |
| **3. Cycle-Budget Hi-Z Preemption** | `16` (`0x0..0xF` all opcodes) | `0` | PASS |
| **4. `OP_MARK` / Edge-Capture Collision Isolation** | `255` (`0x01..0xFF` masks) | `0` | PASS |
| **5. Live RTL Verilog Harness (`formal_sequencer.v`)** | All `5` RTL assertions (`RESET` + above `4`) | `0` | PASS |

- **RTL Output:** `PASS: formal_sequencer invariants verified (od=2048 illegal=5120 budget=16 fifo=OK)`
