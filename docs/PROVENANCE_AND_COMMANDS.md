# Provenance, Reproduction Commands & Hardening Archive

Appendix backing the lean story-first [README.md](../README.md) with full commit/CI provenance and reproducible commands for `tt_um_harjag_21_timing_explorer`. For a structured guide to all logs and reports under `docs/evidence/`, see the [Evidence Index](evidence/README.md).

---

## 1. Hardening & Release Provenance (`v0.1` – `v3.1`)

| Milestone / Tag | Commit(s) | Key Result | GitHub Actions / Artifacts |
|---|---|---|---|
| **Tier 1 + Tier 3 Polish (`exp/tier1-tier3-topclass-polish`)** | *(current branch -> `master`)* | Zero RTL changes (`git diff 79841eb -- src/ info.yaml` empty). Fixes 3 Arty A7 kit bugs (`spi-flash`, `spi-scan`, UG903 XDC clock) + adds `spi-ber`/`i2c-sweep` tested in `--sim`; adds `10BASE-T`-style diff Manchester (`57w/lane`, `3` cyc/half-bit, `0` skew); adds `tools/verify_submission.py` & `requirements.txt`; syncs stale docs & repo metadata. | `docs` + `test` (`4/4`, incl. `verify_submission`) |
| **Phase 1b Polish (`exp/phase1b-top-formal-and-gif`)** | `43c4cd6` -> `7fbcaf3` | Zero RTL changes (`git diff 79841eb -- src/ info.yaml` empty). Adds top-level SymbiYosys proof (`formal/project_top.sby` + `formal/project_formal_top.v`), animated RTL demo GIF (`assets/timing_explorer_demo.gif`, `98 KB`), and organized [`docs/evidence/README.md`](evidence/README.md). | `docs` `52732526376`, `test` `52732526320` (`4/4`, all 4 SBY tasks `DONE (PASS, rc=0)`) |
| **Phase 1 Polish (`exp/phase1-story-and-experiments`)** | `f7587ff` -> `b220d51` | Zero RTL changes (`git diff 79841eb -- src/ info.yaml` empty). Adds headline SPI-flash case study, RP2040 PIO code-density benchmark, 3-protocol post-freeze porting study (`~18` distinct / `25` configs), turnkey Arty A7-35T FPGA kit, lean `README.md`. | `docs` `52727279745`, `test` `52727279730` (`4/4`, `6/6` standalone benches) |
| **Post-Fab Audit Polish (`master`)** | `5730095` | Repo-hosted `assets/gds_render_preview.jpg` (`302 KB`, fixes Camo 25 MB limit), Mermaid `<br/>`, honest host-vs-on-chip encoding notes, stale doc sync. | `docs` `52533887183`, `test` `52533887180` (`4/4`), `gds` `52533887173` (`4/4`: `gds`, `precheck`, `gl_test`, `viewer`) — ALL `success` |
| **`v3.1-submission` (tag)** | `77d31dc` (`978cbe9`) | Zero RTL changes. Adds `tools/protocol_dsl.py`, 7 post-fab stretch protocols (`tb_postfab_protocols.v`), `docs/SUBMISSION_WRITEUP.md`. | `docs` `52528639433`/`52528639925`, `test` `52528639440`/`52528639938` (`4/4`) `success` |
| **`v3.1-final` (frozen silicon tag)** | `79841eb` (RTL `97f09bf`) | Audit fixes (`7b scan_idx` for `ber_steps=64`, `load_active` guard, `virt_bus` mask, async LA, FPGA `C10`/`BUFG`, CLI verifier/deadlines). **`70.89 MHz` slow**, **`112.22 MHz` typ**, **`163.11 MHz` fast r2r**, **`+157.6 ps` hold**, `56.76%` util, `47,233` stdcells, `19.286 mW` @ `50 MHz`, `0` lint/hard errors (`24` slow/`0` typ/`0` fast slew, `2` cap, `19` fanout). | Branch `52257814672`/`52257814669`/`52257814780`, `master` `52322561324`/`52322561348`/`52322561309`, tag `52322562920`/`52322562954`/`52322562961` — ALL `success` |
| **`v3.0-final` (preserved fallback)** | `1a5a5fa` (RTL `404f3d8`) | `0`-lint `WIDTHEXPAND` fix + `PL_RESIZER_HOLD_SLACK_MARGIN=0.2` (`63.18 MHz` slow, `+152.9 ps` hold, `57.00%` util, `15/15` RTL/GL). | `docs` `51289295866`, `test` `51289295888`, `gds` `51289295816` — ALL `success` |
| **`exp/v3-flagship` (preserved)** | `6b78801` (`3025d9e`) | Initial v3.0 dual-lane crossbar/BER/LA build (`67.20 MHz` slow, `+17.9 ps` hold, `54.17%` util). | `48585917735` / `48585917998` / `48585917916` — ALL `success` |
| **`v2.0-final` (preserved fallback)** | `412e6d0` (RTL `46d86cf`) | Single-lane baseline (`94.75 MHz` slow, `25.95%` util, `9.852 mW`, `11/11` RTL/GL, `0` slew/cap/DRC/LVS). | `46290986076` / `46290986110` / `46290986078` — ALL `success` |

