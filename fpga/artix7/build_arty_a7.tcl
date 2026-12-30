# SPDX-License-Identifier: Apache-2.0
# Non-project Vivado batch build script for Digilent Arty A7-35T (xc7a35ticsg324-1L).
# Run from the repository root:
#   vivado -mode batch -source fpga/artix7/build_arty_a7.tcl

set script_dir [file dirname [file normalize [info script]]]
set repo_root  [file normalize [file join $script_dir ".." ".."]]
set out_dir    [file join $script_dir "build"]
file mkdir $out_dir

set part_name  "xc7a35ticsg324-1L"
set top_module "tt_artix7_top"

puts "=== Timing Boundary Explorer Arty A7-35T Build ==="
puts "Repo root : $repo_root"
puts "Out dir   : $out_dir"
puts "Part      : $part_name"

# Read frozen v3.1-final RTL + Arty A7 wrapper + XDC constraints
read_verilog [list \
    [file join $repo_root "src" "protocol_sequencer.v"] \
    [file join $repo_root "src" "project.v"] \
    [file join $script_dir "tt_artix7_top.v"] \
]
read_xdc [file join $script_dir "arty_a7_35t.xdc"]

# Synthesize, optimize, place, route, and generate bitstream
synth_design -top $top_module -part $part_name
write_checkpoint -force [file join $out_dir "post_synth.dcp"]
report_utilization -file [file join $out_dir "utilization_synth.rpt"]

opt_design
place_design
phys_opt_design
route_design
write_checkpoint -force [file join $out_dir "post_route.dcp"]

report_timing_summary -delay_type min_max -max_paths 10 -file [file join $out_dir "timing_summary.rpt"]
report_utilization -file [file join $out_dir "utilization_route.rpt"]
report_drc -file [file join $out_dir "drc.rpt"]

set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
puts "=== Timing Slack Summary: WNS=${wns} ns, WHS=${whs} ns ==="

write_bitstream -force [file join $out_dir "${top_module}.bit"]
puts "=== Bitstream written: [file join $out_dir ${top_module}.bit] ==="
exit 0
