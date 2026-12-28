# Timing Boundary Explorer (`tt_um_harjag_21_timing_explorer`)

**Author:** Hardik Jagga (`harjag-21`)  
**Target:** Jane Street Protocol Emulator ASIC Competition — Tiny Tapeout IHP 130 nm CMOS5L (`8×4` tiles, submission deadline `2027-01-18`)

A **dual-lane runtime-reprogrammable protocol laboratory and autonomous timing-boundary explorer** designed for post-fabrication configurability (`100%` backward-compatible with the signed-off v2.0 baseline at `412e6d0` / `v2.0-final`). Instead of hardwiring fixed UART, SPI, or I2C state machines, the chip pairs a CRC-8/07 UART control interface (`src/project.v`) with **two synchronized `64 × 16`-word microsequencers (`Lane 0` + `Lane 1`)**, a selectable wired-AND crossbar + 1-byte inter-lane mailbox (`src/protocol_sequencer.v`), an **autonomous 1D / 2D / BER Bathtub scanner (`0x1A`–`0x25`)**, and a **32-entry hardware Logic Analyzer**:

1. **Dual-lane protocol emulation & zero-external-hardware self-test:** Load controller + target programs on `Lane 0` and `Lane 1` across per-bit `uio[7:0]` masks, run hardware SPI↔UART bridges or MitM injectors via the inter-lane mailbox, or enable `cfg_loopback_mask` for zero-external-hardware `2D` & `BER` self-tests (`selftest-2d`, `selftest-ber`).
2. **Hardware BER / Bathtub & 2D scanning (`0x1A`–`0x25`):** Configure 1D (`<= 32` steps), single-load 2D (`<= 16 × 32`), or autonomous statistical BER scans (`<= 64` delay steps × `<= 255` repeats with LFSR jitter) via UART (`OP_CFG_BER_SCAN`, `OP_START_BER_SCAN`), shrinking host UART traffic vs repeated trial polling while `cfg_la_en` aliases the 16-word scan memory as a 32-entry RLE edge logic analyzer.
3. **Rich post-fabrication protocol library & guards:** Supports 12+ verified protocol configurations (`UART TX/RX`, `SPI Modes 0–3` & `Flash target` w/ `WAIT_EDGE_GUARD` CS-glitch abort, open-drain `I2C` Fast/100k & target address matcher, `IEEE 1149.1 JTAG`, `ARM SWD`, `PS/2`, `1-Wire`, and hardware `CRC-8` + replayable `8`-byte `TX FIFO`) plus `EXT_TRIG` (`ui_in[3]`) and `FAST_BAUD` (`ui_in[4]`, up to `div=13` / `~3.85 Mbaud` @ `50 MHz`).

## Architecture & Toolchain Summary

- **RTL (`src/project.v`, `src/protocol_sequencer.v`):**
  - **Dual-Lane Sequencer (`0x0`–`0xE`):** Two `protocol_sequencer` cores implementing `NOP`, `OUT`, `OE`, `WAIT`, `SAMPLE` (MSB/LSB-first), `JZ`, `JMP`, `LOOP`, `SETCOUNT`, `MARK`, `HALT`, `OUT_SAMPLE`, `WAIT_PARAM`/`WAIT_PARAM2`, `WAIT_EDGE`, `LD_TX`/`LD_TX_OD`/`SHIFT_TX`, plus v3.0 `CMP_EQ` (`0xE5xx`), `WAIT_EDGE_GUARD` (`0xE7xx`), and `EXT_SYS` (`0xE600..0xE62A`: `LD_TX_FIFO`, `CRC-8/CRC-16/Parity`, `LFSR_STEP`/`WAIT_LFSR`, `MBOX_*`/`TRIG_PEER`/`WAIT_PEER_TRIG`/`WAIT_EXT_TRIG`); 1-cycle high-Z `ENG_FAULT` containment on `0xF`, `0xE4xx`, and unallocated `0xE6xx`; per-pin 2-FF `cfg_sync_mask`, 16-bit `cfg_cycle_budget`, and passive edge FIFO capture.
  - **Control, Crossbar, BER & LA (`0x10`–`0x27`):** CRC-8/07 UART frames with `ui_in[2:1]` + `ui_in[4]` (`FAST_BAUD`), `ui_in[3]` `EXT_TRIG`, `OP_PING_INFO(0/1)`, `OP_PATCH_WORD`, `OP_SET_CTRL`, autonomous 1D/2D (`0x1A`–`0x21`), lane/crossbar/LA config (`0x22 OP_SET_LANE_CFG`), synchronized dual start (`0x23 OP_START_DUAL`), hardware BER scanner (`0x24`–`0x25`), replayable TX FIFO (`0x26 OP_TX_FIFO`), and CRC/RX config (`0x27 OP_CFG_CRC_RX`).
