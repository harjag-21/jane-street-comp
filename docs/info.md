<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

**Timing Boundary Explorer** is a reprogrammable protocol emulator designed for Tiny Tapeout IHP 130 nm CMOS5L (`8×4` tiles), allowing new protocol programs to be loaded after fabrication. Instead of fixed UART, SPI, or I2C state machines, the chip pairs a **CRC-8-verified UART control plane** (`src/project.v`) with a **deterministic single-issue 16-bit microsequencer** (`src/protocol_sequencer.v`):

- **Instruction store & state:** `64 × 16`-bit program memory (`OP_WRITE_WORD`), 8-bit pin value and direction registers (`uio_out[7:0]`, `uio_oe[7:0]`), 1-bit `last_sample`, an 8-bit MSB-first receive shift register (`sample_reg`), an 8-bit MSB/LSB-first transmit shift register (`tx_reg` + `tx_lsb_first` + `tx_od` open-drain mode), two 8-bit loop counters, a 12-bit runtime sweep parameter (`run_param` via `WAIT_PARAM`), a 16-bit free-running cycle counter (`cycle_cnt`), and an 8-entry timestamped `MARK` event FIFO.
- **Deterministic ISA (`0x0`–`0xE`, `0xF` + reserved `0xE` fault):** Single-cycle instructions (`NOP`, `OUT`, `OE`, `SAMPLE`, `JZ`, `JMP`, `SETCOUNT`, `LOOP`, `MARK`, `HALT`, atomic `OUT_SAMPLE`, `LD_TX`, `LD_TX_OD`, and `SHIFT_TX`) plus cycle-exact `WAIT`, dual-parameter `WAIT_PARAM` / `WAIT_PARAM2`, and bounded `WAIT_EDGE` holds. Illegal opcodes (`0xF` and reserved `0xE400..0xE7FF`) immediately halt in `ENG_FAULT` with `uio_oe[7:0] = 0`.
- **Host UART loader (`ui_in[0]` RX, `uo_out[0]` TX, 8N1, runtime baud selector `ui_in[2:1]`):** Uses 8-byte request frames `[0xA5, op, id, arg0..3, crc8]` and response frames `[0x5A, id, status, d0..3, crc8]` (`CRC-8/07`, including `0x19 OP_PATCH_WORD`, `0x1A`–`0x21` 1D/2D autonomous scan opcodes, and `0x1E OP_SET_CTRL`), with `ui_in[2:1]` selecting `CLKS_PER_BIT` (`00=8` fast sim, `01=104`, `10=217`, `11=434` for `115200` baud at `12/25/50 MHz`), 2-FF RX synchronization, parser timeout recovery, `imem` wipe on `BEGIN_LOAD`, and `ena & rst_n` deselection reset.
- **Selectable robustness, safety, and passive capture (`0x1E OP_SET_CTRL`):** Per-pin 2-flop input synchronizer mask (`cfg_sync_mask`, default `0x00` raw bypass; `+2` cycle deterministic shift when enabled), optional 16-bit execution cycle budget (`cfg_cycle_budget`, forcing safe Hi-Z `ENG_FAULT` with `stop_reason = CYCLE_LIMIT`), and passive input-edge capture (`cfg_cap_mask`/`cfg_cap_mode` writing `{uio_eff, cycle_cnt}` into the 8-entry event FIFO without explicit `MARK` instructions).
- **Autonomous 1D/2D timing scan controller (`0x1A`–`0x21`):** Executes 1D sweeps (`1..32` steps) or full single-load 2D grids (`nx <= 16` × `ny <= 32` via dual runtime parameters `run_param`/`run_param2`), storing column bitmaps (`scan2_grid[0..15]`) and first-failing snapshot (`fail_idx`, `fail_param`, `fail_param2`, `stop_reason`).
- **Live telemetry outputs:** `uo_out[1] = trial_active`, `uo_out[2] = prog_valid`, `uo_out[4:3] = eng_state`, `uo_out[5] = event_overflow`, `uo_out[6] = scan_active`, `uo_out[7] = scan_done`.

By loading a protocol program (such as SPI mode-0) once and sweeping the 12-bit `START` parameter (`run_param`), a host computer can locate reproducible cycle-level response boundaries and drain `MARK` event timestamps over UART.

![2D SPI Timing Surface Exploration](evidence/rtl-v11-hybrid-cartographer.png)

![Noisy Timing Boundary Characterization](evidence/rtl-v11-noisy-boundary-plot.png)

## How to test

