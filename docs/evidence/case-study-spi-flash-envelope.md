# Case Study: Autonomous SPI-Flash Timing-Envelope Discovery

Instead of running hundreds of host-polled trials, a single `38`-word SPI Mode-0 program is loaded once onto the frozen `v3.1-final` ASIC RTL (`79841eb`). The chip then autonomously discovers both a sharp deterministic delay cliff and a statistical timing envelope with and without its per-pin 2-FF input synchronizer.

- **Evidence class:** RTL simulation (`tools/sim_explorer_tb.v`, **`10 ns`/cycle** sim clock vs `20 ns`/cycle at `50 MHz` nominal `info.yaml` clock). **Not measured physical silicon.**
- **Plot:** `assets/case_study_spi_flash_envelope.png`

![SPI-Flash Timing Envelope Case Study](../../assets/case_study_spi_flash_envelope.png)

## Key Quantitative Results

| Experiment | Target Model | Trials Executed On-Chip | First Safe `low_cycles` | UART Frames Used | Est. Host-Polled Equiv. (`4` frames/trial) |
|---|---|---:|---:|---:|---:|
| **A. Sharp Cliff (`OP_START_SCAN`)** | `MODE_SPI=0`, `23 ns` delay | `10` | `3` (`30 ns > 23 ns`) | `6` | `40` |
| **B1. Noisy BER (`sync_mask=0x00`)** | `MODE_SPI_NOISY=6`, `37 ± 9 ns` | `640` (`10×64`) | `5` (`50 ns > 46 ns`) | `8` | `2560` (`320.0×` fewer) |
| **B2. Noisy BER (`sync_mask=0x08`)** | `MODE_SPI_NOISY=6`, `37 ± 9 ns` | `640` (`10×64`) | `7` (`+2`-cyc 2-FF shift) | `8` | `2560` (`320.0×` fewer) |

## Empirical BER Pass Rates vs. Closed-Form Uniform CDF

| `low_cycles` (`run_param+2`) | Raw Empirical (`n=64`) | Raw Analytic CDF | 2-FF Sync Empirical (`n=64`) | 2-FF Sync Analytic CDF |
|---:|---:|---:|---:|---:|
| `2` | `0/64` (`0.000`) | `0.000` | `0/64` (`0.000`) | `0.000` |
| `3` | `3/64` (`0.047`) | `0.105` | `0/64` (`0.000`) | `0.000` |
| `4` | `42/64` (`0.656`) | `0.632` | `0/64` (`0.000`) | `0.000` |
| `5` | `64/64` (`1.000`) | `1.000` | `7/64` (`0.109`) | `0.105` |
| `6` | `64/64` (`1.000`) | `1.000` | `36/64` (`0.562`) | `0.632` |
| `7` | `64/64` (`1.000`) | `1.000` | `64/64` (`1.000`) | `1.000` |
| `8` | `64/64` (`1.000`) | `1.000` | `64/64` (`1.000`) | `1.000` |
| `9` | `64/64` (`1.000`) | `1.000` | `64/64` (`1.000`) | `1.000` |
| `10` | `64/64` (`1.000`) | `1.000` | `64/64` (`1.000`) | `1.000` |
| `11` | `64/64` (`1.000`) | `1.000` | `64/64` (`1.000`) | `1.000` |

## Takeaway

The on-chip autonomous scanner reproduces the sharp `23 ns` delay boundary (`low_cycles = 3`) and tracks the full `37 ± 9 ns` jitter transition region across `640` hardware trials per run while cutting simulated host UART control traffic by **`~320.0×`** relative to host-polled trials. Enabling the per-pin 2-FF synchronizer (`sync_mask=0x08`) shifts the entire measured envelope cleanly by **`+2` cycles**, directly exposing synchronizer latency inside the timing budget.

## Reproduce

```bash
python -m tools.case_study_spi_flash --plot-out assets/case_study_spi_flash_envelope.png --md-out docs/evidence/case-study-spi-flash-envelope.md
```
