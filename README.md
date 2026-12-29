# Timing Boundary Explorer (`tt_um_harjag_21_timing_explorer`)

**Author:** Hardik Jagga (`harjag-21`) · **Target:** Jane Street Protocol Emulator ASIC Competition — Tiny Tapeout IHP 130 nm CMOS5L (`8×4` tiles, deadline `2027-01-18`) · **Frozen Silicon:** `v3.1-final` (`79841eb`)

> A **dual-lane, post-fab reprogrammable protocol laboratory and autonomous timing-boundary explorer** — featuring two synchronized `64 × 16` microsequencers, a wired-AND crossbar, an on-chip **1D / 2D / BER bathtub scanner**, a **32-entry RLE logic analyzer**, **SymbiYosys SMT proofs**, and **22 verified protocol configurations** (including **7 unplanned zero-RTL-change stretch protocols** compiled via `ProtocolDSL`).

**[Live Interactive 3D GDS Viewer](https://harjag-21.github.io/jane-street-comp/)** · **[Full Submission Write-Up](docs/SUBMISSION_WRITEUP.md)** · **[7/7 Post-Fab Stretch Report](docs/evidence/rtl-v31-postfab-stretch-protocols.md)** · **[Post-PnR Signoff](docs/evidence/rtl-v3-postpnr-timing-power-signoff.md)** · **[Formal Report](docs/evidence/formal-verification-report.md)**

<p align="center">
  <a href="https://harjag-21.github.io/jane-street-comp/">
    <img src="assets/gds_render_preview.jpg" alt="Hardened IHP SG13CMOS5L 8x4 GDS Render (click for interactive 3D viewer)" width="760">
  </a>
</p>

---

## Architecture at a Glance

```mermaid
flowchart LR
    Host["Host PC / MCU<br/>(ProtocolDSL + CLI)"] -->|"UART 8N1 CRC-8/07<br/>ui_in[0] / uo_out[0]"| Ctrl["Control FSM<br/>0x10..0x27<br/>(src/project.v)"]
    Ctrl --> L0["Lane 0 Sequencer<br/>64x16 | 8B TX FIFO<br/>CRC-8/16/Par + LFSR"]
    Ctrl --> L1["Lane 1 Sequencer<br/>64x16 | 8B TX FIFO<br/>CRC-8/16/Par + LFSR"]
    Ctrl --> Scan["Autonomous Scanner<br/>1D (32) | 2D (16x32)<br/>BER (64x255) | 32-entry LA"]
    L0 <-->|"1B Mailbox +<br/>Peer Trigger"| L1
    L0 --> Xbar["Wired-AND Crossbar<br/>cfg_lane0/1_mask + loopback"]
    L1 --> Xbar
    Xbar --> Pins["uio[7:0]"]
    Xbar --> Scan
```

## Silicon & Verification Scorecard (`v3.1-final` / `79841eb` · Hardened `97f09bf`)

| Category | Result | Evidence |
|---|---|---|
| **Process & Area** | IHP SG13CMOS5L `8×4` · `47,233` stdcells (`4,402` seq, `6,565` hold buf) · **`56.76%`** util · `3.394 m` wire | [`rtl-v3-hardened-metrics.json`](docs/evidence/rtl-v3-hardened-metrics.json) |
| **Multi-Corner Timing** | **`70.89 MHz` slow** (`+5.89 ns`) · **`112.22 MHz` typ** (`+11.09 ns`) · **`163.11 MHz` fast** r2r / **`+157.6 ps` hold** | [`rtl-v3-postpnr-timing-power-signoff.md`](docs/evidence/rtl-v3-postpnr-timing-power-signoff.md) |
| **Power & IR Drop** | `19.286 mW` @ `50 MHz` (`nom_typ`) · `0.338 mV` VPWR / `0.244 mV` VGND · `0` PG vio | [`rtl-v3-postpnr-timing-power-signoff.md`](docs/evidence/rtl-v3-postpnr-timing-power-signoff.md) |
| **Physical & Precheck** | **`0`** lint · **`0`** setup/hold/route-DRC/Magic-DRC/overlap/LVS/antenna · Precheck **`10/10` ✅** · 3D viewer ✅ | CI `gds` `52257814780` (non-blocking: `24` slow/`0` typ/`0` fast slew, `2` cap, `19` fanout) |
| **Formal Proofs** | SymbiYosys + Z3: **bounded BMC (depth 15) + unbounded k-induction** PASS on `protocol_sequencer.v`; `6/6` exhaustive invariants | [`formal-verification-report.md`](docs/evidence/formal-verification-report.md) |
| **Simulation & Fuzz** | **`16/16`** Cocotb RTL · **`16/16`** functional GL *(no SDF)* · **`5/5`** `-Wall` benches · **`150`-seed `0`-mismatch** diff fuzz (`179,708` cyc) · **`13/13`** contract audit | [`rtl-phase4-isa-diff-report.md`](docs/evidence/rtl-phase4-isa-diff-report.md) |
| **Post-Fab Flexibility** | **`22` verified configs** (`15` core/v2/v3 + **`7/7` zero-RTL-change stretch protocols** on frozen `79841eb` GDS) | [`rtl-v31-postfab-stretch-protocols.md`](docs/evidence/rtl-v31-postfab-stretch-protocols.md) |

<p align="center">
  <img src="docs/evidence/rtl-v3-bathtub-crossbar.png" alt="Hardware BER Bathtub and Zero-External-Hardware Crossbar 2D Self-Test" width="760">
</p>

*Figure: Simulated 384-trial hardware BER bathtub curve (`94/290` pass/fail, `73` UART frames) and zero-external-hardware crossbar 2D self-test (`44/52`) — see [`rtl-v3-ber-bathtub-report.md`](docs/evidence/rtl-v3-ber-bathtub-report.md) and [`rtl-v3-dual-lane-report.md`](docs/evidence/rtl-v3-dual-lane-report.md).*

## 22 Verified Protocol Configurations (Zero Hardcoded Protocol Blocks)

| Group | Verified Configurations | Key Hardware Features |
|---|---|---|
| **Core & v2/v3 (`15`)** | `UART TX` (1B/multi), `UART RX` (2D eye), `SPI Mode 0/1/2/3`, `SPI Target Responder`, `SPI Flash Target` (`JEDEC 0x9F`), `I²C Controller` (100k / 385k Fast + stretch), `I²C Target Addr`, `IEEE 1149.1 JTAG`, `ARM SWD`, `PS/2 RX`, `1-Wire`, `CRC-8 TX` | On-chip `LD_TX`/`LD_TX_OD`/`SHIFT_TX`, `WAIT_PARAM`/`WAIT_PARAM2`, `WAIT_EDGE`, `WAIT_EDGE_GUARD`, `CMP_EQ`, **HW `CRC-8`** |
| **Post-Fab Stretch (`7`, frozen `v3.1-final`)** | **`USB 1.1 LS`** (`1.515 Mbps`, dual-lane `D+/D-`, `CRC-5` res `0x0C`, `SE0=66 cyc`, `J=33 cyc`), **`CAN 2.0A`** (`1.000 Mbps`, strict OD, `CRC-15=0x77D3`, live `ACK`), **`IEEE 802.3 MDIO`** (`2.50 MHz`, 32b pre, Hi-Z `TA`), **`Philips I2S`** (`6.25 MHz`, 1-BCLK `WS` delay), **`WS2812B`** (`T0H=400ns`, `T1H=800ns`, `50 µs` reset), **`Quad-SPI`** (4-wide nibble TX/RX), **`SPI + HW CRC-16-CCITT`** (`0x5349`, res `0x0000`) | On-chip `OP_START_DUAL(3)`, `LD_TX_FIFO(od=1)`, dual `CRC_TO_TX_HI` (**HW `CRC-16`**), `uio[7]` driven scratch loopback (`WS2812B`). *Note:* `USB LS` NRZI/6-bit stuff/`CRC-5` & `CAN 2.0A` 5-bit stuff/`CRC-15` are **host-compiled into the TX FIFO** and streamed cycle-exact by the ASIC. **0 bytes changed in `src/` or `info.yaml`.** |

## Declarative `ProtocolDSL` (`tools/protocol_dsl.py`)

Write readable protocol builders that compile straight to `64 × 16` machine words and run `verify_program_safety` + `analyze_timing_bounds` before touching UART:

```python
from tools.protocol_dsl import ProtocolDSL, can_bit_stuff, pack_bits_msb

# Build a 1.000 Mbps CAN 2.0A frame (strict open-drain enforced on every reachable path)
dsl = ProtocolDSL("custom_od_tx", open_drain=(0,))
dsl.fifo_push(pack_bits_msb(can_bit_stuff([0, 0, 1, 0, 0, 0, 1, 1, 0, 0, 0, 1, 0, 0, 0])))
dsl.out(0x00).oe(0x00).wait_cycles(50).load_tx_fifo(open_drain=True).set_count(0, 8)
dsl.label("bit").shift_tx(0, 0, 0, 0).wait_cycles(48).loop(0, "bit")
dsl.oe(0x00).wait_cycles(49).mark(0xAC).halt()
prog = dsl.compile(verify=True)  # compiles + runs verify_program_safety + timing bounds
print(f"{prog.word_count}/64 words | {prog.safety['verdict']} | {prog.bounds['min_cycles']} cyc")
```

## 3-Command Quickstart

**Prerequisites:** Icarus Verilog (`iverilog >= 12`), GNU `make`, Python `3.11+` (`tools/` and `experiments/` use stdlib only; `pyserial` only for `--port` hardware UART).

```bash
# 1. Compile all 7 post-fab stretch protocols & verify via independent pin-level Verilog decoders
python -m tools.postfab_stretch_eval --md-out docs/evidence/rtl-v31-postfab-stretch-protocols.md

# 2. Run all host unit tests (tools 16/16 incl. DSL/postfab + experiments 15/15)
python -m unittest discover -s tools -v && python -m unittest discover -s experiments -v

# 3. Run the end-to-end dual-lane BER bathtub + crossbar + showcase demos
python experiments/v3_flagship_eval.py && python tools/run_showcase.py --md-out docs/evidence/SHOWCASE_WALKTHROUGH.md
```

<details>
<summary><b>Full Reproduction Commands, Standalone Benches & Version Provenance</b></summary>

```bash
# All 5 standalone iverilog -g2012 -Wall benches (expect 0 warnings + ^PASS:)
iverilog -g2012 -Wall -s tb_v1_sequencer -o sim_seq.vvp src/protocol_sequencer.v test/tb_v1_sequencer.v && vvp sim_seq.vvp
iverilog -g2012 -Wall -s tb_jtag_tap -o sim_jtag.vvp src/project.v src/protocol_sequencer.v test/jtag_tap_model.v test/tb_jtag_tap.v && vvp sim_jtag.vvp
iverilog -g2012 -Wall -s formal_sequencer -o sim_formal.vvp src/protocol_sequencer.v formal/formal_sequencer.v && vvp sim_formal.vvp
iverilog -g2012 -Wall -s tb_fpga_artix7 -o sim_fpga.vvp src/protocol_sequencer.v src/project.v fpga/artix7/tt_artix7_top.v test/tb_fpga_artix7.v && vvp sim_fpga.vvp
iverilog -g2012 -Wall -s tb_postfab_protocols -o sim_pf.vvp src/project.v src/protocol_sequencer.v test/tb_postfab_protocols.v && vvp sim_pf.vvp +VEC=test/postfab_vectors.hex

# Formal invariants, contract audit, ISA diff fuzz, I2C audit, signoff & CLI tools
python tools/formal_invariants.py --md-out docs/evidence/formal-verification-report.md
python tools/contract_audit.py
python tools/isa_diff_fuzz.py --seeds 150 --md-out docs/evidence/rtl-phase4-isa-diff-report.md
python tools/i2c_timing_audit.py --md-out docs/evidence/rtl-phase4-i2c-timing-audit.md
python tools/postpnr_signoff_report.py --metrics docs/evidence/rtl-v3-hardened-metrics.json --md-out docs/evidence/rtl-v3-postpnr-timing-power-signoff.md
python tools/timing_explorer.py verify --example i2c-multibyte --param 62 --od-pins 0,1
python tools/timing_explorer.py dual-demo --sim --mode selftest-ber
python tools/timing_explorer.py la-capture --sim --example spi-multibyte --md-out docs/evidence/rtl-v3-la-capture.md
python experiments/autonomous_scan_eval.py
```

- **Key docs:** [SUBMISSION_WRITEUP.md](docs/SUBMISSION_WRITEUP.md) · [PROGRAMMABLE_ENGINE_ARCHITECTURE.md](docs/PROGRAMMABLE_ENGINE_ARCHITECTURE.md) · [COMPETITION_PLAN_AND_EVIDENCE.md](docs/COMPETITION_PLAN_AND_EVIDENCE.md) · [info.md](docs/info.md) · [SHOWCASE_WALKTHROUGH.md](docs/evidence/SHOWCASE_WALKTHROUGH.md)
- **Hardened provenance:**
  - **`v3.1-final` (`master` @ `79841eb`, RTL `97f09bf`):** `docs` `52322561324`, `test` `52322561348`, `gds` `52322561309` (branch `52257814672`/`52257814669`/`52257814780`) — `70.89 MHz` slow, `+157.6 ps` fast hold, `16/16` RTL & functional GL, `10/10` precheck, SymbiYosys `bmc`/`prove`.
  - **`v3.0-final` (`1a5a5fa`, RTL `404f3d8`):** preserved fallback (`63.18 MHz` slow, `+152.9 ps` hold, `15/15` RTL/GL).
  - **`v2.0-final` (`412e6d0`, RTL `46d86cf`):** preserved fallback (`94.75 MHz` slow, `25.95%` util, `11/11` RTL/GL).

</details>

## Honest Scope Limits & AI Disclosure

- **Simulation vs silicon:** UART traffic reductions (`21.33×` 1D / `12.41×` 2D), BER bathtub plots, and all 22 protocol verifications are **RTL simulation** (plus functional GL without SDF timing back-annotation). **No FPGA or fabricated-ASIC bench measurements exist yet.** Negative results (blind `joint_random` beating prefix-guided fuzzing on independent targets in `transfer_study.py`; `uniform_grid` beating adaptive 2D mappers on small pinholes in `cartographer.py`) are documented openly in [`docs/SUBMISSION_WRITEUP.md`](docs/SUBMISSION_WRITEUP.md).
- **Non-blocking STA warnings (`v3.1-final`):** `24` slow / `0` typ / `0` fast `max_slew`, `2` `max_cap`, `19` `max_fanout`; `0` hard setup/hold/DRC/LVS/antenna/PG violations.
- **AI disclosure:** Portions of planning, RTL lint cleanup, `ProtocolDSL`/testbenches, and documentation formatting used an AI coding assistant; every reported build, proof, and simulation result was independently executed and verified in the recorded logs under `docs/evidence/`.