*Exact metrics JSON:* [`docs/evidence/rtl-v3-hardened-metrics.json`](evidence/rtl-v3-hardened-metrics.json) · [`docs/evidence/rtl-v3-postpnr-timing-power-signoff.md`](evidence/rtl-v3-postpnr-timing-power-signoff.md).

---

## 2. Full Reproduction Commands

**Prerequisites:** Icarus Verilog (`iverilog >= 12`), GNU `make`, Python `3.11+` (`pip install -r test/requirements.txt`; `tools/` and `experiments/` use stdlib + `matplotlib`/`numpy` for plots; `pyserial` only for `--port` hardware UART).

### Phase 1 Experiments & Evidence Generators

```bash
# One-command judge scoreboard (silicon diff, assets, links, 6/6 -Wall benches, 11 post-freeze DSL units)
python -m tools.verify_submission

# Headline SPI-flash timing-envelope case study (sharp cliff + 640-trial noisy BER + 2-FF sync shift)
python -m tools.case_study_spi_flash --plot-out assets/case_study_spi_flash_envelope.png --md-out docs/evidence/case-study-spi-flash-envelope.md

# Animated demo GIF rendered from real RTL simulation data (requires matplotlib + Pillow)
python -m tools.render_demo_gif --out assets/timing_explorer_demo.gif

# Code-density benchmark (64-word microsequencer vs unrolled base-ISA vs RP2040 PIO refs)
python -m tools.code_density_benchmark --plot-out assets/code_density_comparison.png --md-out docs/evidence/code-density-benchmark.md

# Post-freeze 7 stretch protocols + 3 unplanned porting-study protocols
python -m tools.postfab_stretch_eval --md-out docs/evidence/rtl-v31-postfab-stretch-protocols.md
python -m tools.unseen_protocol_challenge --md-out docs/evidence/unseen-protocol-challenge.md

# Turnkey Arty A7-35T FPGA kit simulation dry-run
python fpga/artix7/hw_bringup_demo.py --sim --out fpga/artix7/out_sim
```

### All 6 Standalone `iverilog -g2012 -Wall` Benches (Expect `0` Warnings + `^PASS:`)

```bash
iverilog -g2012 -Wall -s tb_v1_sequencer -o sim_seq.vvp src/protocol_sequencer.v test/tb_v1_sequencer.v && vvp sim_seq.vvp
iverilog -g2012 -Wall -s tb_jtag_tap -o sim_jtag.vvp src/project.v src/protocol_sequencer.v test/jtag_tap_model.v test/tb_jtag_tap.v && vvp sim_jtag.vvp
iverilog -g2012 -Wall -s formal_sequencer -o sim_formal.vvp src/protocol_sequencer.v formal/formal_sequencer.v && vvp sim_formal.vvp
iverilog -g2012 -Wall -s tb_fpga_artix7 -o sim_fpga.vvp src/protocol_sequencer.v src/project.v fpga/artix7/tt_artix7_top.v test/tb_fpga_artix7.v && vvp sim_fpga.vvp
iverilog -g2012 -Wall -s tb_postfab_protocols -o sim_pf.vvp src/project.v src/protocol_sequencer.v test/tb_postfab_protocols.v && vvp sim_pf.vvp +VEC=test/postfab_vectors.hex
iverilog -g2012 -Wall -s tb_unseen_protocols -o sim_un.vvp src/project.v src/protocol_sequencer.v test/tb_unseen_protocols.v && vvp sim_un.vvp +VEC=test/unseen_vectors.hex
```

### Host Suites, Formal Invariants, Fuzzing, & Cocotb

```bash
python -m unittest discover -s tools -v
python -m unittest discover -s experiments -v
python tools/formal_invariants.py --md-out docs/evidence/formal-verification-report.md
python tools/contract_audit.py
python tools/isa_diff_fuzz.py --seeds 150 --md-out docs/evidence/rtl-phase4-isa-diff-report.md
python tools/i2c_timing_audit.py --md-out docs/evidence/rtl-phase4-i2c-timing-audit.md
python tools/independent_target_eval.py --md-out docs/evidence/rtl-phase4-independent-target-report.md
python tools/spi_responder_char.py --md-out docs/evidence/rtl-phase4-spi-responder-limits.md
python tools/postpnr_signoff_report.py --metrics docs/evidence/rtl-v3-hardened-metrics.json --md-out docs/evidence/rtl-v3-postpnr-timing-power-signoff.md
python experiments/autonomous_scan_eval.py
python experiments/v3_flagship_eval.py
python tools/run_showcase.py --md-out docs/evidence/SHOWCASE_WALKTHROUGH.md
cd test && make -B
```

### SymbiYosys Formal Proofs (`formal/protocol_sequencer.sby` & `formal/project_top.sby`)

```bash
sby -f formal/protocol_sequencer.sby   # sequencer BMC (depth 15) + unbounded k-induction (depth 5) via smtbmc z3
sby -f formal/project_top.sby          # top-level chip BMC (depth 10) + k-induction (depth 3) + dual-lane whitebox SVA
```
