# Post-Freeze Protocol Porting Study (4 Unplanned Protocols)

To test whether the frozen `v3.1-final` microsequencer (`79841eb`) cleanly handles genuinely distinct protocol styles never targeted during RTL design, 4 additional protocols were authored in `tools/protocol_dsl.py` with **zero bytes changed in `src/` or `info.yaml`**:

- **Pulse-distance timing:** NEC IR baseband (`9 ms` / `4.5 ms` leader + `1u`/`3u` bit encoding).
- **Self-clocked bi-phase coding:** IEEE 802.3 Manchester (`1.000 Mbps`, no separate clock pin).
- **Active-HIGH CS + odd bit-length command:** Microwire `93C46` 3-wire EEPROM (9-bit command + dummy `0` + 16-bit read).
- **High-rate differential Manchester (`3` cyc/half-bit):** Dual-lane `10BASE-T`-style `TD+`/`TD-` burst (`0x55, 0x55, 0xD5, 0xA5` + `TP_IDL`).

> **Honest framing:** Because these were authored by the project team (not an external blind evaluator), this is framed as a **post-freeze porting study** rather than an independent blind benchmark.

## 10BASE-T Clock-Quantization Analysis

| Core Clock | Cycles / Half-Bit | Half-Bit Duration | Bit Rate | Error vs. 10.000 Mbps | Slow-Corner STA Margin (`70.89 MHz`) |
|---:|---:|---:|---:|---:|---:|
| `50.0 MHz` *(nominal `info.yaml`)* | `3` | `60.000 ns` | `8.333 Mbps` | `-16.67%` | `+5.89 ns` |
| **`60.0 MHz`** | **`3`** | **`50.000 ns`** | **`10.000 Mbps`** | **`0.00%`** | **`+2.56 ns`** |

## Compiled Footprint & Safety

| Protocol | DSL Lines | Words / 64 | TX FIFO (B) | Safety Verdict | Key Honest Notes |
|---|---:|---:|---:|---|---|
| **NEC IR Baseband** | `~22` | `59` | `4` | `SAFE_TO_RUN` | `run_param`-scalable (`4017` -> `562.52 µs`, `+0.004%` @ `50 MHz`); baseband envelope (needs external 38 kHz IR carrier); drives `uio[7]` scratch loopback |
| **Manchester `1.000 Mbps`** | `~20` | `50` | `3` | `SAFE_TO_RUN` | IEEE 802.3 bi-phase (`25` cyc/half-bit @ `50 MHz`); drives `uio[7]` scratch loopback |
| **Microwire `93C46` Read** | `~25` | `37` | `0` | `SAFE_TO_RUN` | Active-HIGH `CS`, odd 9-bit command (`0x195`), dummy `0` bit, 16-bit read (`0xBEEF`) |
| **10BASE-T-Style Diff Manchester** | `~18` | `57/lane` | `8/lane` | `SAFE_TO_RUN` | Dual-lane `OP_START_DUAL(3)`, exact `3` cyc/half-bit (`0` skew, `0` seam jitter, `TP_IDL=15` cyc). Exact `10.000 Mbps` @ **`60.0 MHz`** (within `70.89 MHz` slow STA; `8.333 Mbps` @ nominal `50.0 MHz`). Host-expanded `32`-bit burst (`55,55,D5,A5`, not a 64B frame); digital CMOS only (needs ext. transformer/analog front end) |

## Independent Pin-Level Verilog Decoder Output

```text
OK [1/4] NEC IR baseband: frame=00,ff,45,ba AGC=2466cyc LDR=1239cyc STOP=148cyc
OK [2/4] Manchester 1.000 Mbps: pre=0xa payload=0xa53c (25/25 cyc half-bits)
OK [3/4] Microwire 93C46 Read: CS=HIGH cmd9=0x195 data=0xbeef
OK [4/4] 10BASE-T diff Manchester: octets=55,55,d5,a5 (64 half-bits x 3 cyc, 0 skew, TP_IDL=15 cyc)
PASS: unseen 4/4 post-freeze protocols verified on frozen v3.1-final silicon (NEC-IR, Manchester-1Mbps, Microwire-93C46, 10BASE-T-Diff)
```

## Reproduce

```bash
python -m tools.unseen_protocol_challenge --md-out docs/evidence/unseen-protocol-challenge.md
```
