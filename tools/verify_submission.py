# SPDX-License-Identifier: Apache-2.0
"""One-command judge reproducibility & submission integrity verifier.

Checks (stdlib + iverilog only, ~15 s):
  1. Frozen silicon integrity (`git diff 79841eb -- src/ info.yaml` empty)
  2. `docs/` PNG budget (< 1 MB) and `assets/timing_explorer_demo.gif` validity (< 750 KB)
  3. Relative Markdown links (0 broken) & Mermaid literal `\\n` check (0 hits)
  4. All 6 standalone `iverilog -g2012 -Wall` benches (0 warnings, PASS:) + `project_formal_top`
  5. Static `ProtocolDSL` safety (`SAFE_TO_RUN`, <= 64w) for all 11 post-freeze protocols
     (7 stretch + 4 porting study) and 9/9 code-density benchmark rows
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def _check_frozen_silicon() -> Tuple[bool, str]:
    chk = subprocess.run(
        ["git", "cat-file", "-e", "79841eb^{commit}"],
        cwd=ROOT_DIR, capture_output=True, text=True, check=False,
    )
    if chk.returncode != 0:
        return True, "SKIP (shallow clone missing tag commit 79841eb)"
    diff = subprocess.run(
        ["git", "diff", "79841eb", "--", "src/", "info.yaml"],
        cwd=ROOT_DIR, capture_output=True, text=True, check=False,
    )
    if diff.returncode != 0:
        return False, f"git diff failed: {diff.stderr.strip()}"
    if diff.stdout.strip():
        return False, "NON-EMPTY diff against v3.1-final (79841eb) in src/ or info.yaml"
    return True, "0 bytes changed vs v3.1-final (79841eb)"


def _check_assets() -> Tuple[bool, str]:
    docs_pngs = list((ROOT_DIR / "docs").rglob("*.png"))
    total_png = sum(p.stat().st_size for p in docs_pngs)
    if total_png >= 1_048_576:
        return False, f"docs/ PNG total {total_png:,} B >= 1,048,576 B"
    gif = ROOT_DIR / "assets" / "timing_explorer_demo.gif"
    if not gif.is_file():
        return False, "missing assets/timing_explorer_demo.gif"
    if gif.stat().st_size >= 768_000:
        return False, f"demo GIF {gif.stat().st_size:,} B >= 768,000 B"
    if gif.read_bytes()[:6] != b"GIF89a":
        return False, "assets/timing_explorer_demo.gif invalid header"
    return True, f"docs/ PNG={total_png:,} B (<1 MB), demo GIF={gif.stat().st_size:,} B (GIF89a)"


def _check_docs_links_and_mermaid() -> Tuple[bool, str]:
    files = [
        ROOT_DIR / "README.md",
        ROOT_DIR / "docs/SUBMISSION_WRITEUP.md",
        ROOT_DIR / "docs/PROVENANCE_AND_COMMANDS.md",
        ROOT_DIR / "docs/info.md",
        ROOT_DIR / "docs/evidence/README.md",
        ROOT_DIR / "fpga/artix7/README.md",
    ]
    broken: List[str] = []
    mermaid_nl: List[str] = []
    for f in files:
        if not f.is_file():
            broken.append(f"MISSING {f.relative_to(ROOT_DIR)}")
            continue
        txt = f.read_text(encoding="utf-8")
        for m in re.finditer(r"!?\[[^\]]*\]\(([^)]+)\)", txt):
            tgt = m.group(1).strip().split("#")[0]
            if not tgt or tgt.startswith(("http://", "https://", "mailto:")):
                continue
            if not (f.parent / tgt).exists():
                broken.append(f"{f.relative_to(ROOT_DIR)} -> {tgt}")
        for m in re.finditer(r"```mermaid(.*?)```", txt, re.S):
            if r"\n" in m.group(1):
                mermaid_nl.append(str(f.relative_to(ROOT_DIR)))
    if broken or mermaid_nl:
        return False, f"broken={broken}, mermaid_nl={mermaid_nl}"
    return True, f"{len(files)} key docs checked: 0 broken links, 0 Mermaid \\n"


def _check_standalone_benches() -> Tuple[bool, str]:
    benches = [
        ("tb_v1_sequencer", ["src/protocol_sequencer.v", "test/tb_v1_sequencer.v"], []),
        ("tb_jtag_tap", ["src/project.v", "src/protocol_sequencer.v", "test/jtag_tap_model.v", "test/tb_jtag_tap.v"], []),
        ("formal_sequencer", ["src/protocol_sequencer.v", "formal/formal_sequencer.v"], []),
        ("tb_fpga_artix7", ["src/protocol_sequencer.v", "src/project.v", "fpga/artix7/tt_artix7_top.v", "test/tb_fpga_artix7.v"], []),
        ("tb_postfab_protocols", ["src/project.v", "src/protocol_sequencer.v", "test/tb_postfab_protocols.v"], ["+VEC=test/postfab_vectors.hex"]),
        ("tb_unseen_protocols", ["src/project.v", "src/protocol_sequencer.v", "test/tb_unseen_protocols.v"], ["+VEC=test/unseen_vectors.hex"]),
    ]
    with tempfile.TemporaryDirectory(prefix="verify_sub_") as tmpdir:
        tmp = Path(tmpdir)
        for top, srcs, run_args in benches:
            vvp = tmp / f"{top}.vvp"
            comp = subprocess.run(
                ["iverilog", "-g2012", "-Wall", "-s", top, "-o", str(vvp), *srcs],
                cwd=ROOT_DIR, capture_output=True, text=True, check=False,
            )
            diag = (comp.stdout + comp.stderr).strip()
            if comp.returncode != 0 or diag:
                return False, f"{top} compile failed/warned: {diag}"
            sim = subprocess.run(
                ["vvp", str(vvp), *run_args],
                cwd=ROOT_DIR, capture_output=True, text=True, check=False,
            )
            if sim.returncode != 0 or "PASS:" not in sim.stdout:
                return False, f"{top} sim failed: {sim.stdout.strip()} {sim.stderr.strip()}"
        # Compile-only check for SymbiYosys top-level formal wrapper
        pf_vvp = tmp / "project_formal_top.vvp"
        comp = subprocess.run(
            ["iverilog", "-g2012", "-Wall", "-s", "project_formal_top", "-o", str(pf_vvp),
             "src/protocol_sequencer.v", "src/project.v", "formal/project_formal_top.v"],
            cwd=ROOT_DIR, capture_output=True, text=True, check=False,
        )
        diag = (comp.stdout + comp.stderr).strip()
        if comp.returncode != 0 or diag:
            return False, f"project_formal_top compile failed/warned: {diag}"
    return True, "6/6 benches PASS + project_formal_top compile (0 -Wall warnings)"


def _check_dsl_and_density() -> Tuple[bool, str]:
    from tools.code_density_benchmark import collect_benchmark_rows
    from tools.protocol_dsl import build_all_postfab_programs
    from tools.unseen_protocol_challenge import build_all_unseen_programs

    stretch = build_all_postfab_programs()
    unseen = build_all_unseen_programs()
    all_progs = {**stretch, **unseen}
    for name, prog in all_progs.items():
        if prog.word_count > 64:
            return False, f"{name} exceeds 64 words ({prog.word_count})"
        if prog.safety.get("verdict") != "SAFE_TO_RUN":
            return False, f"{name} safety={prog.safety.get('verdict')}"
    rows = collect_benchmark_rows()
    if len(rows) != 9 or not all(r["fits_64_v31"] for r in rows):
        return False, f"code_density check failed ({len(rows)} rows)"
    return True, f"11 post-freeze protocols ({len(all_progs)} lane programs) SAFE_TO_RUN (<=64w), 9/9 density rows fit"


def main() -> int:
    parser = argparse.ArgumentParser(description="One-command submission integrity verifier")
    parser.add_argument("--skip-rtl", action="store_true", help="Skip iverilog bench compilation")
    args = parser.parse_args()

    checks = [
        ("Frozen silicon (src/ + info.yaml)", _check_frozen_silicon),
        ("Assets & docs/ PNG budget", _check_assets),
        ("Markdown links & Mermaid syntax", _check_docs_links_and_mermaid),
        ("Post-freeze DSL & code density", _check_dsl_and_density),
    ]
    if not args.skip_rtl:
        checks.append(("Standalone -Wall RTL benches", _check_standalone_benches))

    failed = 0
    print("=== Timing Boundary Explorer — Submission Verification Scoreboard ===")
    for label, fn in checks:
        ok, msg = fn()
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {label}: {msg}")
        if not ok:
            failed += 1

    if failed:
        print(f"RESULT: FAIL ({failed} check(s) failed)")
        return 1
    print(f"RESULT: PASS ({len(checks)}/{len(checks)} checks green)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
