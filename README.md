# Timing Boundary Explorer (`tt_um_harjag_21_timing_explorer`)

**Author:** Hardik Jagga (`harjag-21`)  
**Target:** Jane Street Protocol Emulator ASIC Competition — Tiny Tapeout IHP 130 nm CMOS5L (`8×4` tiles, submission deadline `2027-01-18`)

A **runtime-reprogrammable protocol emulator and autonomous timing-boundary explorer** designed for post-fabrication configurability. Instead of hardwiring fixed UART, SPI, or I2C state machines, the chip pairs a CRC-8/07 UART control interface (`src/project.v`) with a deterministic `64 × 16`-word microsequencer (`src/protocol_sequencer.v`) and an **on-chip autonomous scan controller (`0x1A`–`0x1D`)**:

1. **Load a protocol program once** (`64 × 16` instructions over `ui_in[0]` / `uo_out[0]`, supporting SPI, UART, open-drain I2C via `OE`-controlled high-Z release, and JTAG TAP `IDCODE` reads).
2. **Configure a timing sweep on-chip** (`OP_CFG_SCAN`: `param_start`, `param_step`, `1..32` steps, pass classification by shifted `sample_reg` or `MARK` event tag, and `expected_val`).
3. **Start one autonomous scan** (`OP_START_SCAN`), letting the chip iterate all configured timing parameters back-to-back with 2-cycle inter-trial turnaround (`uo_out[6]=scan_active`, `uo_out[7]=scan_done`).
4. **Read back compact results** (`OP_READ_SCAN_STATUS` 32-bit pass/fail bitmap + counts, and `OP_READ_SCAN_FAIL` first-failing parameter, sample/tag, cycle count, and event count) or fall back to single-trial / differential host probing (`OP_START`, `OP_PATCH_WORD`, `POP_EVENT`).

## Architecture & Toolchain Summary

- **RTL (`src/project.v`, `src/protocol_sequencer.v`):**
  - **Sequencer (`0x0`–`0xE`):** `NOP`, `OUT`, `OE`, `WAIT`, `SAMPLE`, `JZ`, `JMP`, `LOOP`, `SETCOUNT`, `MARK`, `HALT`, simultaneous `OUT_SAMPLE`, dual-parameter `WAIT_PARAM` / `WAIT_PARAM2`, bounded `WAIT_EDGE`, and transmit shifter `LD_TX` / `LD_TX_OD` / `SHIFT_TX` (`0xE`, push-pull or open-drain MSB/LSB-first looped TX + optional simultaneous sample; safe high-Z `ENG_FAULT` on `0xF` and reserved `0xE400..0xE7FF`), plus per-pin selectable 2-FF input synchronizers (`cfg_sync_mask`), optional execution cycle budget (`cfg_cycle_budget`), and passive input-edge FIFO capture (`cfg_cap_mask`/`cfg_cap_mode`).
  - **Control & Autonomous 1D/2D Scanner (`0x10`–`0x21`):** 8-byte CRC-8/07 UART frames with `ui_in[2:1]` runtime baud dividers, `imem` wipe on `OP_BEGIN_LOAD`, single-word live patching (`0x19 OP_PATCH_WORD`), control/budget/sync/capture configuration (`0x1E OP_SET_CTRL`), autonomous 1D (`0x1A`–`0x1D`) and single-load 2D grid sweeps (`0x1F`–`0x21`, up to `16 × 32`), `stop_reason` diagnostics, and `ena & rst_n` deselection reset.
