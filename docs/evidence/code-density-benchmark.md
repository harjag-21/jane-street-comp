# Code-Density Benchmark: 64-Word Microsequencer vs. Unrolled Bit-Bang & RP2040 PIO

Our chip intentionally uses **64 × 16-bit flip-flop instruction memory per lane** (no SRAM macro). This benchmark measures how much standalone framed protocol logic actually fits inside those 64 words thanks to `OP_TX` (`LD_TX` / `LD_TX_OD` / `SHIFT_TX`) and the `8`-byte replayable `TX FIFO`, compared transparently against unrolled base-ISA bit-banging and published RP2040 PIO inner-loop references.

![Code Density Comparison](../../assets/code_density_comparison.png)

| Protocol | Unrolled Base-ISA (w) | Explorer `v3.1` (w / 64) | Density Gain | RP2040 PIO Ref (`pico-examples`) |
|---|---:|---:|---:|---|
| **UART TX 1B** | `24` | **`24`** | `1.00×` | `4` *(inner TX loop only (needs ARM CPU))* |
| **UART TX 2B** | `44` | **`22`** | `2.00×` | `4` *(inner TX loop only (needs ARM CPU))* |
| **SPI Mode 0 1B** | `38` | **`38`** | `1.00×` | `2` *(2-insn clock/data loop only (needs ARM CPU for CS))* |
| **SPI Mode 0 2B** | `70` *(overflow)* | **`20`** | `3.50×` | `2` *(2-insn loop only (needs ARM CPU for CS/FIFO))* |
| **I2C Write 1B** | `62` | **`62`** | `1.00×` | `13` *(PIO i2c.pio body (needs ARM CPU for cmd stream))* |
| **I2C Write 2B** | `105` *(overflow)* | **`49`** | `2.14×` | `13` *(PIO i2c.pio body (needs ARM CPU for cmd stream))* |
| **WS2812B 24b** | `101` *(overflow)* | **`22`** | `4.59×` | `4` *(4-insn pulse loop only (needs ARM CPU for reset))* |
| **I2S Stereo 32b** | `140` *(overflow)* | **`30`** | `4.67×` | — *(varies by pico-extras audio_i2s)* |
| **JTAG IDCODE 32b** | `126` *(overflow)* | **`50`** | `2.52×` | — *(typically CPU-orchestrated on RP2040)* |

## Honest Interpretation

- **Without `OP_TX` + `TX FIFO`, `5/9` tested protocols overflow `64` words.** With them, **all `9/9` fit comfortably** (`20`–`62` words, with typical `20`–`50` words) as **complete, CPU-free standalone transactions**.
- **Fair comparison to RP2040 PIO:** Published `pico-examples/pio` programs are dramatically smaller (`2`–`13` instructions) because they implement only the inner shift/timing loop and rely on a **dual-core ARM Cortex-M0+ CPU** to manage chip-select, framing, turnaround, retries, and sweep logic. By contrast, our `v3.1` word counts include **all framing, CS/WS control, turnaround, `MARK` timestamps, and `HALT`** with **zero on-chip CPU**. SRAM-backed Tiny Tapeout competitors still hold an undisputed capacity advantage for very long or stateful multi-frame protocols.

## Reproduce

```bash
python -m tools.code_density_benchmark --plot-out assets/code_density_comparison.png --md-out docs/evidence/code-density-benchmark.md
```
