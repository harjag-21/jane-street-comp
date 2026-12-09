# v3.0 Randomized ISA Differential Testing Report

Compared `src/protocol_sequencer.v` cycle-by-cycle against independent Python ISA reference model `SequencerRefModel` across **150** reproducible programs (**179,708** simulated clock cycles).

- **Cycle, CRC/LFSR, Mailbox, & FIFO Mismatches:** **`0`** (`0` tolerated)
- **Opcodes Executed (`16/16`):** `0x0, 0x1, 0x2, 0x3, 0x4, 0x5, 0x6, 0x7, 0x8, 0x9, 0xA, 0xB, 0xC, 0xD, 0xE, 0xF`

| Boundary / Branch Feature | Observed Count |
|---|---|
| `JZ` taken / not taken | 135 / 168 |
| `LOOP` taken / fallthrough (`cnt=1` / `cnt=0`) | 73 / 73 / 1 |
| `SAMPLE` shift / `no_shift=1` | 191 / 215 |
| `OUT_SAMPLE` shift / `no_shift=1` | 189 / 165 |
| `MARK` immediate / `MARK_SAMPLE` | 221 / 200 |
| `LD_TX` / `LD_TX_OD` (MSB / LSB / open-drain) | 36 / 41 / 37 |
| `SHIFT_TX` setup / shift-only / shift+sample / open-drain | 80 / 11 / 72 / 25 |
| `CMP_EQ` / `WAIT_EDGE_GUARD` / `LD_TX_FIFO` | 78 / 51 / 6 |
| Hardware CRC & LFSR ops / Mailbox & trigger ops | 43 / 26 |
| `rx_lsb_first` seeds | 26 |
| `WAIT(0)` / `WAIT(4095)` | 64 / 1 |
| `WAIT_PARAM(0)` / saturated `0xFFF` | 20 / 17 |
| `WAIT_EDGE` immediate hit / delayed hit / timeout | 198 / 180 / 39 |
| Event FIFO overflow cycles (`>8` `MARK`s) | 31132 |
| `HALT(keep_oe=0)` / `HALT(keep_oe=1)` | 69 / 55 |
| Illegal opcode (`0xF` + reserved `0xE`) `ENG_FAULT` + Hi-Z (`uio_oe=0`) | 14 (reserved `0xE`: 8) |
| `cmd_halt` mid-run abort (on `OP_MARK`) | 2 (1) |
| `WAIT_PARAM2` (`cmd_param2`) / 2-FF sync seeds | 156 / 36 |
| Cycle-budget timeouts / edge-capture seeds (`OP_MARK` collisions) | 10 / 29 (68) |