- **SymbiYosys SMT Formal Proofs & Exhaustive Invariants (`formal/`, `tools/formal_invariants.py`):** Bounded BMC (`depth 15`) + unbounded k-induction (`prove`) on `src/protocol_sequencer.v` (`formal/protocol_sequencer.sby`, `smtbmc z3` -> `sequencer_formal_top.v`) plus exhaustive `4,096` OD + `4,577` illegal + `16` budget + `255` collision + `64` `WAIT_EDGE_GUARD` checks (`docs/evidence/formal-verification-report.md`) and `150`-seed `0`-mismatch ISA diff fuzzing (`docs/evidence/rtl-phase4-isa-diff-report.md`).
- **Assembler, Host CLI, FPGA Wrapper & Evidence (`tools/`, `fpga/artix7/`, `experiments/`, `docs/evidence/`):**
  - Static `verify_program_safety` verifier (enforced pre-load by user-facing CLI commands via `load_program(..., verify=True)`), disassembler, ASCII waveform renderer, `ProtocolClient` (`--sim` / `--port` with wall-clock polling deadlines), hardware BER bathtub + crossbar 2D evidence (`docs/evidence/rtl-v3-ber-bathtub-report.md`, `docs/evidence/rtl-v3-dual-lane-report.md`), updated Arty A7 FPGA wrapper (`tt_artix7_top.v` w/ `SYNTHESIS`/`XILINX_SYNTH` `BUFG`, 2-FF reset-release sync, `SW[2]` on `C10`, `ext_trig`), and multi-corner CMOS5L signoff reporting.
- **Documentation:** [PROGRAMMABLE_ENGINE_ARCHITECTURE.md](docs/PROGRAMMABLE_ENGINE_ARCHITECTURE.md), [TIMING_BOUNDARY_EXPLORER_ARCHITECTURE.md](docs/TIMING_BOUNDARY_EXPLORER_ARCHITECTURE.md), [COMPETITION_PLAN_AND_EVIDENCE.md](docs/COMPETITION_PLAN_AND_EVIDENCE.md), [PROJECT_STATUS_REPORT_2026-11-16.md](docs/PROJECT_STATUS_REPORT_2026-11-16.md), [info.md](docs/info.md).

## Quickstart & Runnable Examples

**Prerequisites (for clean checkout):** Icarus Verilog (`iverilog >= 12`), GNU `make`, and Python 3.11+ with `pip install -r test/requirements.txt` (all `tools/` and `experiments/` runtime/test scripts use Python standard library only; `pyserial` is required only for `--port` hardware UART).

