# Post-Fab Stretch Protocols Report (`v3.1-final`, Zero RTL Changes)

All **7** protocols below were compiled from declarative Python (`tools/protocol_dsl.py`) into the frozen `64 × 16` Timing Boundary Explorer ISA (`src/` and `info.yaml` untouched relative to `v3.1-final` / `79841eb`) and verified by an **independent pin-level Verilog testbench** (`test/tb_postfab_protocols.v`) driving real 8N1 CRC-8 UART frames at `50 MHz` (`20 ns`/cycle).

- **Simulation scope:** RTL (`iverilog -g2012 -Wall`, `0` warnings); does not claim fabricated silicon.
- **Verification vector artifact:** `test/postfab_vectors.hex` (auto-generated from `tools/protocol_dsl.py`).
- **Result:** `PASS: postfab 7/7 stretch protocols verified on frozen v3.1-final silicon (USB-LS, CAN2.0A, MDIO, I2S, WS2812B, QSPI, CRC16)`

## Compiled Programs & Static Safety Verdicts

| Program | Words / 64 | TX FIFO (B) | Safety Verdict | Min / Max Cycles | Key Parameter |
|---|---:|---:|---|---|---|
| `usb_ls_lane0_dp` | `23` | `5` | `SAFE_TO_RUN` | `1227 / 1227` | USB 1.1 LS OUT Token (1515152 bps) |
| `usb_ls_lane1_dm` | `23` | `5` | `SAFE_TO_RUN` | `1227 / 1227` | USB 1.1 LS OUT Token (1515152 bps) |
| `can20a_tx` | `29` | `7` | `SAFE_TO_RUN` | `3156 / 3156` | CAN 2.0A Standard Frame (1000000 bps) |
| `mdio_read` | `44` | `0` | `SAFE_TO_RUN` | `1294 / 1294` | IEEE 802.3 Clause 22 MDIO Read (2.50 MHz MDC) |
| `i2s_stereo_tx` | `30` | `4` | `SAFE_TO_RUN` | `290 / 290` | Philips I2S 16-bit Stereo TX (6.25 MHz BCLK) |
| `ws2812b_tx` | `22` | `3` | `SAFE_TO_RUN` | `4002 / 4026` | WS2812B 1-Wire RGB LED (GRB) |
| `qspi_nibble` | `33` | `0` | `SAFE_TO_RUN` | `35 / 35` | Quad-SPI 4-Bit Nibble TX/RX (12.50 MHz SCLK) |
| `crc16_ccitt_tx` | `25` | `4` | `SAFE_TO_RUN` | `317 / 317` | SPI + HW CRC-16-CCITT (CRC=0x5349) |

## Independent Pin-Level Verilog Decoder Output

```text
OK [1/7] USB 1.1 LS dual-lane: SYNC=0x80 PID=0xe1 B2=0xbf B3=0xe9 CRC5_wire=0x1d res=0x0c SE0=66cyc J=33cyc
OK [2/7] CAN 2.0A open-drain: ID=0x123 DLC=2 DATA=a5,3c CRC15=0x77d3 ACK_MARK=0x000000ac EOF=OK
OK [3/7] IEEE 802.3 MDIO Read: pre=32 hdr=0x18a2 TA_HiZ=1 data=0x5a3c
OK [4/7] Philips I2S 16b stereo: L=0x1234 R=0xabcd (1-BCLK delay verified)
OK [5/7] WS2812B GRB=0xa53cf0 T0H=400..400ns T1H=800..800ns RST=50us
OK [6/7] Quad-SPI nibble: TX=0xa5 RX=0xc9 (4-bit wide)
OK [7/7] SPI+CRC16-CCITT: wire_crc=0x5349 exp=0x5349 hw_res=0x0000 sw_res=0x0000
PASS: postfab 7/7 stretch protocols verified on frozen v3.1-final silicon (USB-LS, CAN2.0A, MDIO, I2S, WS2812B, QSPI, CRC16)
```

## Protocol-Specific Wire Checks Enforced

