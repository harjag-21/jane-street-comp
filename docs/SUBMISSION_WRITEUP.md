# Timing Boundary Explorer — Submission Write-Up

**Top module:** `tt_um_harjag_21_timing_explorer`  
**Author:** Hardik Jagga (`harjag-21`)  
**Competition:** Jane Street Protocol Emulator ASIC Competition — Tiny Tapeout IHP 130 nm CMOS5L (`8×4` tiles, deadline `2027-01-18`)  
**Frozen Silicon Baseline:** `v3.1-final` (`79841eb` / hardened RTL `97f09bf`; zero bytes modified in `src/` or `info.yaml` for post-fab stretch protocols and DSL)  
**Interactive 3D GDS Viewer:** https://harjag-21.github.io/jane-street-comp/

---

## 1. Executive Thesis

Most protocol-emulator entries maximize either raw protocol count or SRAM-backed microcode capacity. **Timing Boundary Explorer** targets a complementary engineering problem: **post-fabrication timing-envelope characterization and dual-lane protocol interaction on a compact, formally verified ASIC**.

Instead of hardcoding UART, SPI, or I²C state machines, the chip pairs a CRC-8/07 UART control plane with **two synchronized `64 × 16`-word deterministic microsequencers**, a per-pin **wired-AND crossbar**, an **autonomous 1D / 2D / statistical BER bathtub scanner**, and a **32-entry RLE hardware logic analyzer**. After tapeout, a single frozen `v3.1-final` die can:

1. **Emulate `~19` distinct protocols (`26` verified configurations)** (`15` core/v2/v3 examples + `7` post-fab stretch protocols + `4` post-freeze unplanned porting-study protocols — **`11` added after hardening** with zero RTL changes: `USB 1.1 LS`, `CAN 2.0A`, `IEEE 802.3 MDIO`, `Philips I2S`, `WS2812B`, `Quad-SPI`, `SPI + HW CRC-16-CCITT`, `NEC IR` baseband, `Manchester 1.000 Mbps`, `Microwire 93C46`, and `10BASE-T`-style diff Manchester), compiled from readable Python (`tools/protocol_dsl.py` / `tools/protocol_asm.py`) and gated by a static pre-load safety verifier. See [case-study-spi-flash-envelope.md](evidence/case-study-spi-flash-envelope.md), [code-density-benchmark.md](evidence/code-density-benchmark.md), and [unseen-protocol-challenge.md](evidence/unseen-protocol-challenge.md).
2. **Sweep timing boundaries autonomously on-chip** — sweeping `run_param` / `run_param2` across 1D (`≤ 32`), single-load 2D (`≤ 16 × 32`), or statistical BER bathtub grids (`≤ 64` delay steps × `≤ 255` repeats with 16-bit Galois LFSR jitter) — reducing simulated host UART traffic by **`21.33×`** (1D) and **`12.41×`** (single-load 2D) versus trial-by-trial host polling.
3. **Self-test and bridge protocols with zero external hardware** — coupling `Lane 0` and `Lane 1` through the internal wired-AND crossbar and 1-byte registered mailbox (`selftest-2d`, `selftest-ber`, `mitm` fault injector, `bridge` SPI→UART, and `concurrent` SPI + UART + 32-entry LA).

---

## 2. Architecture & Hardened CMOS5L Metrics

```mermaid
flowchart LR
    Host["Host PC / MCU<br/>(ProtocolDSL + CLI)"] -->|"UART 8N1 CRC-8/07<br/>ui_in[0] / uo_out[0]<br/>ui_in[4] FAST_BAUD"| Ctrl["Control FSM<br/>0x10..0x27<br/>(src/project.v)"]
    Trig["EXT_TRIG<br/>ui_in[3]"] -->|"2-FF sync"| L0
    Trig -->|"2-FF sync"| L1
    Ctrl --> L0["Lane 0 Sequencer<br/>64x16 IMEM | 8B TX FIFO<br/>CRC-8/16/Par + LFSR<br/>8-entry Event FIFO"]
    Ctrl --> L1["Lane 1 Sequencer<br/>64x16 IMEM | 8B TX FIFO<br/>CRC-8/16/Par + LFSR<br/>8-entry Event FIFO"]
    Ctrl --> Scan["Autonomous Scanner<br/>1D (32) | 2D (16x32)<br/>BER (64x255) | 32-entry LA"]
    L0 <-->|"1B Mailbox +<br/>Peer Trigger"| L1
    L0 --> Xbar["Per-Bit Wired-AND Crossbar<br/>cfg_lane0/1_mask + loopback"]
    L1 --> Xbar
    Xbar --> Pins["Tiny Tapeout Pads<br/>uio[7:0]"]
    Xbar --> Scan
    Scan --> Status["Live Telemetry<br/>uo_out[7:1]"]
```

