# Post-Freeze Protocol Porting Study (3 Unplanned Protocols)

To test whether the frozen `v3.1-final` microsequencer (`79841eb`) cleanly handles genuinely distinct protocol styles never targeted during RTL design, 3 additional protocols were authored in `tools/protocol_dsl.py` with **zero bytes changed in `src/` or `info.yaml`**:

- **Pulse-distance timing:** NEC IR baseband (`9 ms` / `4.5 ms` leader + `1u`/`3u` bit encoding).
- **Self-clocked bi-phase coding:** IEEE 802.3 Manchester (`1.000 Mbps`, no separate clock pin).
- **Active-HIGH CS + odd bit-length command:** Microwire `93C46` 3-wire EEPROM (9-bit command + dummy `0` + 16-bit read).

> **Honest framing:** Because these were authored by the project team (not an external blind evaluator), this is framed as a **post-freeze porting study** rather than an independent blind benchmark.

## Compiled Footprint & Safety

| Protocol | DSL Lines | Words / 64 | TX FIFO (B) | Safety Verdict | Key Honest Notes |
|---|---:|---:|---:|---|---|
| **NEC IR Baseband** | `~22` | `59` | `4` | `SAFE_TO_RUN` | `run_param`-scalable (`4017` -> `562.52 µs`, `+0.004%` @ `50 MHz`); baseband envelope (needs external 38 kHz IR carrier); drives `uio[7]` scratch loopback |
| **Manchester `1.000 Mbps`** | `~20` | `50` | `3` | `SAFE_TO_RUN` | IEEE 802.3 bi-phase (`25` cyc/half-bit @ `50 MHz`); drives `uio[7]` scratch loopback |
| **Microwire `93C46` Read** | `~25` | `37` | `0` | `SAFE_TO_RUN` | Active-HIGH `CS`, odd 9-bit command (`0x195`), dummy `0` bit, 16-bit read (`0xBEEF`) |

## Independent Pin-Level Verilog Decoder Output

```text
OK [1/3] NEC IR baseband: frame=00,ff,45,ba AGC=2466cyc LDR=1239cyc STOP=148cyc
OK [2/3] Manchester 1.000 Mbps: pre=0xa payload=0xa53c (25/25 cyc half-bits)
OK [3/3] Microwire 93C46 Read: CS=HIGH cmd9=0x195 data=0xbeef
PASS: unseen 3/3 post-freeze protocols verified on frozen v3.1-final silicon (NEC-IR, Manchester-1Mbps, Microwire-93C46)
```

## Reproduce

```bash
python -m tools.unseen_protocol_challenge --md-out docs/evidence/unseen-protocol-challenge.md
```
