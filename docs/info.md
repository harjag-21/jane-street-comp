<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

**Timing Boundary Explorer** is a **dual-lane reprogrammable protocol laboratory and timing-boundary explorer** designed for Tiny Tapeout IHP 130 nm CMOS5L (`8×4` tiles), allowing new protocol controllers, targets, monitors, and hardware timing characterizations to be loaded and cross-coupled after fabrication:

- **Dual-lane microsequencer & wired-AND crossbar (`src/protocol_sequencer.v`, `src/project.v`):** Two independent `64 × 16`-bit microsequencers (`Lane 0` + `Lane 1`, each with `8`-byte replayable TX FIFO, hardware CRC-8/CRC-16/Parity + 16-bit Galois LFSR engine, `8`-entry timestamped `MARK`/capture FIFO, `12`-bit dual runtime parameters `run_param`/`run_param2`, and open-drain/push-pull `LD_TX`/`LD_TX_OD`/`SHIFT_TX`) share `uio[7:0]` via per-bit ownership masks, a registered 1-byte inter-lane mailbox + peer triggers, and a selectable internal wired-AND crossbar for **zero-external-hardware self-test**, protocol bridging (e.g. SPI->UART), and MitM timing-fault injection.
- **Deterministic ISA (`0x0`–`0xE`, `0xF` + reserved fault trap):** Single-cycle primitives (`NOP`, `OUT`, `OE`, `SAMPLE`, `CMP_EQ`, `JZ`, `JMP`, `SETCOUNT`, `LOOP`, `MARK`, `HALT`, atomic `OUT_SAMPLE`, `LD_TX`/`LD_TX_OD`/`SHIFT_TX`, and `EXT_SYS` TX FIFO/CRC/LFSR/Mailbox/Trigger ops) plus cycle-exact `WAIT`, `WAIT_PARAM`/`WAIT_PARAM2`, `WAIT_EDGE`, and `WAIT_EDGE_GUARD` (instant premature-release glitch abort on CS/SCL guards). Unallocated `0xE4xx`, unused `0xE6xx`, and `0xFxxx` trap in 1 cycle to `ENG_FAULT` with `uio_oe[7:0] = 0`.
- **Host UART control plane (`ui_in[0]` RX, `uo_out[0]` TX, `ui_in[2:1]` baud, `ui_in[4]` `FAST_BAUD`, `ui_in[3]` `EXT_TRIG`):** 8-byte CRC-8/07 frames (`0x10`–`0x27`), with `FAST_BAUD` scaling dividers from `104/217/434` down to `13/27/54` (`~926 kbaud` at matched `12/25/50 MHz` `baud_sel`, or up to `~3.85 Mbaud` using `div=13` @ `50 MHz`), 2-FF RX/`EXT_TRIG` synchronization, optional 2-FF `uio_in` sync mask, 16-bit execution cycle budget guard, and deselection reset (`ena & rst_n`).
- **Autonomous 1D / 2D / BER Bathtub Scanner & 32-Entry Hardware Logic Analyzer (`0x1A`–`0x25`):** Executes 1D sweeps (`<= 32` steps), single-load 2D grids (`<= 16 × 32`), or hardware BER bathtub scans (`<= 64` steps × `<= 255` repeats, paired with `Lane 1` LFSR jitter) autonomously on-chip, while `cfg_la_en` aliases the `scan2_grid` storage as a 32-entry RLE pin-transition logic analyzer (`50 MHz` resolution).
- **Live telemetry outputs:** `uo_out[1] = trial_active_0 | trial_active_1`, `uo_out[2] = prog_valid_0`, `uo_out[4:3] = eng_state_0`, `uo_out[5] = event_overflow_0` (`uo_out[5:2]` reflect `Lane 0`; read `Lane 1` state via `OP_PING_INFO(1)` / `OP_SET_LANE_CFG(3)`), `uo_out[6] = scan_active`, `uo_out[7] = scan_done`.

![Hardware BER Bathtub and Zero-External-HW Crossbar 2D Self-Test](evidence/rtl-v3-bathtub-crossbar.png)

![2D SPI Timing Surface Exploration](evidence/rtl-v11-hybrid-cartographer.png)

## How to test