```bash
# 1. Autonomous 1D & single-load 2D scan benchmark (1D 32-pt + 2D 192-pt surfaces) & end-to-end judge showcase
python experiments/autonomous_scan_eval.py
python tools/run_showcase.py --md-out docs/evidence/SHOWCASE_WALKTHROUGH.md
python tools/sync_robustness_study.py --md-out docs/evidence/rtl-v2-sync-robustness.md

# 2. Explorer CLI + live-RTL multi-protocol, SPI modes 0-3, responder, I2C Fast/Standard, JTAG, SWD, PS/2, 1-Wire, UART-RX 2D eye, formal invariants & signoff (14/14)
python -m unittest discover -s tools -v

# 3. Safety verifier, disassembler, pin waveforms, formal invariants, post-PnR f_max/power signoff, contract audit (13/13), 50 MHz I2C audit, & 150-seed ISA diff
python tools/timing_explorer.py verify --example i2c-multibyte --param 62 --od-pins 0,1
python tools/timing_explorer.py disassemble --example swd
python tools/timing_explorer.py waveform --example onewire --param 2
python tools/formal_invariants.py --md-out docs/evidence/formal-verification-report.md
python tools/postpnr_signoff_report.py --md-out docs/evidence/rtl-v2-postpnr-timing-power-signoff.md
python tools/postpnr_signoff_report.py --metrics docs/evidence/rtl-v3-hardened-metrics.json --md-out docs/evidence/rtl-v3-postpnr-timing-power-signoff.md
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

# 6. v3.0 Dual-Lane Crossbar, BER Bathtub, Logic Analyzer, Guards & SymbiYosys SMT
python tools/timing_explorer.py ber-scan --sim --selftest --start 3 --step 1 --steps 12 --repeats 32
python tools/timing_explorer.py la-capture --sim --example spi-multibyte --md-out docs/evidence/rtl-v3-la-capture.md
python tools/timing_explorer.py dual-demo --sim --mode selftest-2d
python tools/timing_explorer.py dual-demo --sim --mode selftest-ber
python tools/timing_explorer.py dual-demo --sim --mode mitm
python tools/timing_explorer.py dual-demo --sim --mode bridge
python tools/timing_explorer.py dual-demo --sim --mode concurrent
python tools/timing_explorer.py run-example --sim --example crc8-tx
python tools/timing_explorer.py run-example --sim --example spi-flash-target --i2c-ack 1
python tools/timing_explorer.py run-example --sim --example i2c-target-addr --i2c-ack 1
python experiments/v3_flagship_eval.py
```

## Verification Results & Scope Limits

- **v3.1 Flagship Hardening & Audit-Hardened Signoff (`v3.1-final` / `master`, merged from `exp/v3-audit-fixes` @ `97f09bf`; `docs` `52257814672` / `test` `52257814669` / `gds` `52257814780` all `success`; prior `v3.0-final` `404f3d8` / `1a5a5fa` `51289295866`/`51289295888`/`51289295816` & `exp/v3-flagship` `6b78801` `48585917735`/`48585917998`/`48585917916` preserved):**
  - Standalone `iverilog -g2012 -Wall` (`0` warnings): `tb_v1_sequencer` (**`9/9`** groups), `tb_jtag_tap` (`IDCODE=0x1a2b4d6f`, `321` cyc), `formal_sequencer` (`od=4096 illegal=4577 budget=16 guard=64 fifo=OK`), `sequencer_formal_top` compile check, and `tb_fpga_artix7` (`PING_INFO(0/1)` + tri-state PMOD release).
  - SymbiYosys SMT & Formal Invariants (`formal_smt` job `161604086636` on `97f09bf`): **bounded `bmc` (depth 15) `DONE (PASS, rc=0)`** and **unbounded `prove` k-induction `DONE (PASS, rc=0)`** via `smtbmc z3` on `src/protocol_sequencer.v` (`formal/protocol_sequencer.sby`, `formal/sequencer_formal_top.v`), paired with exhaustive `tools/formal_invariants.py` (**`6/6`** PASS -> [docs/evidence/formal-verification-report.md](docs/evidence/formal-verification-report.md)).
  - Host Python & Live-RTL Suites: **`30/30`** unit tests passing (`15/15` `tools/` incl. `test_v3_audit_fixes_rtl_verifier_replay_and_la` + `15/15` `experiments/`), **`13/13`** `contract_audit.py`, **`150`-seed `179,708`-cycle `0`-mismatch** ISA diff fuzz ([docs/evidence/rtl-phase4-isa-diff-report.md](docs/evidence/rtl-phase4-isa-diff-report.md)), `autonomous_scan_eval.py` (`12.41×` UART frame reduction), [docs/evidence/rtl-v3-ber-bathtub-report.md](docs/evidence/rtl-v3-ber-bathtub-report.md) (`384`-trial BER bathtub `94/290`, `51,508` cyc / `73` frames, [docs/evidence/rtl-v3-bathtub-crossbar.png](docs/evidence/rtl-v3-bathtub-crossbar.png)), [docs/evidence/rtl-v3-dual-lane-report.md](docs/evidence/rtl-v3-dual-lane-report.md) (`44/52` 2D self-test, MitM, `0xc3` SPI->UART bridge, `32/32` clean concurrent LA transitions, `WAIT_EDGE_GUARD` `0x9F`/`0xEE`, `CRC-8` residue `0`, `EXT_TRIG`, `FAST_BAUD div=13`), and [docs/evidence/SHOWCASE_WALKTHROUGH.md](docs/evidence/SHOWCASE_WALKTHROUGH.md) (`887,733` PNG bytes total `< 1 MB`).
  - Cocotb & Post-PnR IHP SG13CMOS5L Hardening (`52257814780`, `gds` `161604086431` + `precheck` `161756869427` + `gl_test` `161756869341` + `viewer` `161756869369` all `success`, [docs/evidence/rtl-v3-hardened-metrics.json](docs/evidence/rtl-v3-hardened-metrics.json), [docs/evidence/rtl-v3-postpnr-timing-power-signoff.md](docs/evidence/rtl-v3-postpnr-timing-power-signoff.md)):
    - **Cocotb RTL:** **`16/16` PASS** (`0` failures/skips, incl. `ber_steps=64`, mid-load lane-switch guard + `OP_HALT` abort, `virt_bus` lane-mask isolation, and async LA preservation); **Post-PnR Functional Gate-Level (`gl_test`):** **`16/16` PASS** (functional netlist simulation without SDF back-annotation); **Tiny Tapeout Precheck:** **`10/10` checks ✅** (including KLayout SG13CMOS5L DRC, pin/boundary/layer/cell/Verilog checks).
    - **Physical metrics (`4h 47m` `gds` build, `flow__errors__count=0`, `0` Verilator lint errors/warnings):** `47,233` active stdcells (`4,402` sequential, `6,565` hold buffers, `685,780 / 1,208,170 µm²` = **`56.76%`** core utilization), `3,393,881 µm` routed wirelength, **`70.89 MHz` slow-corner `f_max`** (`+5.8941 ns` worst setup slack @ `20 ns / 50 MHz`; **`112.22 MHz`** typ; **`163.11 MHz`** fast r2r / `132.52 MHz` all-path), **`+0.1576 ns` (`+157.6 ps`) fast hold slack** (`PL_RESIZER_HOLD_SLACK_MARGIN=0.2`), `19.286 mW` total power @ `50 MHz`, `0.338 mV` VPWR / `0.244 mV` VGND IR drop, **`0` setup / `0` hold / `0` route-DRC / `0` Magic-DRC / `0` illegal overlap / `0` Netgen-LVS / `0` antenna / `0` power-grid violations**. Note: OpenROAD post-PnR STA logged non-blocking electrical warnings (`24` slow / **`0` typ / `0` fast** `max_slew`, `2` `max_cap`, `19` `max_fanout`), none of which fail `gds` or `precheck`.