### Design Choices & CMOS5L Trade-Offs

- **Flop-backed `64 × 16` IMEM per lane (no SRAM macros):** Avoids macro integration risk and keeps deterministic 1-cycle fetch/execute with `0` wait states across every PVT corner. `OP_TX` (`LD_TX`/`LD_TX_OD`/`SHIFT_TX`) and the replayable `8`-byte `TX FIFO` eliminated per-bit unrolling so even complex framed protocols (e.g., `USB 1.1 LS` = `23` words, `CAN 2.0A` = `29` words, `WS2812B` = `22` words) fit comfortably inside `64` words.
- **Aliased `scan2_grid[0:15]` memory:** When `cfg_la_en = 1` and `!scan_active`, the 16×32-bit 2D/BER scan register bank operates as a **32-entry RLE edge-capture logic analyzer** at `50 MHz` (`20 ns`/tick) resolution with zero extra flip-flop banks.
- **Hardware safety containment:** Reserved opcodes (`0xFxxx`, `0xE4xx`, unallocated `0xE6xx`) trap in **1 cycle** to `ENG_FAULT` and release `uio_oe[7:0] = 0`. A 16-bit `cfg_cycle_budget` bounds runaway loops to Hi-Z. `load_active` blocks mid-load lane switching (`OP_HALT` aborts cleanly), and `virt_bus` honors `l0_oe`/`l1_oe` lane ownership masks (`v3.1-final` audit fixes).

### Hardened Physical Signoff (`v3.1-final` / `97f09bf`, IHP SG13CMOS5L `8×4`)

Source: [`docs/evidence/rtl-v3-hardened-metrics.json`](evidence/rtl-v3-hardened-metrics.json) and [`docs/evidence/rtl-v3-postpnr-timing-power-signoff.md`](evidence/rtl-v3-postpnr-timing-power-signoff.md) (`4h 47m` LibreLane build, GitHub Actions `gds` `52257814780`).

| Metric | Value | Notes |
|---|---|---|
| Die / Core Area | `1,225,260 µm²` / `1,208,170 µm²` | Tiny Tapeout `8×4` macro (`1724.16 × 710.64 µm`) |
| Active Stdcells / Utilization | `47,233` (`4,402` seq, `6,565` hold buf) / **`56.76%`** | `685,780 µm²` stdcells; `3,393,881 µm` routed wirelength |
| Slow Corner (`nom_slow_1p08V_125C`) | **`70.89 MHz`** (`+5.8941 ns` setup, `+0.8291 ns` hold) | `+41.8%` margin over `50 MHz` (`20 ns`) target |
| Typ Corner (`nom_typ_1p20V_25C`) | **`112.22 MHz`** (`+11.0890 ns` setup, `+0.4253 ns` hold) | `19.286 mW` total power @ `50 MHz`; `0` slew vio |
| Fast Corner (`nom_fast_1p32V_m40C`) | **`163.11 MHz`** r2r / `132.52 MHz` all-path / **`+0.1576 ns` hold** | `PL_RESIZER_HOLD_SLACK_MARGIN=0.2`; `0` slew vio |
| Static IR Drop (`nom_typ`) | `0.338 mV` VPWR / `0.244 mV` VGND | `0` power-grid violations |
| Hard Signoff Errors | **`0`** lint / **`0`** setup / **`0`** hold / **`0`** route-DRC / **`0`** Magic-DRC / **`0`** overlap / **`0`** LVS / **`0`** antenna | Tiny Tapeout Precheck **`10/10` ✅** (incl. KLayout SG13CMOS5L DRC) |
| Non-Blocking STA Warnings | `24` slow / `0` typ / `0` fast `max_slew`; `2` `max_cap`; `19` `max_fanout` | Reported verbatim; none fail `gds` or `precheck` |

*Area note:* One CMOS5L `1×1` tile is `202.08 × 154.98 µm` (`32 × 1×1 ≈ 1.00 mm²`); the `8×4` macro bbox includes inter-tile routing/power-mux channels. Prior frozen tags `v3.0-final` (`1a5a5fa`, `63.18 MHz` slow, `+152.9 ps` hold) and `v2.0-final` (`412e6d0`, `94.75 MHz` slow, `25.95%` util) remain preserved on `origin`.

