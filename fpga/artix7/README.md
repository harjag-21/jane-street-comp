# Digilent Arty A7-35T FPGA Bring-Up Kit

Turnkey build, program, wiring, and evidence kit for running the **exact frozen `v3.1-final` Timing Boundary Explorer RTL** (`src/project.v` + `src/protocol_sequencer.v`, `50 MHz` core clock via `100 MHz / 2` `BUFG`) on a **Digilent Arty A7-35T** (`xc7a35ticsg324-1L`).

> **Safety rule:** All physical bench runs must save outputs with `evidence_class: "fpga_measured"` under a separate directory (e.g. `docs/evidence/fpga/`) so measured hardware data is never mixed with RTL simulation.

---

## 1. Build & Program Bitstream (2 Commands)

Prerequisites: Vivado (free Standard edition), USB cable to Arty A7 `PROG/UART` port, Python 3.11+ with `pyserial` (`pip install pyserial`).

```bash
# 1. Synthesize, place, route, and emit fpga/artix7/build/tt_artix7_top.bit
vivado -mode batch -source fpga/artix7/build_arty_a7.tcl

# 2. Flash bitstream over JTAG (volatile SRAM; re-flash after power cycle)
vivado -mode batch -source fpga/artix7/program_arty_a7.tcl
```

Set onboard switches before running host scripts:
- **`SW[1:0] = 2'b11`** (`SW0=UP, SW1=UP`): selects `115200` baud @ `50 MHz` (`div=434`).
- **`SW[2] = 0`** (`DOWN`): normal baud (`UP` enables `FAST_BAUD`, `~926 kbaud`).
- **`BTN[0]`**: hardware `EXT_TRIG` (`ui_in[3]`).
- **`CPU_RESET`**: active-low reset (`C2`, synchronized internally via 2-FF release).

---

## 2. Run Turnkey Bring-Up Demo

```bash
# Dry-run in simulation right now (tags output as rtl_simulated)
python fpga/artix7/hw_bringup_demo.py --sim --out fpga/artix7/out_sim

# On real Arty A7-35T (replace COM5 with /dev/ttyUSB1 on Linux)
python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target none --out docs/evidence/fpga/bareboard

# With attached external target:
python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target spi-flash  --out docs/evidence/fpga/spi_flash
python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target spi-scan   --expect 0xEF --out docs/evidence/fpga/spi_scan
python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target spi-ber    --expect 0xEF --out docs/evidence/fpga/spi_ber
python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target i2c-eeprom --i2c-addr 0x50 --out docs/evidence/fpga/i2c_eeprom
python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target i2c-sweep  --i2c-addr 0x50 --out docs/evidence/fpga/i2c_sweep
python fpga/artix7/hw_bringup_demo.py --port COM5 --baud 115200 --target ws2812b    --out docs/evidence/fpga/ws2812b
```

> **Physical timing-cliff recipe:** On `i2c-sweep`, start with `10 kΩ` pull-ups on `JA1`/`JA2` (slower RC rise time triggers an early physical NACK/corruption cliff in the `run_param=248→10` sweep), then swap to `2.2 kΩ` pull-ups and re-run to observe the cliff shift upward in frequency. On `spi-ber`, optionally place `1 kΩ` series + `100 pF` to GND on `MISO` (`JA4`) to expose a real physical transition band and compare `sync_mask=0x00` vs `0x08` (`+2` cycles).

---

## 3. Exact Arty A7-35T Pin Map (`arty_a7_35t.xdc`)

### Pmod JA (`pmod_uio[7:0]`, `3.3 V LVCMOS33`)

| Signal | FPGA Pin | Pmod JA Header | Pull-Up | Typical Role |
|---|---:|---|---|---|
| `pmod_uio[0]` | `G13` | `JA1` | Internal weak pull-up | `CS#` (SPI) / `SCL` (I²C) / `DIN` (WS2812B) |
| `pmod_uio[1]` | `B11` | `JA2` | Internal weak pull-up | `SCLK` (SPI) / `SDA` (I²C) |
| `pmod_uio[2]` | `A11` | `JA3` | None | `MOSI` (SPI) |
| `pmod_uio[3]` | `D12` | `JA4` | None | `MISO` (SPI) |
| `pmod_uio[4]` | `D13` | `JA7` | None | General protocol I/O |
| `pmod_uio[5]` | `B18` | `JA8` | None | General protocol I/O |
| `pmod_uio[6]` | `A18` | `JA9` | None | General protocol I/O |
| `pmod_uio[7]` | `K16` | `JA10` | None | Scratch loopback (WS2812B) / general I/O |

### Status LEDs (`uo_out[7:1]`)
`LD0 (H5)` = `trial_active`, `LD1 (J5)` = `prog_valid`, `LD2..3 (T9, T10)` = `eng_state`, `LD4 (E1)` = `event_overflow`, `LD5 (F6)` = `scan_active`, `LD6 (G6)` = `scan_done`.

---

## 4. External Target Wiring (`3.3 V` Logic Only!)

| Target Module | Power | Ground | Signal Connections | Required Extras |
|---|---|---|---|---|
| **W25Q SPI Flash** (`3.3 V`) | `JA VCC (3.3V)` | `JA GND` | `CS#->JA1`, `CLK->JA2`, `DI/MOSI->JA3`, `DO/MISO->JA4` | Tie `/WP` and `/HOLD` to `3.3 V` if exposed |
| **24C02 / AT24C I²C EEPROM** | `JA VCC (3.3V)` | `JA GND` | `SCL->JA1`, `SDA->JA2` | **`4.7 kΩ` pull-up resistors** from `JA1` & `JA2` to `3.3 V` (mandatory for open-drain) |
| **WS2812B LED Strip** | External `5 V` | **Common GND** | `DIN->JA1` (`JA10` left unconnected for internal loopback) | Small `330 Ω` series resistor on `DIN`; use `3.3 V→5 V` shifter if strip misses `3.3 V` `V_IH` |
| **USB Logic Analyzer (Saleae-clone)** | USB | `JA GND` | `CH0..CH3 -> JA1..JA4` | Sample at `24 MHz` in **PulseView / sigrok** (save `.sr` + PNG screenshot) |

---

## 5. `FPGA-Measured` Evidence Template (Fill Only After Real Bench Runs)

```markdown
## Physical FPGA Measurement (`evidence_class: fpga_measured`)
- **Board / Part:** Digilent Arty A7-35T (`xc7a35ticsg324-1L`)
- **Vivado version & build slack:** WNS = ___ ns, WHS = ___ ns, LUTs = ___, FFs = ___
- **Git commit / RTL tag:** *(record `git rev-parse --short HEAD`)* / frozen `v3.1-final` (`79841eb`)
- **Bare-board crossbar self-test:** 2D = ___/64 pass, BER = ___/320 pass (`counts = [...]`)
- **Attached target(s) tested:** W25Q__ (`JEDEC ID = 0x______`), 24C02 (`ACK/NACK`), WS2812B
- **PulseView capture & board photo paths:** `docs/evidence/fpga/...`
- **What this establishes:** Real 50 MHz FPGA hardware execution, UART framing, and I/O pin timing.
- **What this does NOT establish:** Fabricated IHP SG13CMOS5L ASIC silicon or CMOS5L pad timing.
```