| # | Protocol | Engine Features Exercised (On-Chip vs Host-Compiled) | Strict Independent Checks |
|---:|---|---|---|
| 1 | USB 1.1 Low-Speed (`1.515 Mbps`, `+1.01%`) | **On-chip:** dual-lane lockstep `OP_START_DUAL(mask=3)`, TX FIFO, LSB-first, `SE0+J`; **host-compiled into TX FIFO:** NRZI, 6-bit bit-stuffing, `CRC-5` | Complementary `D+/D-` every bit, NRZI decode, bit-destuff, `SYNC=0x80`, `PID=0xE1`, `CRC-5` residual `0x0C`, `SE0=66 cyc`, `EOP J=33 cyc`, lane `MARK` tags `0xA1`/`0xB1` |
| 2 | CAN 2.0A Standard Frame (`1.000 Mbps`) | **On-chip:** strict open-drain `LD_TX_FIFO(od=1)`, MSB-first, live `ACK` slot + EOF; **host-compiled into TX FIFO:** 5-bit bit-stuffing, `CRC-15` | Cycle-by-cycle `!(uio_oe[0] && uio_out[0])`, bit-destuff, `ID=0x123`, `DLC=2`, `DATA=0xA5,0x3C`, independent `CRC-15=0x77D3`, `CRC_DELIM=1`, dominant `ACK` (`MARK 0xAC`), `ACK_DELIM + 7× EOF` |
| 3 | IEEE 802.3 Clause 22 MDIO Read (`2.50 MHz MDC`) | 32-bit loop preamble, `SHIFT_TX`, Hi-Z turnaround (`TA` bit-1 not checked for missing-PHY error), `OUT_SAMPLE` | 32 preamble `1`s, exact 14-bit header `0x18A2` (`ST=01, OP=10, PHY=5, REG=2`), `TA` Hi-Z verified (`uio_oe[0]==0`), PHY response `0x5A3C` captured in two `MARK_SAMPLE` events |
| 4 | Philips I2S 16-bit Stereo TX (`6.25 MHz BCLK`) | 4-byte TX FIFO, `SHIFT_TX` preserving `WS` pin | Exact 1-BCLK `WS`-to-MSB Philips delay on both channels, decoded `L=0x1234`, `R=0xABCD` |
| 5 | WS2812B 1-Wire RGB LED (GRB) | Reserves `uio[7]` as actively driven (`uio_oe[7]=1`) scratch loopback (`loopback_mask=0x80`) for `SHIFT_TX -> SAMPLE -> JZ` | All 24 pulses decoded to `0xA53CF0`, `T0H=400 ns`, `T1H=800 ns`, `T0L/T1L` within spec, final reset pulse `50 µs` (`>= 2500` cycles) |
| 6 | Quad-SPI 4-Bit Nibble TX/RX (`12.50 MHz SCLK`) | Wide 4-pin `OUT`, direction turnaround `OE 0x3F -> 0x30`, multi-pin `SAMPLE` | Two 4-bit TX nibbles match `0xA5`, target returns `0xC9` across two 4-bit RX nibbles matching `MARK_SAMPLE` |
| 7 | SPI + Hardware `CRC-16-CCITT` (`poly=0x1021`, `init=0xFFFF`) | **On-chip HW `CRC-16`** (`OP_CFG_CRC_RX(mode=2)`), TX FIFO, dual `CRC_TO_TX_HI` | 4 payload bytes (`"1234"`) + `CRC=0x5349`, independent Verilog CRC-16 residue `0x0000`, on-chip `crc_reg_o == 0x0000` |

> **Honest encoding boundary:** `CRC-8` (`crc8-tx`) and `CRC-16-CCITT` (`#7` above) compute CRC **in hardware on-chip**. `USB 1.1 LS` (NRZI, 6-bit bit-stuffing, `CRC-5`) and `CAN 2.0A` (5-bit bit-stuffing, `CRC-15`) pre-encode payloads host-side in `tools/protocol_dsl.py` into the 8-byte `TX FIFO` while the ASIC executes cycle-exact dual-lane lockstep / strict open-drain framing and live `ACK` sampling. `WS2812B` reserves `uio[7]` (`oe=1`) for scratch loopback, and `MDIO` releases `MDIO` to Hi-Z during `TA=Z0` without flagging a missing PHY on `TA` bit 1.

## Reproduce

```bash
python -m tools.postfab_stretch_eval --md-out docs/evidence/rtl-v31-postfab-stretch-protocols.md
```