---

## 3. ISA & Declarative `ProtocolDSL`

### Compact 16-Bit Instruction Set (`src/protocol_sequencer.v`)

- **Core control & I/O (`0x0`–`0xD`):** `NOP`, `OUT`, `OE`, `WAIT` (`n+1` cyc), `SAMPLE` (MSB/LSB-first, optional shift), `JZ`, `JMP`, `LOOP` (`ctr0`/`ctr1`), `SETCOUNT`, `MARK` / `MARK_SAMPLE`, `HALT(keep_oe)`, atomic `OUT_SAMPLE`, `WAIT_PARAM`/`WAIT_PARAM2` (`12`-bit runtime sweep offsets), `WAIT_EDGE`.
- **Shift, Compare, Guard & Extensions (`0xE`):** `LD_TX` / `LD_TX_OD`, `SHIFT_TX` (push-pull or open-drain, simultaneous clk+data+RX), `CMP_EQ`, `WAIT_EDGE_GUARD` (aborts instantly if CS/SCL guard drops), and `EXT_SYS` (`0xE600..0xE62A`): `LD_TX_FIFO`, `CRC_CLR_0/F`, `CRC_TO_TX_LO/OD/LSB`, `CRC_TO_TX_HI`, `CRC_CMP_SAMPLE`, `LFSR_STEP`/`WAIT_LFSR`, `MBOX_SEND_*`/`MBOX_PEEK`/`MBOX_RECV_*`, `TRIG_PEER`, `WAIT_PEER_TRIG`, `WAIT_EXT_TRIG`.
- **UART Control Plane (`0x10`–`0x27`):** `PING_INFO(0/1)`, `BEGIN_LOAD`/`WRITE_WORD`/`COMMIT_LOAD` (CRC-8 + sum8), `PATCH_WORD`, `START`/`HALT`/`READ_STATUS`/`POP_EVENT`/`READ_CYCLE_CNT`/`SET_CTRL`, 1D scan (`0x1A`–`0x1D`), 2D scan (`0x1F`–`0x21`), crossbar/LA (`0x22`), simultaneous dual-lane launch (`0x23 OP_START_DUAL`), BER bathtub scan (`0x24`–`0x25`), TX FIFO (`0x26`), CRC/RX config (`0x27`).

### Declarative Python Compilation (`tools/protocol_dsl.py`)

`ProtocolDSL` compiles readable Python straight into the frozen `64 × 16` ISA and enforces `verify_program_safety` + `analyze_timing_bounds` at compile time (blocking illegal opcodes, fallthrough past program end, out-of-range branches, unbounded loops lacking `cycle_budget`, and open-drain active-high hazards before a single UART frame is sent):

```python
from tools.protocol_dsl import ProtocolDSL, crc16_ccitt

def build_crc16_frame(payload=(0x31, 0x32, 0x33, 0x34), hc=3):
    dsl = ProtocolDSL("crc16_tx", crc_cfg={"crc_mode": 2, "poly": 0x1021, "seed": 0xFFFF})
    dsl.fifo_push(payload).out(0x04).oe(0x07).wait_cycles(hc).out(0x00)
    dsl.set_count(1, len(payload)).label("pb").load_tx_fifo().set_count(0, 8)
    dsl.label("px").shift_tx(0, 0, 1, 0, shift=False).wait_cycles(hc - 1)
    dsl.shift_tx(0, 0, 1, 1, shift=True).wait_cycles(hc - 2).loop(0, "px").loop(1, "pb")
    dsl.set_count(1, 2).label("cb").crc_to_tx_hi().set_count(0, 8)
    dsl.label("cx").shift_tx(0, 0, 1, 0, shift=False).wait_cycles(hc - 1)
    dsl.shift_tx(0, 0, 1, 1, shift=True).wait_cycles(hc - 2).loop(0, "cx").loop(1, "cb")
    return dsl.out(0x04).mark(0xC6).halt().compile(verify=True)  # 25w, SAFE_TO_RUN
```

---

## 4. Complete `~19`-Protocol (`26`-Config) Verification Matrix (`v3.1-final`, Zero Hardcoded Protocol Blocks)

