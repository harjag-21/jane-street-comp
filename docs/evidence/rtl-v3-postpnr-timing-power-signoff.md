# Post-PnR Multi-Corner Timing, Power & Physical Signoff Report (`ihp-sg13cmos5l`)

Derived directly from final OpenROAD RCX + `OpenROAD.STAPostPNR` + Magic DRC + Netgen LVS signoff metrics (`docs/evidence/rtl-v3-hardened-metrics.json`, `20.0 ns` / `50.00 MHz` target clock).

## 1. Multi-Corner Timing & `f_max` Closure

| PVT Corner | Reg-to-Reg Setup Slack (ns) | Reg-to-Reg `f_max` (MHz) | All-Path Setup Slack (ns) | All-Path `f_max` (MHz) | Hold Slack (ns) | Slew / Cap Vio |
|---|---|---|---|---|---|---|
| `nom_slow_1p08V_125C` | `+5.8941` | **70.89** | `+5.8941` | **70.89** | `+0.8291` | `24 / 2` |
| `nom_typ_1p20V_25C` | `+11.0890` | **112.22** | `+11.0890` | **112.22** | `+0.4253` | `0 / 2` |
| `nom_fast_1p32V_m40C` | `+13.8691` | **163.11** | `+12.4542` | **132.52** | `+0.1576` | `0 / 2` |

## 2. Power, IR Drop, Area & Cell Composition

- **Total Power @ `50 MHz` (`nom_typ_1p20V_25C`):** **`19.286 mW`** (`internal=15.653 mW`, `switching=3.595 mW`, `leakage=0.0384 mW`)
- **Worst Static IR Drop:** `VPWR = 0.338 mV`, `VGND = 0.244 mV` (`0` power-grid violations)
- **Area & Routing:** `47233` stdcells (`4402` sequential, `19162` multi-input comb, `1046` CTS buffers/inverters, `10718` hold/slew repair buffers, `11870` general buffers/inverters, `35` antenna cells); `685780 / 1208170 µm²` (`56.76%` util), `3393881 µm` routed wirelength.
- **Electrical & Physical Violations:** `{'setup_vio': 0, 'hold_vio': 0, 'max_slew_vio': 24, 'max_cap_vio': 2, 'route_drc': 0, 'magic_drc': 0, 'lvs_error': 0, 'antenna_nets': 0, 'power_grid_vio': 0}` -> **`zero_violations=False`**