- **Physical ASIC hardening (`v2.0-final` @ `412e6d0` / `master`, `80/80` IHP CMOS5L LibreLane, `docs/evidence/rtl-v2-hardened-metrics.json`; prior frozen milestones `573f384`, `b783133`, `v1.2-phase4-fallback` @ `12ed559`):**
  - `--check-docs` passed (`0` errors); `Verilator` lint passed (`0` errors, `0` warnings); Cocotb RTL passed **`11/11`** (`18,123,590.01 ns`, adding async active-low resets across `project.v`/`protocol_sequencer.v` plus Tier 1/Tier 2 safety/scan-state hardening); `pytest tools experiments` passed **`28/28`** (`13/13` `tools/` incl. zero-RTL-change `SWD`, `PS/2`, `1-Wire`, `UART-RX` 2D eye scanner, formal invariants & signoff + `15/15` `experiments/`); `tools/formal_invariants.py` passed all `5/5` exhaustive/RTL invariant proofs (`0` counterexamples across `4,096` open-drain `SHIFT_TX`, `5,120` illegal opcodes, `16` budget classes, `255` `OP_MARK`/capture collision masks); `isa_diff_fuzz.py --seeds 150` passed **`0` mismatches** (`177,264` cycles, `16/16` opcodes plus `WAIT_PARAM2`, 2-FF sync, cycle-budget timeouts, passive edge capture + `64` `OP_MARK`/capture collisions, and `cmd_halt`-on-`OP_MARK`); standalone `tb_v1_sequencer.v` (`8/8` groups) + `tb_jtag_tap.v` (`321` cycles) + `formal/formal_sequencer.v` + `test/tb_fpga_artix7.v` passed; [docs/evidence/SHOWCASE_WALKTHROUGH.md](docs/evidence/SHOWCASE_WALKTHROUGH.md), [docs/evidence/formal-verification-report.md](docs/evidence/formal-verification-report.md), [docs/evidence/rtl-v2-postpnr-timing-power-signoff.md](docs/evidence/rtl-v2-postpnr-timing-power-signoff.md), [docs/evidence/rtl-v11-timing-contract-report.md](docs/evidence/rtl-v11-timing-contract-report.md), and [docs/evidence/rtl-v2-sync-robustness.md](docs/evidence/rtl-v2-sync-robustness.md) generated cleanly (`13/13` contract audit checks, `0` autonomous-scan mismatches). Both prior `exp/v2-capabilities` (`b0ee51d`: `44716861173`/`44716861281`/`44716861144`), merged `master` (`46d86cf`: `test` `46157468039`, `docs` `46157468149`, `gds` `46157468046`), and doc/CI polish (`1c787b0`: `docs` `46290986076`, `test` `46290986110`, `gds` `46290986078` with `gds`+`viewer`+`gl_test`+`precheck` all `success`) passed all upstream GitHub Actions.
  - Full LibreLane flow on final signed-off RTL (`DESIGN_REPAIR_MAX_SLEW_PCT: 65`, `DESIGN_REPAIR_MAX_WIRE_LENGTH: 300`, `src/` unchanged since `46d86cf`) completed **`80/80` stages** (`1:39:00`): `20,446` stdcells (`2,528` sequential), `313,539 µm²` active stdcells (`0.314 mm²`, `25.9515%` of `1,208,170 µm²` placeable core [`1.208 mm²`] / `22.271 %` via `--print-stats`), `1,173,918 µm` routed wirelength, **`94.75 MHz` slow-corner `f_max`** (`+9.446 ns` worst slow setup slack at `20 ns` / `50 MHz`; **`149.80 MHz`** typ reg-to-reg, `9.852 mW` total power @ `50 MHz`), `+0.112 ns` fast hold slack, and `0` setup/hold/slew/cap/route-DRC/Magic-DRC/Netgen-LVS/antenna violations across all corners (`0` `TIEHI`-tied `RESET_B` pins).
  - Area note: per `tt/tech/ihp-sg13cmos5l/tile_sizes.yaml`, one `1×1` tile is `202.08 × 154.98 µm` (`32 × 1×1 ≈ 1.00 mm²`), while the `8×4` macro bbox (`1724.16 × 710.64 µm`) includes inter-tile routing and power-mux channels (`1,225,260 µm²` die / `1,208,170 µm²` core).
  - Gate-level verification: post-PnR Cocotb against the final hardened `exp/v2-capabilities` netlist `tt_um_harjag_21_timing_explorer.nl.v` passed **`11/11`** (`18,123,590.01 ns`), executed as **functional verification** without SDF timing annotation (using a temporary `/tmp` copy of `sg13cmos5l_stdcell.v` with `specify`/`delayed_*` removed for Icarus `12.0`). `KLayout.DRC`/XOR remain disabled in default Tiny Tapeout `src/config.json`.