All **26** configurations execute on the exact same frozen `79841eb` RTL. Configurations **#16–#26** were added **after** `v3.1-final` GDS tapeout-readiness signoff with **`git diff 79841eb -- src/ info.yaml` completely empty** — see [`docs/evidence/rtl-v31-postfab-stretch-protocols.md`](evidence/rtl-v31-postfab-stretch-protocols.md) and [`docs/evidence/unseen-protocol-challenge.md`](evidence/unseen-protocol-challenge.md).

| # | Protocol Configuration | Role / Bus | Engine Features | Verification Evidence |
|---:|---|---|---|---|
| 1 | `UART TX` (single & multibyte) | Controller, 8N1 | `LD_TX`, `WAIT`, `LOOP` | `host_suites` (`uart-multibyte`), `test.py` |
| 2 | `UART RX` (2D eye scanner) | Target, LSB-first | `WAIT_EDGE`, `WAIT_PARAM2`, `SAMPLE` | `host_suites` (`uart-rx`) |
| 3 | `SPI Mode 0` (single & multibyte) | Controller, push-pull | `SHIFT_TX`, `TX FIFO`, `OUT_SAMPLE` | `host_suites`, `test.py`, `SHOWCASE_WALKTHROUGH.md` |
| 4 | `SPI Mode 1` | Controller (`CPOL=0, CPHA=1`) | `SHIFT_TX`, `WAIT_PARAM` | `host_suites` (`spi-mode1`) |
| 5 | `SPI Mode 2` | Controller (`CPOL=1, CPHA=0`) | `SHIFT_TX`, `WAIT_PARAM` | `host_suites` (`spi-mode2`) |
| 6 | `SPI Mode 3` | Controller (`CPOL=1, CPHA=1`) | `SHIFT_TX`, `WAIT_PARAM` | `host_suites` (`spi-mode3`) |
| 7 | `SPI Target Responder` | Target (ext. controller) | `WAIT_EDGE`, `SHIFT_TX`, `MARK` | `host_suites` (`spi-responder`) |
| 8 | `SPI Flash Target` (`JEDEC 0x9F`) | Target w/ CS-glitch abort | `WAIT_EDGE_GUARD`, `CMP_EQ` | `host_suites`, `rtl-v3-dual-lane-report.md` |
| 9 | `I²C Controller` (100k / 385k Fast) | Controller, open-drain | `LD_TX_OD`, stretch probe | `host_suites`, `i2c_timing_audit.py` |
| 10 | `I²C Target Address Matcher` | Target, open-drain | `WAIT_EDGE`, `CMP_EQ`, `OE` | `host_suites` (`i2c-target-addr`) |
| 11 | `IEEE 1149.1 JTAG` | Controller (`IDCODE`/`BYPASS`) | `OUT`, `SAMPLE`, `MARK` | `tb_jtag_tap.v`, `host_suites` |
| 12 | `ARM SWD` (`DPIDR`) | Controller, bidir turn | `OE` turn, `OUT_SAMPLE` | `host_suites` (`swd`) |
| 13 | `PS/2 Keyboard RX` | Target / monitor | `WAIT_EDGE`, `SAMPLE` | `host_suites` (`ps2`) |
| 14 | `1-Wire` (DS18B20-style) | Controller, open-drain | `OE`, `WAIT_PARAM`, `SAMPLE` | `host_suites` (`onewire`) |
| 15 | `CRC-8 Framed TX` | Controller w/ HW CRC-8 | `TX FIFO`, `CRC_TO_TX_LO` | `host_suites` (`crc8-tx`) |
| **16** | **`USB 1.1 LS OUT Token`** *(post-fab)* | **Dual-lane `D+/D-` (`1.515 Mbps`, `+1.01%`)** | **On-chip `OP_START_DUAL(3)`, TX FIFO, `SE0+J`; host-compiled NRZI/6b stuff/`CRC-5`** | **`tb_postfab_protocols.v` (`23w/lane`, 33 stuffed bits, res `0x0C`, `66/33 cyc`)** |
| **17** | **`CAN 2.0A Standard Frame`** *(post-fab)* | **TX, strict OD (`1.000 Mbps`)** | **On-chip `LD_TX_FIFO(od=1)`, live `ACK`/EOF; host-compiled 5b stuff/`CRC-15`** | **`tb_postfab_protocols.v` (`29w`, `CRC=0x77D3`, `0` OD vio)** |
| **18** | **`IEEE 802.3 MDIO Read`** *(post-fab)* | **Clause 22 (`2.50 MHz MDC`)** | **32b preamble, Hi-Z `TA` *(bit-1 error flag unchecked)*, `OUT_SAMPLE`** | **`tb_postfab_protocols.v` (`44w`, `0x18A2 -> 0x5A3C`)** |
| **19** | **`Philips I2S Stereo TX`** *(post-fab)* | **16-bit (`6.25 MHz BCLK`)** | **4B FIFO, 1-BCLK `WS` delay** | **`tb_postfab_protocols.v` (`30w`, `L=0x1234, R=0xABCD`)** |
| **20** | **`WS2812B 1-Wire RGB LED`** *(post-fab)* | **Self-clocked GRB + `50 µs` reset** | **Actively driven `uio[7]` scratch loopback (`oe=1`) for `SHIFT_TX -> SAMPLE -> JZ`** | **`tb_postfab_protocols.v` (`22w`, `T0H=400ns, T1H=800ns`)** |
| **21** | **`Quad-SPI 4-Bit Nibble`** *(post-fab)* | **4-wide bidir (`12.50 MHz`)** | **Nibble `OUT`, `OE` turn, 4-pin `SAMPLE`** | **`tb_postfab_protocols.v` (`33w`, `TX=0xA5, RX=0xC9`)** |
| **22** | **`SPI + HW CRC-16-CCITT`** *(post-fab)* | **Controller (`poly=0x1021`)** | **On-chip HW `CRC-16` (`cfg_crc_mode=2`), dual `CRC_TO_TX_HI`, `TX FIFO`** | **`tb_postfab_protocols.v` (`25w`, `CRC=0x5349`, res `0x0000`)** |
| **23** | **`NEC IR Baseband`** *(porting study)* | **Pulse-distance (`run_param`-scalable)** | **TX FIFO `4 B`, `7× WAIT_PARAM`, `uio[7]` driven loopback *(baseband only)*** | **`tb_unseen_protocols.v` (`59w`, `00,ff,45,ba`)** |
| **24** | **`Manchester 1.000 Mbps`** *(porting study)* | **Self-clocked bi-phase** | **TX FIFO `3 B`, exact `25/25` cyc half-bits, `uio[7]` driven loopback** | **`tb_unseen_protocols.v` (`50w`, `pre=0xa, 0xa53c`)** |
| **25** | **`Microwire 93C46 Read`** *(porting study)* | **3-wire, active-HIGH `CS`** | **Odd 9b cmd (`0x195`), dummy `0`, 16b `OUT_SAMPLE` read** | **`tb_unseen_protocols.v` (`37w`, `0xbeef`)** |
| **26** | **`10BASE-T`-Style Diff Manchester** *(porting study)* | **Dual-lane `TD+/TD-` (`10.000 Mbps` @ `60 MHz`, `8.333 Mbps` @ `50 MHz`)** | **`OP_START_DUAL(3)`, exact `3` cyc/half-bit, `0` skew, `TP_IDL=15` cyc; host-expanded `32b` burst *(digital CMOS only)*** | **`tb_unseen_protocols.v` (`57w/lane`, `55,55,d5,a5`)** |