- **Assembler, Pre-Load Safety Verifier & Cycle-Contract Checker (`tools/protocol_asm.py`):** Symbolic assembler generating UART TX (`24` words single-byte; `22` words 2-byte looped), UART RX 2D eye-diagram scanner (`16` words), SPI modes `0–3` sweeps (`38 / 39 / 38 / 39` words; `20` words 2-byte looped), single-load dual-parameter 2D SPI (`59` words), end-to-end SPI target responder (`40` words), I2C open-drain ACK/NACK (`62` words unrolled; `30` / `49` words 1B/2B parameterized via `LD_TX_OD`), I2C clock-stretch probe, IEEE 1149.1 JTAG TAP `IDCODE` (`50` words), ARM SWD `DPIDR` read (`43` words), target-clocked open-drain PS/2 receiver (`20` words), and 1-Wire reset/presence/read (`23` words) programs, plus `disassemble_program`, `analyze_timing_bounds`, `check_timing_contract`, and `verify_program_safety` ("safe-to-run" pre-load gate).
- **Host CLI, Waveforms, Formal Suite & Turnkey Artix-7 FPGA (`tools/`, `formal/`, `fpga/artix7/`):** Unified `ProtocolClient` (`--sim` Icarus RTL or `--port` serial UART) with `run_autonomous_scan`, `run_autonomous_2d_scan`, `verify`, `disassemble`, `waveform` (`0`/`1`/`Z`/`@MARK`), `run_showcase`, JSONL trace replay (`replay --exec`), differential timing fuzzing + minimization (`tools/diff_minimizer.py`), noisy-target sweeps (`tools/noisy_boundary_study.py`), exhaustive invariant & Verilog formal harness (`formal/formal_sequencer.v`, `tools/formal_invariants.py`), multi-corner `f_max`/power signoff generator (`tools/postpnr_signoff_report.py`), and turnkey Digilent Arty A7 wrapper (`fpga/artix7/tt_artix7_top.v`, `fpga/artix7/arty_a7_35t.xdc`, `test/tb_fpga_artix7.v`).
- **Software Reference Model & Benchmarks (`experiments/`):** Femtosecond SPI timing oracle (`15/15` unit tests), `experiments/autonomous_scan_eval.py`, and reproducible fuzzing/cartographer studies (`docs/evidence/`).
- **Documentation:** [PROGRAMMABLE_ENGINE_ARCHITECTURE.md](docs/PROGRAMMABLE_ENGINE_ARCHITECTURE.md), [TIMING_BOUNDARY_EXPLORER_ARCHITECTURE.md](docs/TIMING_BOUNDARY_EXPLORER_ARCHITECTURE.md), [COMPETITION_PLAN_AND_EVIDENCE.md](docs/COMPETITION_PLAN_AND_EVIDENCE.md), [PROJECT_STATUS_REPORT_2026-11-16.md](docs/PROJECT_STATUS_REPORT_2026-11-16.md), [info.md](docs/info.md).

## Quickstart & Runnable Examples

**Prerequisites (for clean checkout):** Icarus Verilog (`iverilog >= 12`), GNU `make`, and Python 3.11+ with `pip install -r test/requirements.txt` (all `tools/` and `experiments/` runtime/test scripts use Python standard library only; `pyserial` is required only for `--port` hardware UART).

