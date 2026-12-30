# Timing Boundary Explorer

**A Tiny Tapeout IHP 130 nm CMOS5L ASIC (`8×4` tiles) that doesn't just emulate digital protocols after fabrication — it autonomously finds their timing limits.**

Instead of hardwiring UART, SPI, or I²C blocks, `tt_um_harjag_21_timing_explorer` pairs **two synchronized `64 × 16`-word microsequencers** with a **wired-AND crossbar**, an **autonomous 1D / 2D / statistical BER bathtub scanner**, and a **32-entry RLE logic analyzer**. Load any protocol over UART via Python (`ProtocolDSL`), sweep its timing envelope on-chip, and read back pass rates and cycle-accurate edge captures.

**[3D GDS Viewer](https://harjag-21.github.io/jane-street-comp/)** · **[Submission Write-Up](docs/SUBMISSION_WRITEUP.md)** · **[Evidence Index](docs/evidence/README.md)** · **[FPGA Bring-Up Kit](fpga/artix7/README.md)** · **[Provenance & Full Commands](docs/PROVENANCE_AND_COMMANDS.md)**

<p align="center">
  <a href="https://harjag-21.github.io/jane-street-comp/">
    <img src="assets/gds_render_preview.jpg" alt="Hardened IHP SG13CMOS5L 8x4 GDS Render (click for interactive 3D viewer)" width="760">
  </a>
</p>

---

## Headline Demo: Autonomous Timing-Envelope Discovery

Load a single `38`-word SPI Mode-0 program once, point it at a sharp or noisy target, and let the ASIC map the boundary autonomously (`tools/case_study_spi_flash.py` — RTL simulation @ `10 ns`/cyc sim clock, **not** measured silicon):

<p align="center">
  <img src="assets/timing_explorer_demo.gif" alt="Animated Autonomous 640-Trial BER Bathtub Discovery and +2-Cycle 2-FF Sync Shift" width="760">
</p>
<p align="center">
  <sub><a href="docs/evidence/case-study-spi-flash-envelope.md">Full sharp + noisy static figure &amp; data table (<code>case_study_spi_flash_envelope.png</code>)</a> · rendered from real RTL simulation via <code>tools/render_demo_gif.py</code></sub>
</p>

- **Sharp cliff (Panel A):** Recovers the exact `23 ns` delay boundary (`low_cycles = 3`) in **6 UART frames** vs `40` host-polled frames.
- **Noisy bathtub (Panel B):** Runs **640 hardware trials** (`10 × 64`) in one command, matching the closed-form `37 ± 9 ns` uniform jitter CDF in **8 UART frames** vs `2,560` host-polled frames (**`320×` fewer**).
- **2-FF synchronizer visibility:** Flipping `sync_mask = 0x08` shifts the entire measured envelope cleanly by **`+2` cycles**, directly revealing input-synchronizer latency inside the timing budget.

---

## Architecture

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

| Area | Highlight |
|---|---|
| **Physical ASIC** | IHP SG13CMOS5L `8×4` · `47,233` stdcells (`56.76%` util) · **`70.89 MHz` slow** / `112.22 MHz` typ / `163.11 MHz` fast r2r · **`+157.6 ps` hold** · `19.29 mW` @ `50 MHz` · **`0`** hard DRC/LVS/setup/hold errors · Precheck **`10/10` ✅** |
| **Formal Proofs** | SymbiYosys + Z3 **sequencer** (`protocol_sequencer.sby`: BMC `depth 15` + unbounded k-induction `depth 5`) **and top-level chip** (`project_top.sby`: BMC `depth 10` + k-induction `depth 3` over reset/`ena` Hi-Z, scanner mutual exclusion, & dual-lane whitebox SVA); `6/6` exhaustive invariants (`0` counterexamples across `9,487+` checks) |
| **Verification** | **`16/16`** Cocotb RTL · **`16/16`** functional GL *(no SDF)* · **`6/6`** standalone `-Wall` benches · **`150`-seed `0`-mismatch** diff fuzz (`179,708` cyc) · **`32/32`** Python unit tests |
| **Flexibility** | **`~19` distinct protocols (`26` verified configs)** — incl. **`11` added after silicon freeze** (`0` bytes changed in `src/` or `info.yaml`) |

---

## How Far Do 64 Words Go? (Code-Density Benchmark)

Our design intentionally trades SRAM macros for deterministic flop-backed `64 × 16` instruction memory per lane. Dedicated shift (`OP_TX`) and an `8`-byte replayable `TX FIFO` let full standalone frames fit comfortably in `20`–`62` words — whereas unrolled base-ISA bit-banging overflows `64` words on `5/9` tested protocols ([code-density-benchmark.md](docs/evidence/code-density-benchmark.md)):

<p align="center">
  <img src="assets/code_density_comparison.png" alt="Code Density Benchmark vs Unrolled Base-ISA and RP2040 PIO" width="760">
</p>

*Fairness note:* Published RP2040 PIO references (`2`–`13` instructions) are inner shift/timing loops requiring a dual-core ARM Cortex-M0+ CPU for framing and chip-select control; our word counts include complete standalone transaction framing with zero on-chip CPU. SRAM-backed entries still hold an undisputed capacity lead for very long multi-frame state machines.

---

## `~19` Distinct Protocols (`26` Verified Configs — Frozen `v3.1-final` RTL)

| Cohort | Protocols | On-Chip vs. Host-Encoded Boundary |
|---|---|---|
| **Core & v2/v3 (`15` configs)** | `UART TX/RX`, `SPI Modes 0–3`, `SPI Responder`, `SPI Flash Target` (`WAIT_EDGE_GUARD` `0x9F`), `I²C` (100k / 385k Fast + stretch + Target Addr), `JTAG IDCODE`, `ARM SWD`, `PS/2 RX`, `1-Wire`, `CRC-8 TX` | All executed on-chip (`CRC-8` computed in hardware) |
| **Post-Fab Stretch (`7` configs)** | **`USB 1.1 LS`** (`1.515 Mbps`, dual-lane `D+/D-`, `SE0/J`), **`CAN 2.0A`** (`1.000 Mbps`, strict OD, live `ACK`), **`IEEE 802.3 MDIO`**, **`Philips I2S`**, **`WS2812B`**, **`Quad-SPI`**, **`SPI + HW CRC-16-CCITT`** | `CRC-16` computed in hardware on-chip; `USB LS` NRZI/stuff/`CRC-5` & `CAN` stuff/`CRC-15` are **host-compiled into the 8B TX FIFO**; `WS2812B` drives `uio[7]` scratch loopback; `MDIO` omits `TA` bit-1 error check ([report](docs/evidence/rtl-v31-postfab-stretch-protocols.md)) |
| **Post-Freeze Porting Study (`4` configs)** | **`NEC IR`** baseband pulse-distance (`59w`), **`Manchester 1.000 Mbps`** (`50w`), **`Microwire 93C46`** (`37w`), **`10BASE-T`-Style Diff Manchester** (`57w/lane`, dual-lane `TD+`/`TD-`, exact `3` cyc/half-bit, `0` skew, `TP_IDL=15` cyc) | Verified via independent pin-level decoders (`tb_unseen_protocols.v`); team-authored study; `10BASE-T`-style burst hits exact `10.000 Mbps` @ **`60.0 MHz`** (within `70.89 MHz` slow STA; `8.333 Mbps` @ nominal `50 MHz`), host-expanded `32`-bit FIFO burst, digital CMOS only ([report](docs/evidence/unseen-protocol-challenge.md)) |

---

## Declarative `ProtocolDSL` + Quickstart

```python
from tools.protocol_dsl import ProtocolDSL, can_bit_stuff, pack_bits_msb

# Strict open-drain CAN-style TX frame verified statically before sending a single UART byte
dsl = ProtocolDSL("custom_od_tx", open_drain=(0,))
dsl.fifo_push(pack_bits_msb(can_bit_stuff([0, 0, 1, 0, 0, 0, 1, 1, 0, 0, 0, 1, 0, 0, 0])))
dsl.out(0x00).oe(0x00).wait_cycles(50).load_tx_fifo(open_drain=True).set_count(0, 8)
dsl.label("bit").shift_tx(0, 0, 0, 0).wait_cycles(48).loop(0, "bit")
dsl.oe(0x00).wait_cycles(49).mark(0xAC).halt()
prog = dsl.compile(verify=True)  # 12/64 words | SAFE_TO_RUN | 506/506 cycles
```

```bash
# 0. One-command judge scoreboard (silicon diff, assets, links, 6/6 -Wall benches, 11 post-freeze DSL units)
python -m tools.verify_submission

# 1. Headline case study + code-density benchmark (generates plots & reports)
python -m tools.case_study_spi_flash && python -m tools.code_density_benchmark

# 2. Verify all 11 post-freeze protocols (7 stretch + 4 porting study) via independent Verilog decoders
python -m tools.postfab_stretch_eval && python -m tools.unseen_protocol_challenge

# 3. Run full Python test suites (tools 18/18 + experiments 15/15)
python -m unittest discover -s tools -v && python -m unittest discover -s experiments -v
```

**Hardware bring-up ready:** See [`fpga/artix7/README.md`](fpga/artix7/README.md) for the turnkey **Digilent Arty A7-35T** Vivado build script (`build_arty_a7.tcl`), JTAG programmer, wiring map, and `hw_bringup_demo.py --port ...` runner (all hardware outputs tagged `fpga_measured`, separated from `rtl_simulated`). Full CLI commands and commit/CI provenance live in [`docs/PROVENANCE_AND_COMMANDS.md`](docs/PROVENANCE_AND_COMMANDS.md).

---

## Honest Scope Limits & AI Disclosure

- **Simulation vs. silicon:** All protocol traces, timing-envelope curves, UART reductions (`21.33×` 1D / `12.41×` 2D / up to `~320×` on 640-trial BER), and code-density measurements are **RTL simulation** (plus functional post-PnR GL **without** SDF timing back-annotation). **No physical FPGA or fabricated CMOS5L silicon measurements exist yet.** Negative results (blind sampling beating prefix-guided fuzzing on independent targets; `uniform_grid` beating adaptive 2D mappers on small pinholes) are reported openly in [`docs/SUBMISSION_WRITEUP.md`](docs/SUBMISSION_WRITEUP.md).
- **Non-blocking STA warnings (`v3.1-final`):** `24` slow / `0` typ / `0` fast `max_slew`, `2` `max_cap`, `19` `max_fanout`; `0` hard setup/hold/DRC/LVS/antenna/PG violations.
- **AI disclosure:** Portions of planning, RTL lint cleanup, `ProtocolDSL`, testbenches, scripts, and documentation were drafted with an AI coding assistant; every simulation, SymbiYosys proof, synthesis, PnR, DRC/LVS, and CI result was executed and verified independently in the logs under `docs/evidence/`.

**License:** Apache-2.0 · **Author:** Hardik Jagga (`harjag-21`) · **Deadline:** January 18, 2027