---

## 5. Verification Rigor & Honest Negative Results

### Layered Verification Stack (`v3.1-final` + Post-Fab Stretch)

1. **SymbiYosys + Z3 SMT Formal Proofs (`formal/protocol_sequencer.sby` & `formal/project_top.sby`):** Sequencer proof (`bmc` depth 15 + unbounded `prove` k-induction depth 5 on `src/protocol_sequencer.v`) **plus** top-level chip proof (`formal/project_formal_top.v`, `bmc` depth 10 + `prove` k-induction depth 3 on `tt_um_harjag_21_timing_explorer` covering reset/`ena` Hi-Z safety, scanner mutual exclusion, and both in-situ `u_lane0`/`u_lane1` whitebox SVA blocks). See the organized [Evidence Index](evidence/README.md).
2. **Exhaustive RTL Invariant Checks (`tools/formal_invariants.py`):** `6/6` PASS (`0` counterexamples across `4,096` open-drain `SHIFT_TX`, `4,577` illegal opcodes, `16` budget classes, `255` `MARK`/capture collisions, `64` `WAIT_EDGE_GUARD` cases).
3. **Differential Fuzzing & Contract Audit:** `150`-seed, `179,708`-cycle, **`0`-mismatch** ISA diff fuzz (`docs/evidence/rtl-phase4-isa-diff-report.md`) plus **`13/13`** `contract_audit.py` checks.
4. **Standalone `iverilog -g2012 -Wall` (`0` warnings, `6/6` benches):** `tb_v1_sequencer` (`9/9`), `tb_jtag_tap` (`IDCODE=0x1a2b4d6f`), `formal_sequencer`, `tb_fpga_artix7`, **`tb_postfab_protocols`** (`7/7` independent pin-level decoders), and **`tb_unseen_protocols`** (`4/4` independent decoders: `NEC IR` baseband, `Manchester 1.000 Mbps`, `Microwire 93C46`, `10BASE-T`-style diff Manchester).
5. **Cocotb RTL, Functional GL & Precheck:** **`16/16`** Cocotb RTL (`test/test.py`), **`16/16`** post-PnR functional gate-level netlist (`-DFUNCTIONAL`, **no SDF back-annotation**), and **`10/10`** Tiny Tapeout Precheck (incl. KLayout SG13CMOS5L DRC).
6. **Host Suites & One-Command Verifier:** `33/33` unit tests (`18/18` `tools/` + `15/15` `experiments/`) plus `python -m tools.verify_submission`.

