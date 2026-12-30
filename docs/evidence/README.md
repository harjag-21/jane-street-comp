# Evidence Index — `tt_um_harjag_21_timing_explorer`

Start here to navigate the verification reports, physical signoff logs, post-freeze protocol studies, and historical archive under `docs/evidence/` (plus key formal proofs under `formal/` and figures under `assets/`).

> **Evidence-class hygiene:** Keep simulation, formal proofs, post-PnR timing signoff, gate-level functional tests (no SDF), and measured hardware strictly separate. **No fabricated CMOS5L silicon or physical FPGA measurements exist yet.**

---

## 1. Current `v3.1-final` Silicon, Formal & Showcase Evidence

Frozen silicon baseline: tag `v3.1-final` (`79841eb` / hardened RTL `97f09bf`; zero bytes modified in `src/` or `info.yaml` afterward).

| Artifact | Evidence Class | Summary |
|---|---|---|
| [`rtl-v3-hardened-metrics.json`](rtl-v3-hardened-metrics.json) | Place-and-route / signoff | Exact LibreLane metrics (`47,233` stdcells, `56.76%` util, `70.89 MHz` slow, `+157.6 ps` fast hold, `19.286 mW` @ `50 MHz`, `0` hard DRC/LVS/antenna/PG errors) |
| [`rtl-v3-postpnr-timing-power-signoff.md`](rtl-v3-postpnr-timing-power-signoff.md) | Place-and-route / STA | Multi-corner `f_max` (`slow`/`typ`/`fast`), hold slack, IR drop, and non-blocking STA warnings (`24` slow / `0` typ / `0` fast `max_slew`, `2` `max_cap`, `19` `max_fanout`) |
| [`../../formal/protocol_sequencer.sby`](../../formal/protocol_sequencer.sby) | Formal SMT (SymbiYosys + Z3) | Sequencer proof: `bmc` (`depth 15`) + unbounded k-induction `prove` (`depth 5`) over `src/protocol_sequencer.v` |
| [`../../formal/project_top.sby`](../../formal/project_top.sby) | Formal SMT (SymbiYosys + Z3) | Top-level chip proof (`formal/project_formal_top.v`): `bmc` (`depth 10`) + k-induction `prove` (`depth 3`) over `tt_um_harjag_21_timing_explorer` (reset/`ena` Hi-Z, `uo_out` invariants, plus both in-situ `u_lane0`/`u_lane1` whitebox SVA blocks) |
| [`formal-verification-report.md`](formal-verification-report.md) / [`.json`](formal-verification-report.json) | Exhaustive RTL invariant check | `6/6` exhaustive checks (`0` counterexamples across `9,487+` OD, illegal-op, cycle-budget, collision, and `WAIT_EDGE_GUARD` cases) |
| [`rtl-v3-ber-bathtub-report.md`](rtl-v3-ber-bathtub-report.md) | RTL simulation | Autonomous hardware BER bathtub scan (`OP_CFG_BER_SCAN` / `OP_START_BER_SCAN`) vs Wilson CIs |
| [`rtl-v3-dual-lane-report.md`](rtl-v3-dual-lane-report.md) | RTL simulation | Dual-lane wired-AND crossbar, `selftest-2d`, `selftest-ber`, `mitm`, `bridge`, `concurrent` + 32-entry RLE LA |
| [`rtl-v3-bathtub-crossbar.png`](rtl-v3-bathtub-crossbar.png) | RTL simulation figure | Hardware BER bathtub and zero-external-HW crossbar 2D self-test plot |
| [`SHOWCASE_WALKTHROUGH.md`](SHOWCASE_WALKTHROUGH.md) | RTL simulation | End-to-end single-run walkthrough (`tools/run_showcase.py`) |

---

## 2. Phase 1 Showcase, Code-Density & Post-Freeze Protocol Studies

All experiments below ran on the **exact frozen `v3.1-final` RTL (`79841eb`)** with zero changes to `src/` or `info.yaml`.

