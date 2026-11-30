# Post-PnR Multi-Corner Timing, Power & Physical Signoff Report (`ihp-sg13cmos5l`)

Derived directly from final OpenROAD RCX + `OpenROAD.STAPostPNR` + Magic DRC + Netgen LVS signoff metrics (`docs/evidence/rtl-v2-hardened-metrics.json`, `20.0 ns` / `50.00 MHz` target clock).

## 1. Multi-Corner Timing & `f_max` Closure

| PVT Corner | Reg-to-Reg Setup Slack (ns) | Reg-to-Reg `f_max` (MHz) | All-Path Setup Slack (ns) | All-Path `f_max` (MHz) | Hold Slack (ns) | Slew / Cap Vio |
|---|---|---|---|---|---|---|
| `nom_slow_1p08V_125C` | `+9.4465` | **94.75** | `+9.4465` | **94.75** | `+0.6249` | `0 / 0` |
| `nom_typ_1p20V_25C` | `+13.3242` | **149.80** | `+11.9048` | **123.53** | `+0.2979` | `0 / 0` |
| `nom_fast_1p32V_m40C` | `+15.9631` | **247.71** | `+13.1977` | **147.01** | `+0.1118` | `0 / 0` |

## 2. Power, IR Drop, Area & Cell Composition

- **Total Power @ `50 MHz` (`nom_typ_1p20V_25C`):** **`9.852 mW`** (`internal=8.204 mW`, `switching=1.591 mW`, `leakage=0.0580 mW`)
- **Worst Static IR Drop:** `VPWR = 0.299 mV`, `VGND = 0.235 mV` (`0` power-grid violations)
- **Area & Routing:** `20446` stdcells (`2528` sequential, `10089` multi-input comb, `358` CTS buffers/inverters, `4201` hold/slew repair buffers, `3228` general buffers/inverters, `42` antenna cells); `313539 / 1208170 µm²` (`25.95%` util), `1173918 µm` routed wirelength.
- **Electrical & Physical Violations:** `{'setup_vio': 0, 'hold_vio': 0, 'max_slew_vio': 0, 'max_cap_vio': 0, 'route_drc': 0, 'magic_drc': 0, 'lvs_error': 0, 'antenna_nets': 0, 'power_grid_vio': 0}` -> **`zero_violations=True`**