### Negative Results Kept Honestly in the Record

- **Feedback-guided vs blind fuzzing (`tools/transfer_study.py`):** On 10 independently parameterized targets where normal opcodes do not gate trigger pairs, blind `joint_random` (`1.70 ± 0.92`) beat both `guided_feedback` (`0.75 ± 0.85`, Δ = `-0.95`, 95% CI `[-1.40, -0.45]`) and `guided_diverse` (`0.65 ± 0.74`). We do **not** claim feedback-guided fuzzing generally beats blind sampling.
- **Adaptive 2D cartography (`tools/cartographer.py`):** Across Stage 1/1b (`S0..S12`), adaptive and hybrid boundary-refinement mappers failed to beat `uniform_grid` on held-out boundary accuracy (`70.7%` vs `71.1%`, `-0.46 pp`) or small `2×2` pinhole recall (`85.4%`–`95.0%` vs `100.0%`). Accordingly, we kept **`uniform_grid`** for the on-chip 2D scanner instead of wasting silicon on adaptive logic.
- **Noisy targets (`tools/noisy_boundary_study.py`):** Under `37 ± 9 ns` LFSR jitter, 1-shot binary search hit the true `p ≥ 0.90` boundary only `41.7%` of the time; this motivated adding hardware repeated-trial **BER bathtub scanning** (`OP_CFG_BER_SCAN` / `OP_START_BER_SCAN`).

---

## 6. Scope Boundaries, Hardware Readiness & AI Disclosure

- **Simulation vs silicon:** All protocol traces, UART traffic reductions (`21.33×` 1D / `12.41×` 2D), BER bathtub plots (`384` trials, `94/290`), and post-fab stretch checks are **RTL simulation** (plus functional GL without SDF). **No fabricated ASIC or physical FPGA bench measurements exist yet.** IHP CMOS5L pad timing itself is uncharacterized in silicon per the Tiny Tapeout FAQ.
- **Non-blocking STA warnings:** OpenROAD post-PnR STA on `v3.1-final` logged `24` slow / `0` typ / `0` fast `max_slew`, `2` `max_cap`, and `19` `max_fanout` warnings (recorded openly in `docs/evidence/rtl-v3-postpnr-timing-power-signoff.md`).
- **Hardware & FPGA readiness:** `info.yaml` sets `clock_hz: 50000000` (`ui_in[2:1]=2'b11` for `115200` baud; `ui_in[4]` for `FAST_BAUD`). External pull-ups (`2.2–4.7 kΩ`) are required for open-drain I²C / CAN / 1-Wire on physical hardware. Turnkey Digilent Arty A7 wrapper (`fpga/artix7/tt_artix7_top.v`, `arty_a7_35t.xdc` w/ `SW[2]` on `C10`, `SYNTHESIS`/`XILINX_SYNTH` `BUFG`, 2-FF reset-release sync) passes `tb_fpga_artix7.v`.
- **AI tool usage disclosure:** Portions of repository planning, RTL implementation/lint cleanup, `ProtocolDSL`/testbench/toolchain authoring, and documentation formatting were developed with an AI coding assistant. Every RTL simulation, SymbiYosys proof, synthesis, place-and-route, DRC/LVS, and post-fab stretch decoder result was independently executed and verified in CI and recorded under `docs/evidence/`.
