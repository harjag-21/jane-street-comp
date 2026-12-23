# Post-PnR Multi-Corner Timing, Power & Physical Signoff Report (`ihp-sg13cmos5l`)

Derived directly from final OpenROAD RCX + `OpenROAD.STAPostPNR` + Magic DRC + Netgen LVS signoff metrics (`docs/evidence/rtl-v3-hardened-metrics.json`, `20.0 ns` / `50.00 MHz` target clock).

## 1. Multi-Corner Timing & `f_max` Closure

| PVT Corner | Reg-to-Reg Setup Slack (ns) | Reg-to-Reg `f_max` (MHz) | All-Path Setup Slack (ns) | All-Path `f_max` (MHz) | Hold Slack (ns) | Slew / Cap Vio |
|---|---|---|---|---|---|---|
| `nom_slow_1p08V_125C` | `+4.1733` | **63.18** | `+4.1733` | **63.18** | `+0.8292` | `34 / 2` |
| `nom_typ_1p20V_25C` | `+10.0570` | **100.57** | `+10.0570` | **100.57** | `+0.3997` | `2 / 2` |
| `nom_fast_1p32V_m40C` | `+13.1460` | **145.90** | `+12.8815` | **140.48** | `+0.1529` | `0 / 2` |

## 2. Power, IR Drop, Area & Cell Composition

- **Total Power @ `50 MHz` (`nom_typ_1p20V_25C`):** **`19.326 mW`** (`internal=15.682 mW`, `switching=3.606 mW`, `leakage=0.0383 mW`)
- **Worst Static IR Drop:** `VPWR = 0.322 mV`, `VGND = 0.253 mV` (`0` power-grid violations)
- **Area & Routing:** `47173` stdcells (`4401` sequential, `19209` multi-input comb, `1046` CTS buffers/inverters, `10531` hold/slew repair buffers, `11946` general buffers/inverters, `40` antenna cells); `688599 / 1208170 µm²` (`57.00%` util), `3443617 µm` routed wirelength.
- **Electrical & Physical Violations:** `{'setup_vio': 0, 'hold_vio': 0, 'max_slew_vio': 34, 'max_cap_vio': 2, 'route_drc': 0, 'magic_drc': 0, 'lvs_error': 0, 'antenna_nets': 0, 'power_grid_vio': 0}` -> **`zero_violations=False`**