| Artifact | Evidence Class | Summary |
|---|---|---|
| [`../../assets/timing_explorer_demo.gif`](../../assets/timing_explorer_demo.gif) | RTL simulation animation | `98 KB` animated demo generated from `tools/case_study_spi_flash.py` (`tools/render_demo_gif.py`): SPI Mode-0 cursor + `640`-trial BER buildup + `+2`-cyc 2-FF shift |
| [`case-study-spi-flash-envelope.md`](case-study-spi-flash-envelope.md) | RTL simulation | Headline case study: sharp `23 ns` cliff (`6` UART frames) + `640`-trial noisy `37 ± 9 ns` BER scan (`8` frames = **`320×` fewer** vs `2,560` host-polled) + [`case_study_spi_flash_envelope.png`](../../assets/case_study_spi_flash_envelope.png) |
| [`code-density-benchmark.md`](code-density-benchmark.md) | Static / compiled ISA | `9/9` full standalone frames fit `64` words (`5/9` overflow unrolled base-ISA), honest RP2040 PIO inner-loop references + [`code_density_comparison.png`](../../assets/code_density_comparison.png) |
| [`rtl-v31-postfab-stretch-protocols.md`](rtl-v31-postfab-stretch-protocols.md) | RTL simulation (`-Wall`) | `7/7` post-fab stretch protocols verified via independent Verilog decoders (`USB 1.1 LS`, `CAN 2.0A`, `MDIO`, `I2S`, `WS2812B`, `Quad-SPI`, `SPI + HW CRC-16-CCITT`) |
| [`unseen-protocol-challenge.md`](unseen-protocol-challenge.md) | RTL simulation (`-Wall`) | `4/4` post-freeze porting-study protocols (`NEC IR` baseband `59w`, `Manchester 1.000 Mbps` `50w`, `Microwire 93C46` `37w`, `10BASE-T`-style diff Manchester `57w/lane` @ `3` cyc/half-bit) → **`~19` distinct / `26` configs** |

---

## 3. Core Verification Audits (`v1`–`v2` Suites Re-run in CI)

| Artifact | Scope |
|---|---|
| [`rtl-phase4-isa-diff-report.md`](rtl-phase4-isa-diff-report.md) | `150`-seed, `179,708`-cycle, **`0`-mismatch** ISA differential fuzz against Python golden model |
| [`rtl-phase4-i2c-timing-audit.md`](rtl-phase4-i2c-timing-audit.md) | `50 MHz` I²C `100 kHz` Standard / `385 kHz` Fast-mode timing audit & strict `(uio_oe & uio_out) == 0` open-drain checks |
| [`rtl-phase4-independent-target-report.md`](rtl-phase4-independent-target-report.md) | Independent behavioral target verification suite |
| [`rtl-phase4-spi-responder-limits.md`](rtl-phase4-spi-responder-limits.md) | SPI target responder maximum-frequency and edge-margin characterization |
| [`rtl-v2-sync-robustness.md`](rtl-v2-sync-robustness.md) | Exact `+2`-cycle deterministic latency shift for raw vs per-pin/global 2-FF `cfg_sync_mask` |

---

## 4. Historical Archive (`v0.1`–`v2.0`, Negative Results & Early Hardening Logs)

Preserved for full auditability and scientific transparency (including negative results that shaped the `v3.1-final` architecture).

- **Prior frozen silicon milestones (`v1.3`–`v2.0`):**
  - `v2.0-final`: [`rtl-v2-hardened-metrics.json`](rtl-v2-hardened-metrics.json), [`rtl-v2-postpnr-timing-power-signoff.md`](rtl-v2-postpnr-timing-power-signoff.md) (`94.75 MHz` slow, `25.95%` util, `9.852 mW`)
  - `v1.3` (`OP_TX` / `LD_TX_OD`): [`rtl-phase5-tx-shifter-metrics.json`](rtl-phase5-tx-shifter-metrics.json), [`rtl-phase5-tx-od-metrics.json`](rtl-phase5-tx-od-metrics.json)
