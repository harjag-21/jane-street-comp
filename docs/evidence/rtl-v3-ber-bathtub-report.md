# v3.0 Hardware BER / Bathtub Scanner Evidence Report

Live Icarus Verilog RTL measurement (`IcarusSimTransport`) executing the autonomous on-chip BER / Bathtub scan engine (`0x24 OP_CFG_BER_SCAN`, `0x25 OP_START_BER_SCAN`) with `Lane 0` driving SPI Mode-0 and `Lane 1` acting as a zero-external-hardware LFSR-jittered (`0..7` cycles, seed `0xACE1`) wired-AND SPI responder.

## Summary Metrics

- **Autonomous scan configuration:** `param_start=3`, `param_step=1`, `num_steps=12`, `repeats=32` -> **`384` hardware trials** (`expected=0xaa`)
- **Totals (16-bit readback):** `94` pass / `290` fail
- **Total RTL execution cycles:** `51508` (`1.030 ms` @ `50 MHz`)
- **UART frame overhead:** `73` total UART frames (vs `~1202` frames required for equivalent host-driven trial polling)

## Per-Delay Pass Counts & 95% Wilson Confidence Intervals

| Step | `run_param` (`low_cycles`) | Passes / Repeats | Pass Rate (%) | 95% Wilson CI (%) |
|---|---|---|---|---|
| 0 | 3 | 0 / 32 | 0.0% | [0.0%, 10.7%] |
| 1 | 4 | 0 / 32 | 0.0% | [0.0%, 10.7%] |
| 2 | 5 | 0 / 32 | 0.0% | [0.0%, 10.7%] |
| 3 | 6 | 0 / 32 | 0.0% | [0.0%, 10.7%] |
| 4 | 7 | 1 / 32 | 3.1% | [0.5%, 15.7%] |
| 5 | 8 | 0 / 32 | 0.0% | [0.0%, 10.7%] |
| 6 | 9 | 0 / 32 | 0.0% | [0.0%, 10.7%] |
| 7 | 10 | 2 / 32 | 6.2% | [1.7%, 20.2%] |
| 8 | 11 | 11 / 32 | 34.4% | [20.4%, 51.7%] |
| 9 | 12 | 16 / 32 | 50.0% | [33.6%, 66.4%] |
| 10 | 13 | 32 / 32 | 100.0% | [89.3%, 100.0%] |
| 11 | 14 | 32 / 32 | 100.0% | [89.3%, 100.0%] |

## Scope & Interpretation

- All trials ran autonomously between `Lane 0` and `Lane 1` across the registered internal wired-AND crossbar in live Icarus RTL simulation (`clk = 50 MHz` equivalent). Jitter (`0..7` cycles) comes deterministically from `Lane 1`'s hardware Galois LFSR (`WAIT_LFSR`), validating probabilistic bathtub characterization prior to silicon bring-up.
