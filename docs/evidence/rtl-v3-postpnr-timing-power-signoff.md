# Post-PnR Multi-Corner Timing, Power & Physical Signoff Report (`ihp-sg13cmos5l`)

Derived directly from final OpenROAD RCX + `OpenROAD.STAPostPNR` + Magic DRC + Netgen LVS signoff metrics (`docs/evidence/rtl-v3-hardened-metrics.json`, `20.0 ns` / `50.00 MHz` target clock).

## 1. Multi-Corner Timing & `f_max` Closure

| PVT Corner | Reg-to-Reg Setup Slack (ns) | Reg-to-Reg `f_max` (MHz) | All-Path Setup Slack (ns) | All-Path `f_max` (MHz) | Hold Slack (ns) | Slew / Cap Vio |
|---|---|---|---|---|---|---|
| `nom_slow_1p08V_125C` | `+5.1182` | **67.20** | `+5.1182` | **67.20** | `+0.6042` | `30 / 1` |
| `nom_typ_1p20V_25C` | `+10.6500` | **106.95** | `+10.6500` | **106.95** | `+0.2298` | `4 / 1` |
| `nom_fast_1p32V_m40C` | `+13.5755` | **155.65** | `+12.6626` | **136.29** | `+0.0179` | `0 / 1` |

## 2. Power, IR Drop, Area & Cell Composition

- **Total Power @ `50 MHz` (`nom_typ_1p20V_25C`):** **`19.282 mW`** (`internal=15.659 mW`, `switching=3.583 mW`, `leakage=0.0396 mW`)
- **Worst Static IR Drop:** `VPWR = 0.328 mV`, `VGND = 0.252 mV` (`0` power-grid violations)
- **Area & Routing:** `45081` stdcells (`4401` sequential, `19209` multi-input comb, `1046` CTS buffers/inverters, `8440` hold/slew repair buffers, `11946` general buffers/inverters, `39` antenna cells); `654449 / 1208170 µm²` (`54.17%` util), `3411714 µm` routed wirelength.
- **Electrical & Physical Violations:** `{'setup_vio': 0, 'hold_vio': 0, 'max_slew_vio': 30, 'max_cap_vio': 1, 'route_drc': 0, 'magic_drc': 0, 'lvs_error': 0, 'antenna_nets': 0, 'power_grid_vio': 0}` -> **`zero_violations=False`**