1. **Assemble, compile with `ProtocolDSL`, and run `~19` distinct protocols (`26` verified configs) (`tools/protocol_dsl.py`, `tools/timing_explorer.py`, `tools/protocol_asm.py`):**
   - **One-command verifier:** `python -m tools.verify_submission` (`0` silicon diff, `docs/` `< 1 MB`, link check, `6/6` `-Wall` benches, `11` post-freeze DSL units).
   - **Headline case study & code-density benchmark:** `python -m tools.case_study_spi_flash` (sharp `23 ns` cliff + `640`-trial noisy `37 ± 9 ns` BER bathtub + `+2`-cyc 2-FF sync shift) and `python -m tools.code_density_benchmark` (`9/9` standalone frames fit in `64` words; `5/9` overflow unrolled base-ISA).
   - **11 zero-RTL-change post-freeze protocols (frozen `v3.1-final` GDS):** `python -m tools.postfab_stretch_eval` (`USB 1.1 LS`, `CAN 2.0A`, `MDIO`, `I2S`, `WS2812B`, `Quad-SPI`, `SPI + HW CRC-16-CCITT`) and `python -m tools.unseen_protocol_challenge` (`NEC IR` baseband, `Manchester 1.000 Mbps`, `Microwire 93C46`, `10BASE-T`-style diff Manchester @ `3` cyc/half-bit). Note: `CRC-8`/`CRC-16` run in hardware on-chip; `USB LS`/`CAN 2.0A`/`10BASE-T` pre-encode framing in host TX FIFO.
   - **Self-contained v3.0 dual-lane demos:** `python tools/timing_explorer.py dual-demo --sim --mode selftest-2d` (zero-external-HW 2D scan), `selftest-ber` (384-trial hardware BER bathtub), `mitm` (SPI timing-fault injector), `bridge` (SPI->Mailbox->UART TX), and `concurrent` (SPI + UART + 32-entry LA), plus `ber-scan --sim --selftest` and `la-capture --sim --example spi-multibyte`.
   - **Core/v2/v3 protocol examples (15):** `uart`, `uart-multibyte`, `uart-rx`, `crc8-tx` (TX FIFO + CRC-8 self-check), `spi`, `spi-multibyte`, `spi-mode1..3`, `spi-responder`, `spi-flash-target` (`WAIT_EDGE_GUARD` JEDEC `0x9F` + CS-glitch guard), `i2c-fast-compliant`, `i2c-multibyte`, `i2c-100k`, `i2c-target-addr`, `jtag`, `swd`, `ps2`, and `onewire`.
   - `python tools/timing_explorer.py sweep --sim --delay-ns 23 --min-low 2 --max-low 8 --method sweep --out trace.jsonl --report report.md` & `replay trace.jsonl`
2. **Run formal, unit, differential, and Cocotb suites:**
   - `python tools/formal_invariants.py` + `sby -f formal/protocol_sequencer.sby` (SymbiYosys BMC depth 15 + unbounded k-induction depth 5 on `protocol_sequencer.v`) + `sby -f formal/project_top.sby` (top-level BMC depth 10 + k-induction depth 3 on `tt_um_harjag_21_timing_explorer`)
   - `python -m unittest discover -s tools -v` and `python -m unittest discover -s experiments -v`
   - `iverilog -g2012 -Wall` benches (`6/6`): `tb_v1_sequencer`, `tb_jtag_tap`, `formal_sequencer`, `tb_fpga_artix7`, `tb_postfab_protocols`, and `tb_unseen_protocols`
   - Full Cocotb RTL & post-PnR functional GL tests (`16/16` across v1/v2/v3 + audit regressions): `cd test && make -B`
3. **Hardware / FPGA (`fpga/artix7/README.md`):** `info.yaml` sets `clock_hz: 50000000` (`ui_in[2:1]=2'b11` for `115200` baud; `ui_in[4]` selects `FAST_BAUD`; `ui_in[3]` is `EXT_TRIG`; turnkey Digilent Arty A7-35T Vivado build script `build_arty_a7.tcl`, `program_arty_a7.tcl`, and `hw_bringup_demo.py --port ...` are ready for board arrival).

## External hardware

- Required only when testing **I2C open-drain** programs on physical hardware: external pull-up resistors (typically `2.2 kOhm`–`4.7 kOhm` to the I/O rail, sized so `R_p * C_bus <= 300 ns` for `400 kHz` or `<= 1000 ns` for `100 kHz` @ `50 MHz` `clock_hz`) on `uio[0]` (`SCL`) and `uio[1]` (`SDA`), because open-drain mode releases pins via `OE = 0` (`OUT = 0`) rather than driving high.
- Standard push-pull UART/SPI targets and logic-analyzer probes can attach directly to `uio[7:0]`. Note: all current timing sweeps, contract checks, and fuzzing studies were executed in RTL/software simulation against behavioral target models (`sim_explorer_tb.v`); no physical hardware bench measurements or fabricated CMOS5L silicon/pad characterizations exist yet.

## AI tool usage disclosure

Portions of repository planning, RTL implementation/lint cleanup, testbench/toolchain code, and documentation formatting were developed with an AI coding assistant, with every RTL, synthesis, place-and-route, DRC/LVS, and simulation result independently executed and verified in the recorded logs under `docs/`.