- **Simulated experiment scope:**
  - All tested autonomous scans matched host-driven results `100%` in RTL simulation (`32/32` 1D SPI bitmap + exact `first_fail` trace; `192/192` exact grid match with `0` mismatches across `12×16` surfaces `S0`, `S4`, `S8` in both 1D column scans and single-load autonomous 2D scan).
  - Reported UART reductions (**`21.33×`**, `6` vs `128` frames on a 32-pt 1D sweep; **`3.25×–3.32×`**, `309`/`303` vs `1005` frames for 1D column scans; and **`12.41×`**, `81` vs `1,005` frames including initial cold program load for single-load autonomous 2D scan) measure **host-control UART traffic in RTL simulation**, not a measured physical/hardware speedup. Note similarly that 2-FF input synchronizer evaluation verifies exact `+2`-cycle pipeline latency shift (`raw` `[3, 4, 6]` vs `synced` `[5, 6, 8]`, `WAIT_EDGE` `+2` cycles) in digital RTL simulation rather than analog metastability MTBF. There are **no FPGA or fabricated-ASIC measurements yet**.
- **Fuzzing conclusion:** Joint timing + payload sampling beats payload-only fuzzing across simulated suites, whereas response-guided mutation does not generally beat blind `joint_random` when pin responses do not gate failing state transitions (`tools/transfer_study.py`).
