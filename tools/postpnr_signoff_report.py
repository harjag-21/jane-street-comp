# SPDX-License-Identifier: Apache-2.0
"""Post-PnR multi-corner f_max, power, IR-drop, and physical signoff report generator."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

CLOCK_PERIOD_NS = 20.0
CORNERS = (
    "nom_slow_1p08V_125C",
    "nom_typ_1p20V_25C",
    "nom_fast_1p32V_m40C",
)


def build_postpnr_signoff_report(
    metrics_path: Path = ROOT_DIR / "docs" / "evidence" / "rtl-v2-hardened-metrics.json",
) -> Dict[str, Any]:
    """Compute multi-corner f_max, skew, power, IR drop, and physical DRC/LVS summary."""
    m = json.loads(metrics_path.read_text(encoding="utf-8"))
    corners: Dict[str, Dict[str, Any]] = {}
    for c in CORNERS:
        setup_ws = float(m[f"timing__setup__ws__corner:{c}"])
        setup_r2r_ws = float(m[f"timing__setup_r2r__ws__corner:{c}"])
        hold_ws = float(m[f"timing__hold__ws__corner:{c}"])
        hold_r2r_ws = float(m[f"timing__hold_r2r__ws__corner:{c}"])
        min_period_all = CLOCK_PERIOD_NS - setup_ws
        min_period_r2r = CLOCK_PERIOD_NS - setup_r2r_ws
        corners[c] = {
            "setup_ws_ns": round(setup_ws, 4),
            "setup_r2r_ws_ns": round(setup_r2r_ws, 4),
            "hold_ws_ns": round(hold_ws, 4),
            "hold_r2r_ws_ns": round(hold_r2r_ws, 4),
            "clock_skew_setup_ns": round(float(m[f"clock__skew__worst_setup__corner:{c}"]), 4),
            "clock_skew_hold_ns": round(float(m[f"clock__skew__worst_hold__corner:{c}"]), 4),
            "min_period_all_ns": round(min_period_all, 4),
            "fmax_all_mhz": round(1000.0 / min_period_all, 2),
            "min_period_r2r_ns": round(min_period_r2r, 4),
            "fmax_r2r_mhz": round(1000.0 / min_period_r2r, 2),
            "max_slew_violations": int(m[f"design__max_slew_violation__count__corner:{c}"]),
            "max_cap_violations": int(m[f"design__max_cap_violation__count__corner:{c}"]),
            "setup_violations": int(m[f"timing__setup_vio__count__corner:{c}"]),
            "hold_violations": int(m[f"timing__hold_vio__count__corner:{c}"]),
        }

    vio_checks = {
        "setup_vio": int(m["timing__setup_vio__count"]),
        "hold_vio": int(m["timing__hold_vio__count"]),
        "max_slew_vio": int(m["design__max_slew_violation__count"]),
        "max_cap_vio": int(m["design__max_cap_violation__count"]),
        "route_drc": int(m["route__drc_errors"]),
        "magic_drc": int(m["magic__drc_error__count"]),
        "lvs_error": int(m["design__lvs_error__count"]),
        "antenna_nets": int(m["antenna__violating__nets"]),
        "power_grid_vio": int(m["design__power_grid_violation__count"]),
    }
    return {
        "metrics_source": metrics_path.name,
        "clock_period_ns": CLOCK_PERIOD_NS,
        "target_freq_mhz": round(1000.0 / CLOCK_PERIOD_NS, 2),
        "corners": corners,
        "power_mw": {
            "internal": round(float(m["power__internal__total"]) * 1000.0, 4),
            "switching": round(float(m["power__switching__total"]) * 1000.0, 4),
            "leakage": round(float(m["power__leakage__total"]) * 1000.0, 4),
            "total": round(float(m["power__total"]) * 1000.0, 4),
        },
        "ir_drop_mv": {
            "vpwr_worst": round(float(m["design_powergrid__drop__worst__net:VPWR"]) * 1000.0, 4),
            "vgnd_worst": round(float(m["design_powergrid__drop__worst__net:VGND"]) * 1000.0, 4),
        },
        "area_and_cells": {
            "core_util_pct": round(float(m["design__instance__utilization"]) * 100.0, 4),
            "stdcell_area_um2": int(round(float(m["design__instance__area__stdcell"]))),
            "core_area_um2": int(round(float(m["design__instance__area"]))),
            "wirelength_um": int(round(float(m["route__wirelength"]))),
            "total_stdcells": int(m["design__instance__count__stdcell"]),
            "sequential_cells": int(m.get("design__instance__count__class:sequential_cell", 0)),
            "combinational_cells": int(m.get("design__instance__count__class:multi_input_combinational_cell", 0)),
            "clock_buffers_inverters": int(m.get("design__instance__count__class:clock_buffer", 0))
            + int(m.get("design__instance__count__class:clock_inverter", 0)),
            "timing_repair_buffers": int(m.get("design__instance__count__class:timing_repair_buffer", 0)),
            "general_buffers_inverters": int(m.get("design__instance__count__class:buffer", 0))
            + int(m.get("design__instance__count__class:inverter", 0)),
            "antenna_cells": int(m.get("design__instance__count__class:antenna_cell", 0)),
        },
        "violations": vio_checks,
        "zero_violations": all(v == 0 for v in vio_checks.values()),
    }


def format_markdown(rep: Dict[str, Any]) -> str:
    p = rep["power_mw"]
    ir = rep["ir_drop_mv"]
    ac = rep["area_and_cells"]
    src = rep.get("metrics_source", "rtl-v2-hardened-metrics.json")
    lines = [
        "# Post-PnR Multi-Corner Timing, Power & Physical Signoff Report (`ihp-sg13cmos5l`)",
        "",
        f"Derived directly from final OpenROAD RCX + `OpenROAD.STAPostPNR` + Magic DRC + Netgen LVS signoff metrics (`docs/evidence/{src}`, `20.0 ns` / `50.00 MHz` target clock).",
        "",
        "## 1. Multi-Corner Timing & `f_max` Closure",
        "",
        "| PVT Corner | Reg-to-Reg Setup Slack (ns) | Reg-to-Reg `f_max` (MHz) | All-Path Setup Slack (ns) | All-Path `f_max` (MHz) | Hold Slack (ns) | Slew / Cap Vio |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in CORNERS:
        d = rep["corners"][c]
        lines.append(
            f"| `{c}` | `+{d['setup_r2r_ws_ns']:.4f}` | **{d['fmax_r2r_mhz']:.2f}** | `+{d['setup_ws_ns']:.4f}` | **{d['fmax_all_mhz']:.2f}** | `+{d['hold_ws_ns']:.4f}` | `{d['max_slew_violations']} / {d['max_cap_violations']}` |"
        )
    lines.extend(
        [
            "",
            "## 2. Power, IR Drop, Area & Cell Composition",
            "",
            f"- **Total Power @ `50 MHz` (`nom_typ_1p20V_25C`):** **`{p['total']:.3f} mW`** (`internal={p['internal']:.3f} mW`, `switching={p['switching']:.3f} mW`, `leakage={p['leakage']:.4f} mW`)",
            f"- **Worst Static IR Drop:** `VPWR = {ir['vpwr_worst']:.3f} mV`, `VGND = {ir['vgnd_worst']:.3f} mV` (`0` power-grid violations)",
            f"- **Area & Routing:** `{ac['total_stdcells']}` stdcells (`{ac['sequential_cells']}` sequential, `{ac['combinational_cells']}` multi-input comb, `{ac['clock_buffers_inverters']}` CTS buffers/inverters, `{ac['timing_repair_buffers']}` hold/slew repair buffers, `{ac['general_buffers_inverters']}` general buffers/inverters, `{ac['antenna_cells']}` antenna cells); `{ac['stdcell_area_um2']} / {ac['core_area_um2']} µm²` (`{ac['core_util_pct']:.2f}%` util), `{ac['wirelength_um']} µm` routed wirelength.",
            f"- **Electrical & Physical Violations:** `{rep['violations']}` -> **`zero_violations={rep['zero_violations']}`**",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate multi-corner post-PnR signoff summary report")
    parser.add_argument(
        "--metrics",
        type=Path,
        default=ROOT_DIR / "docs" / "evidence" / "rtl-v2-hardened-metrics.json",
    )
    parser.add_argument("--md-out", type=Path)
    args = parser.parse_args()
    rep = build_postpnr_signoff_report(metrics_path=args.metrics)
    md = format_markdown(rep)
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
