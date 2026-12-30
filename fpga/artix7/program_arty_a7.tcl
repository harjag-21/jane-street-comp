# SPDX-License-Identifier: Apache-2.0
# Non-interactive Vivado Hardware Manager JTAG programmer for Arty A7-35T.
# Run from the repository root:
#   vivado -mode batch -source fpga/artix7/program_arty_a7.tcl

set script_dir [file dirname [file normalize [info script]]]
set bit_file   [file join $script_dir "build" "tt_artix7_top.bit"]

if {![file exists $bit_file]} {
    puts "ERROR: Bitstream not found: $bit_file"
    puts "Run: vivado -mode batch -source fpga/artix7/build_arty_a7.tcl"
    exit 1
}

open_hw_manager
connect_hw_server -allow_non_jtag
open_hw_target

set devs [get_hw_devices xc7a35t*]
if {[llength $devs] == 0} {
    puts "ERROR: No xc7a35t device found on JTAG chain."
    close_hw_manager
    exit 1
}

set dev [lindex $devs 0]
current_hw_device $dev
refresh_hw_device -update_hw_probes false $dev
set_property PROGRAM.FILE $bit_file $dev
program_hw_devices $dev
refresh_hw_device $dev
puts "=== Programmed $dev with $bit_file ==="

close_hw_target
close_hw_manager
exit 0