```bash
# 1. Autonomous 1D & single-load 2D scan benchmark (1D 32-pt + 2D 192-pt surfaces) & end-to-end judge showcase
python experiments/autonomous_scan_eval.py
python tools/run_showcase.py --md-out docs/evidence/SHOWCASE_WALKTHROUGH.md
python tools/sync_robustness_study.py --md-out docs/evidence/rtl-v2-sync-robustness.md

# 2. Explorer CLI + live-RTL multi-protocol, SPI modes 0-3, responder, I2C Fast/Standard, JTAG, SWD, PS/2, 1-Wire, UART-RX 2D eye, formal invariants & signoff (13/13)
python -m unittest discover -s tools -v

# 3. Safety verifier, disassembler, pin waveforms, formal invariants, post-PnR f_max/power signoff, contract audit (13/13), 50 MHz I2C audit, & 150-seed ISA diff
python tools/timing_explorer.py verify --example i2c-multibyte --param 62 --od-pins 0,1
python tools/timing_explorer.py disassemble --example swd
python tools/timing_explorer.py waveform --example onewire --param 2
python tools/formal_invariants.py --md-out docs/evidence/formal-verification-report.md
python tools/postpnr_signoff_report.py --md-out docs/evidence/rtl-v2-postpnr-timing-power-signoff.md
python tools/contract_audit.py
python tools/i2c_timing_audit.py --md-out docs/evidence/rtl-phase4-i2c-timing-audit.md
python tools/independent_target_eval.py --md-out docs/evidence/rtl-phase4-independent-target-report.md
python tools/isa_diff_fuzz.py --seeds 150 --md-out docs/evidence/rtl-phase4-isa-diff-report.md
python tools/spi_responder_char.py --md-out docs/evidence/rtl-phase4-spi-responder-limits.md
python -m unittest discover -s experiments -v

# 4. Standalone sequencer, JTAG TAP, formal assertions, & Artix-7 FPGA wrapper benches (Icarus Verilog)
iverilog -g2012 -Wall -s tb_v1_sequencer -o sim_seq.vvp src/protocol_sequencer.v test/tb_v1_sequencer.v && vvp sim_seq.vvp
iverilog -g2012 -Wall -s tb_jtag_tap -o sim_jtag.vvp src/project.v src/protocol_sequencer.v test/jtag_tap_model.v test/tb_jtag_tap.v && vvp sim_jtag.vvp
iverilog -g2012 -Wall -s formal_sequencer -o sim_formal.vvp src/protocol_sequencer.v formal/formal_sequencer.v && vvp sim_formal.vvp
iverilog -g2012 -Wall -s tb_fpga_artix7 -o sim_fpga.vvp src/protocol_sequencer.v src/project.v fpga/artix7/tt_artix7_top.v test/tb_fpga_artix7.v && vvp sim_fpga.vvp

# 5. Live protocol sweeps, stretch protocols (swd/ps2/onewire/uart-rx), 1D/2D scan CLI, replay, & fuzzing
python tools/timing_explorer.py run-example --sim --example uart
python tools/timing_explorer.py run-example --sim --example uart-multibyte
python tools/timing_explorer.py run-example --sim --example uart-rx
python tools/timing_explorer.py run-example --sim --example spi-multibyte
python tools/timing_explorer.py run-example --sim --example spi-mode1
python tools/timing_explorer.py run-example --sim --example spi-responder
python tools/timing_explorer.py run-example --sim --example i2c-fast-compliant --i2c-ack 1
python tools/timing_explorer.py run-example --sim --example i2c-multibyte --i2c-ack 1 --param 62
python tools/timing_explorer.py run-example --sim --example i2c-100k --i2c-ack 1
python tools/timing_explorer.py run-example --sim --example jtag
python tools/timing_explorer.py run-example --sim --example swd --param 2
python tools/timing_explorer.py run-example --sim --example ps2 --param 2
python tools/timing_explorer.py run-example --sim --example onewire --param 2
python tools/timing_explorer.py scan --sim --delay-ns 37 --start 0 --step 1 --steps 16 --expect 0xAA
python tools/timing_explorer.py scan2d --sim --surface 0
python tools/timing_explorer.py sweep --sim --delay-ns 23 --min-low 2 --max-low 8 --method sweep --out trace.jsonl --report report.md
python tools/timing_explorer.py replay trace.jsonl --sim --exec --trials 5
python tools/diff_minimizer.py --budget 30 --seed 20261116 --repeats 10
```

## Verification Results & Scope Limits

