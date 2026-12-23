# v3.0 Dual-Lane Crossbar, Protocol Bridge, Guards & LA Evidence Report

All measurements below come directly from live Icarus Verilog RTL simulation of `tt_um_harjag_21_timing_explorer` (`exp/v3-flagship`).

## 1. Zero-External-Hardware Crossbar 2D Self-Test (`8 x 12 = 96` points)

- **Totals:** `44` pass / `52` fail in `80` UART frames (zero external target attached; `uio_in=0xFF`).
- **Column bitmasks (`X = 0..7`):** `[4088, 4080, 4064, 4032, 3968, 3840, 3584, 3072]` (exact `Y >= X + 5` diagonal boundary).

## 2. Dual-Lane Crossbar Modes (MiTM, Protocol Bridge, Concurrent)

- **MiTM SPI Timing-Fault Injector:** Lane 0 intercepted `sample_reg=0xa5`, Lane 1 injected upstream response -> upstream captured `i2c_rx_byte=0x5a`, `spi_mosi_rx=0xa5`, Lane 1 `sample_reg=0x3d`.
- **Hardware SPI -> Mailbox -> UART TX Bridge:** SPI host byte `0xC3` received on Lane 0, pushed via 1-byte registered mailbox (`MBOX_SEND_SAMPLE` -> `MBOX_RECV_TX`), and emitted on `uio[4]` as valid 8N1 UART frame (`uart_mon_byte=0xc3`, `uart_mon_seen=True`).

## 3. Stateful Protocol Targets (`WAIT_EDGE_GUARD`, `CMP_EQ`), TX FIFO & CRC-8

- **SPI Flash JEDEC Target (`WAIT_EDGE_GUARD` + `CMP_EQ`):** valid `0x9F` command -> logged `0x9f` in `226` cycles (answered JEDEC `0xef`); premature `CS_N` deassertion glitch -> immediate guard abort tag `0xee` in `15` cycles (`target_seen=False`).
- **Open-Drain I2C Target Address Matcher (`0x50` -> `0xA0`):** address `0x50+W` -> ACK + `sample=0x5a` (`tag=0x5a`, `i2c_od_fault=False`); non-matching `0x42` -> released SDA cleanly (`tag=0xff`).
- **8-Byte Replayable TX FIFO + CRC-8 (`poly=0x07`):** pushed `2` bytes `[0xA5, 0x3C]`, appended computed CRC-8 `0xed` (`expected=0xed`), final self-check residue = `0`.
- **Hardware `EXT_TRIG` (`ui_in[3]`) & `FAST_BAUD` (`ui_in[4]` @ `div=13`):** fast-baud `OP_PING_INFO(1)` -> `version=3, lanes=2, fifo=8`; engine held `ENG_RUN` while `EXT_TRIG=0` then resumed to `ENG_HALTED` (`last_sample=1`, `tag=0x77`).

## 4. 32-Entry Hardware Logic Analyzer (`cfg_la_en=1`)

# Concurrent Dual-Lane Hardware LA Capture (SPI + UART)

- **Captured transitions:** `30 / 32` (`overflow=False`, `span_cycles=85`, `step=1`)

```text
STEP      : 0000000000111111111122222222223333333333444444444455555555556666666666777777777788888
MOD10     : 0123456789012345678901234567890123456789012345678901234567890123456789012345678901234
SPI_CS    : 1110000000000000000000000000000000000000000000000000110000000000000000000000000000000
SPI_CLK   : 0000000110000110000110000110000110000110000110000110000000001111110000001111110000001
MOSI      : 0000000001111110000001111110000001111110000001111110000000000000000000000000001111111
MISO      : 1111111111111111111111111111111111111111111111111111111111111111111111111111111111111
UART_TX   : 1111111111000000000000000011111111111111110000000011111111111111110000000011111111111
```

| Idx | Delta | ts_cycles | `uio[7:0]` |
|---|---|---|---|
| 0 | 0 | 0 | `0xf9` |
| 1 | 2 | 3 | `0xf8` |
| 2 | 3 | 7 | `0xfa` |
| 3 | 1 | 9 | `0xfc` |
| 4 | 0 | 10 | `0xec` |
| 5 | 2 | 13 | `0xee` |
| 6 | 1 | 15 | `0xe8` |
| 7 | 3 | 19 | `0xea` |
| 8 | 1 | 21 | `0xec` |
| 9 | 3 | 25 | `0xee` |
| 10 | 0 | 26 | `0xfe` |
| 11 | 0 | 27 | `0xf8` |
| 12 | 3 | 31 | `0xfa` |
| 13 | 1 | 33 | `0xfc` |
| 14 | 3 | 37 | `0xfe` |
| 15 | 1 | 39 | `0xf8` |