- **Research studies & honest negative results (`rtl-v11-*`):**
  - Feedback-guided fuzzing vs blind random (negative result): [`rtl-v11-transfer-study.md`](rtl-v11-transfer-study.md) / [`.json`](rtl-v11-transfer-study.json) / [`.png`](rtl-v11-transfer-plot.png), [`rtl-v11-frozen-transfer-targets.json`](rtl-v11-frozen-transfer-targets.json), [`rtl-v11-feedback-fuzz-benchmark.md`](rtl-v11-feedback-fuzz-benchmark.md) / [`.json`](rtl-v11-feedback-fuzz-benchmark.json) / [`.png`](rtl-v11-feedback-fuzz-plot.png), [`rtl-v11-20seed-fuzz-benchmark.md`](rtl-v11-20seed-fuzz-benchmark.md) / [`.json`](rtl-v11-20seed-fuzz-benchmark.json) / [`.png`](rtl-v11-20seed-fuzz-plot.png)
  - Adaptive 2D cartography vs `uniform_grid` (negative result — motivated keeping `uniform_grid` on-chip): [`rtl-v11-cartographer-stage1.md`](rtl-v11-cartographer-stage1.md) / [`.json`](rtl-v11-cartographer-stage1.json) / [`.png`](rtl-v11-cartographer-stage1.png), [`rtl-v11-cartographer-stage1-b40.md`](rtl-v11-cartographer-stage1-b40.md) / [`.json`](rtl-v11-cartographer-stage1-b40.json) / [`.png`](rtl-v11-cartographer-stage1-b40.png), [`rtl-v11-hybrid-cartographer.md`](rtl-v11-hybrid-cartographer.md) / [`.json`](rtl-v11-hybrid-cartographer.json) / [`.png`](rtl-v11-hybrid-cartographer.png), [`rtl-v11-heldout-shapes-benchmark.md`](rtl-v11-heldout-shapes-benchmark.md) / [`.json`](rtl-v11-heldout-shapes-benchmark.json) / [`.png`](rtl-v11-heldout-shapes-plot.png)
  - Noisy boundary & differential discovery (motivated hardware BER bathtub scan): [`rtl-v11-noisy-boundary-report.md`](rtl-v11-noisy-boundary-report.md) / [`.json`](rtl-v11-noisy-boundary.json) / [`.png`](rtl-v11-noisy-boundary-plot.png), [`rtl-v11-diff-discovery-report.md`](rtl-v11-diff-discovery-report.md) / [`.json`](rtl-v11-diff-discovery.json), [`rtl-v11-timing-contract-report.md`](rtl-v11-timing-contract-report.md) / [`.json`](rtl-v11-timing-contract.json)
- **Early `v0.1` / `v1.0` prototypes & SPI sweep study logs:**
  - `rtl-v01-simulation-2026-11-15.md`, `rtl-v1-timing-explorer-report.md`, `rtl-v1-timing-explorer-sweep.jsonl`
  - `spi-experiment-audit-2026-11-15.md`, `spi-jitter-crosscheck-2026-11-15.md`, `spi-multiregime-analysis-2026-11-15.md`, `spi-equal-budget-audit.log`, `spi-equal-budget-validation.log`, `spi-model-regression-audit.log`, `spi-model-validation.log`, `spi-multiregime-validation.log`, `spi-paired-jitter-study.json`, `spi-paired-jitter-validation.log`, `spi-reference-study.json`, `spi-search-limit-validation.log`
  - Large raw JSON datasets (historical): [`spi-multiregime-equal-budget.json`](spi-multiregime-equal-budget.json) (`8.74 MB`), [`spi-equal-budget-study.json`](spi-equal-budget-study.json) (`2.96 MB`)
  - Early Cocotb SPI logs: `cocotb-spi-boundary.log`, `cocotb-spi-boundary-audit.log`, `cocotb-spi-jitter-audit.log`
- **Template bring-up & early LibreLane environment logs:**
  - `template-hardening-attempt-01.log` through `template-hardening-attempt-05.log` (historical setup attempts)
  - `template-hardening-baseline.log` (`345 KB`), `template-rtl-baseline.log`, `librelane-image-download.log`, `pdk-install.log`

> **Note on `docs/` PNG budget:** Total PNG size inside `docs/` is held under `1 MB` (`887,733` bytes) for Tiny Tapeout datasheet compatibility. All newer plots and the animated demo GIF live under [`../../assets/`](../../assets/).