- **Physical ASIC hardening (`exp/v2-capabilities`, `80/80` IHP CMOS5L LibreLane, `docs/evidence/rtl-v2-hardened-metrics.json`; prior frozen milestones `573f384`, `b783133`, `v1.2-phase4-fallback` @ `12ed559`):**
  - `--check-docs` passed (`0` errors); `Verilator` lint passed (`0` errors, `0` warnings); Cocotb RTL passed **`11/11`** (`18,123,590.01 ns`, adding async active-low resets across `project.v`/`protocol_sequencer.v` plus Tier 1/Tier 2 safety/scan-state hardening); `pytest tools experiments` passed **`28/28`** (`13/13` `tools/` incl. zero-RTL-change `SWD`, `PS/2`, `1-Wire`, `UART-RX` 2D eye scanner, formal invariants & signoff + `15/15` `experiments/`); `tools/formal_invariants.py` passed all `5/5` exhaustive/RTL invariant proofs (`0` counterexamples across `4,096` open-drain `SHIFT_TX`, `5,120` illegal opcodes, `16` budget classes, `255` `OP_MARK`/capture collision masks); `isa_diff_fuzz.py --seeds 150` passed **`0` mismatches** (`177,264` cycles, `16/16` opcodes plus `WAIT_PARAM2`, 2-FF sync, cycle-budget timeouts, passive edge capture + `64` `OP_MARK`/capture collisions, and `cmd_halt`-on-`OP_MARK`); standalone `tb_v1_sequencer.v` (`8/8` groups) + `tb_jtag_tap.v` (`321` cycles) + `formal/formal_sequencer.v` + `test/tb_fpga_artix7.v` passed; [docs/evidence/SHOWCASE_WALKTHROUGH.md](docs/evidence/SHOWCASE_WALKTHROUGH.md), [docs/evidence/formal-verification-report.md](docs/evidence/formal-verification-report.md), [docs/evidence/rtl-v2-postpnr-timing-power-signoff.md](docs/evidence/rtl-v2-postpnr-timing-power-signoff.md), [docs/evidence/rtl-v11-timing-contract-report.md](docs/evidence/rtl-v11-timing-contract-report.md), and [docs/evidence/rtl-v2-sync-robustness.md](docs/evidence/rtl-v2-sync-robustness.md) generated cleanly (`13/13` contract audit checks, `0` autonomous-scan mismatches). Both prior `exp/v2-capabilities` (`b0ee51d`: `44716861173`/`44716861281`/`44716861144`), merged `master` (`46d86cf`: `test` `46157468039`, `docs` `46157468149`, `gds` `46157468046`), and doc/CI polish (`1c787b0`: `docs` `46290986076`, `test` `46290986110`, `gds` `46290986078` with `gds`+`viewer`+`gl_test`+`precheck` all `success`) passed all upstream GitHub Actions.
  - Full LibreLane flow on final signed-off RTL (`DESIGN_REPAIR_MAX_SLEW_PCT: 65`, `DESIGN_REPAIR_MAX_WIRE_LENGTH: 300`, `src/` unchanged since `46d86cf`) completed **`80/80` stages** (`1:39:00`): `20,446` stdcells (`2,528` sequential), `313,539 µm²` active stdcells (`0.314 mm²`, `25.9515%` of `1,208,170 µm²` placeable core [`1.208 mm²`] / `22.271 %` via `--print-stats`), `1,173,918 µm` routed wirelength, **`94.75 MHz` slow-corner `f_max`** (`+9.446 ns` worst slow setup slack at `20 ns` / `50 MHz`; **`149.80 MHz`** typ reg-to-reg, `9.852 mW` total power @ `50 MHz`), `+0.112 ns` fast hold slack, and `0` setup/hold/slew/cap/route-DRC/Magic-DRC/Netgen-LVS/antenna violations across all corners (`0` `TIEHI`-tied `RESET_B` pins).
  - Area note: per `tt/tech/ihp-sg13cmos5l/tile_sizes.yaml`, one `1×1` tile is `202.08 × 154.98 µm` (`32 × 1×1 ≈ 1.00 mm²`), while the `8×4` macro bbox (`1724.16 × 710.64 µm`) includes inter-tile routing and power-mux channels (`1,225,260 µm²` die / `1,208,170 µm²` core).
  - Gate-level verification: post-PnR Cocotb against the final hardened `exp/v2-capabilities` netlist `tt_um_harjag_21_timing_explorer.nl.v` passed **`11/11`** (`18,123,590.01 ns`), executed as **functional verification** without SDF timing annotation (using a temporary `/tmp` copy of `sg13cmos5l_stdcell.v` with `specify`/`delayed_*` removed for Icarus `12.0`). `KLayout.DRC`/XOR remain disabled in default Tiny Tapeout `src/config.json`.
- **Simulated experiment scope:**
  - All tested autonomous scans matched host-driven results `100%` in RTL simulation (`32/32` 1D SPI bitmap + exact `first_fail` trace; `192/192` exact grid match with `0` mismatches across `12×16` surfaces `S0`, `S4`, `S8` in both 1D column scans and single-load autonomous 2D scan).
  - Reported UART reductions (**`21.33×`**, `6` vs `128` frames on a 32-pt 1D sweep; **`3.25×–3.32×`**, `309`/`303` vs `1005` frames for 1D column scans; and **`12.41×`**, `81` vs `1,005` frames including initial cold program load for single-load autonomous 2D scan) measure **host-control UART traffic in RTL simulation**, not a measured physical/hardware speedup. Note similarly that 2-FF input synchronizer evaluation verifies exact `+2`-cycle pipeline latency shift (`raw` `[3, 4, 6]` vs `synced` `[5, 6, 8]`, `WAIT_EDGE` `+2` cycles) in digital RTL simulation rather than analog metastability MTBF. There are **no FPGA or fabricated-ASIC measurements yet**.
- **Fuzzing conclusion:** Joint timing + payload sampling beats payload-only fuzzing across simulated suites, whereas response-guided mutation does not generally beat blind `joint_random` when pin responses do not gate failing state transitions (`tools/transfer_study.py`).