1. **Assemble and run protocol programs against the RTL simulation bridge** (`tools/timing_explorer.py`, `tools/protocol_asm.py`):
   - `python tools/timing_explorer.py run-example --sim --example uart` (or `uart-multibyte` for 2-byte looped `LD_TX`/`SHIFT_TX` UART TX in `22` words vs `44` unrolled)
   - `python tools/timing_explorer.py run-example --sim --example spi-mode1` (`spi`, `spi-multibyte` in `20` words vs `70` unrolled, `spi-mode1`, `spi-mode2`, `spi-mode3`, or `spi-responder` for external-controller SPI target mode)
   - `python tools/timing_explorer.py run-example --sim --example i2c-fast-compliant --i2c-ack 1` (Fast-mode compliant `387.6 kHz` w/ `t_LOW=1.30 us`; `i2c-multibyte --param 62` for 2-byte looped `LD_TX_OD` I2C in `49` words at `384.6 kHz` or `99.6 kHz` w/ `--param 248`; `i2c-400k-nominal` for steady `400 kHz` / `t_LOW=1.26 us`; `i2c-100k` for `99.8 kHz` @ `50 MHz`)
   - `python tools/timing_explorer.py run-example --sim --example jtag` (IEEE 1149.1 JTAG TAP `IDCODE` read)
   - Zero-RTL-change post-fabrication stretch examples: `swd` (ARM Serial Wire Debug `DPIDR` `0x2ba01477`), `ps2` (target-clocked open-drain PS/2 receiver), `onewire` (single-wire open-drain reset + presence + read slots), and `uart-rx` (2D UART eye-diagram receiver), plus `disassemble` and `waveform` renders.
   - `python tools/timing_explorer.py sweep --sim --delay-ns 23 --min-low 2 --max-low 8 --method sweep --out trace.jsonl --report report.md` (sweeps SPI mode-0 `WAIT_PARAM` across a delayed target and writes a replayable trace)
   - `python tools/timing_explorer.py replay trace.jsonl` (verifies program CRC-8 and recomputes the boundary summary)
2. **Run repository unit and Cocotb verification suites:**
   - Software timing oracle & equal-budget tests: `python -m unittest discover -s experiments -v`
   - Explorer CLI + live-RTL bridge tests: `python -m unittest discover -s tools -v`
   - Exhaustive formal invariant suite: `python tools/formal_invariants.py` and `iverilog -g2012 -Wall -s formal_sequencer src/protocol_sequencer.v formal/formal_sequencer.v`
   - Turnkey Artix-7 FPGA wrapper bench: `iverilog -g2012 -Wall -s tb_fpga_artix7 src/protocol_sequencer.v src/project.v fpga/artix7/tt_artix7_top.v test/tb_fpga_artix7.v`
   - Standalone sequencer testbench: `iverilog -g2012 -Wall -s tb_v1_sequencer src/protocol_sequencer.v test/tb_v1_sequencer.v`
   - Full Cocotb top-level verification (`RTL` and `GATES=yes` in a path without spaces): `cd test && make -B`
3. **Hardware testing via UART / Artix-7 FPGA:** `info.yaml` configures `clock_hz: 50000000` (`50 MHz`, where `ui_in[2:1] = 2'b11` gives `115200` baud; `2'b01` matches `12 MHz` and `2'b10` matches `25 MHz`). Connect a host UART to `ui_in[0]` / `uo_out[0]` (or flash `fpga/artix7/tt_artix7_top.v` with `fpga/artix7/arty_a7_35t.xdc` on a Digilent Arty A7) and invoke `tools/timing_explorer.py --port <device> --baud <rate>`.

## External hardware

- Required only when testing **I2C open-drain** programs on physical hardware: external pull-up resistors (typically `2.2 kOhm`–`4.7 kOhm` to the I/O rail, sized so `R_p * C_bus <= 300 ns` for `400 kHz` or `<= 1000 ns` for `100 kHz` @ `50 MHz` `clock_hz`) on `uio[0]` (`SCL`) and `uio[1]` (`SDA`), because open-drain mode releases pins via `OE = 0` (`OUT = 0`) rather than driving high.
- Standard push-pull UART/SPI targets and logic-analyzer probes can attach directly to `uio[7:0]`. Note: all current timing sweeps, contract checks, and fuzzing studies were executed in RTL/software simulation against behavioral target models (`sim_explorer_tb.v`); no physical hardware bench measurements or fabricated CMOS5L silicon/pad characterizations exist yet.

## AI tool usage disclosure

Portions of repository planning, RTL implementation/lint cleanup, testbench/toolchain code, and documentation formatting were developed with an AI coding assistant, with every RTL, synthesis, place-and-route, DRC/LVS, and simulation result independently executed and verified in the recorded logs under `docs/`.
