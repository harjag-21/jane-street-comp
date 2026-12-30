## Digilent Arty A7-35T / A7-100T Pin Constraints for Timing Boundary Explorer
## Switch `sw_baud_sel[1:0] = 2'b11` selects 115200 baud @ 50 MHz (`div=434`).

## 100 MHz System Clock -> internal /2 divider creates 50 MHz core clock (BUFG under SYNTHESIS/XILINX_SYNTH)
set_property -dict { PACKAGE_PIN E3    IOSTANDARD LVCMOS33 } [get_ports { clk_100mhz }];
create_clock -add -name sys_clk_pin -period 10.00 -waveform {0 5} [get_ports { clk_100mhz }];
create_generated_clock -name core_clk_50m -source [get_pins clk_50mhz_reg/C] -divide_by 2 [get_pins clk_50mhz_reg/Q];

## Reset (CPU_RESET button is active-low)
set_property -dict { PACKAGE_PIN C2    IOSTANDARD LVCMOS33 } [get_ports { rst_btn_n }];
set_false_path -from [get_ports { rst_btn_n }];

## USB-UART Bridge (FTDI UART TXD/RXD from Arty A7 perspective)
set_property -dict { PACKAGE_PIN A9    IOSTANDARD LVCMOS33 } [get_ports { uart_rx }];
set_property -dict { PACKAGE_PIN D10   IOSTANDARD LVCMOS33 } [get_ports { uart_tx }];

## Slide Switches SW[1:0] -> baud rate selector (set 2'b11 for 115200 @ 50 MHz)
## Slide Switch SW[2] -> sw_fast_baud (high baud rates: 921600 / 1.85M / 3.85M @ 50 MHz)
## Push Button BTN[0] -> ext_trig (hardware external trigger input on ui_in[3])
set_property -dict { PACKAGE_PIN A8    IOSTANDARD LVCMOS33 } [get_ports { sw_baud_sel[0] }];
set_property -dict { PACKAGE_PIN C11   IOSTANDARD LVCMOS33 } [get_ports { sw_baud_sel[1] }];
set_property -dict { PACKAGE_PIN C10   IOSTANDARD LVCMOS33 } [get_ports { sw_fast_baud }];
set_property -dict { PACKAGE_PIN D9    IOSTANDARD LVCMOS33 } [get_ports { ext_trig }];
set_false_path -from [get_ports { sw_baud_sel[*] sw_fast_baud ext_trig }];

## Status LEDs (`uo_out[7:1]`): LD0=trial_active, LD1=prog_valid, LD2..3=eng_state,
## LD4=event_overflow, LD5=scan_active, LD6=scan_done (LD0..LD3 onboard + RGB/JA spare)
set_property -dict { PACKAGE_PIN H5    IOSTANDARD LVCMOS33 } [get_ports { status_leds[0] }];
set_property -dict { PACKAGE_PIN J5    IOSTANDARD LVCMOS33 } [get_ports { status_leds[1] }];
set_property -dict { PACKAGE_PIN T9    IOSTANDARD LVCMOS33 } [get_ports { status_leds[2] }];
set_property -dict { PACKAGE_PIN T10   IOSTANDARD LVCMOS33 } [get_ports { status_leds[3] }];
set_property -dict { PACKAGE_PIN E1    IOSTANDARD LVCMOS33 } [get_ports { status_leds[4] }];
set_property -dict { PACKAGE_PIN F6    IOSTANDARD LVCMOS33 } [get_ports { status_leds[5] }];
set_property -dict { PACKAGE_PIN G6    IOSTANDARD LVCMOS33 } [get_ports { status_leds[6] }];

## Bidirectional Protocol I/O Bus on Pmod JA (`pmod_uio[7:0]`)
## Enable weak internal pull-ups on pins 0 & 1 for quick I2C/PS2/1-Wire bench checks
## (still use external 2.2k-4.7k pull-ups for Fast-mode 400 kHz I2C).
set_property -dict { PACKAGE_PIN G13   IOSTANDARD LVCMOS33 PULLUP TRUE } [get_ports { pmod_uio[0] }];
set_property -dict { PACKAGE_PIN B11   IOSTANDARD LVCMOS33 PULLUP TRUE } [get_ports { pmod_uio[1] }];
set_property -dict { PACKAGE_PIN A11   IOSTANDARD LVCMOS33 } [get_ports { pmod_uio[2] }];
set_property -dict { PACKAGE_PIN D12   IOSTANDARD LVCMOS33 } [get_ports { pmod_uio[3] }];
set_property -dict { PACKAGE_PIN D13   IOSTANDARD LVCMOS33 } [get_ports { pmod_uio[4] }];
set_property -dict { PACKAGE_PIN B18   IOSTANDARD LVCMOS33 } [get_ports { pmod_uio[5] }];
set_property -dict { PACKAGE_PIN A18   IOSTANDARD LVCMOS33 } [get_ports { pmod_uio[6] }];
set_property -dict { PACKAGE_PIN K16   IOSTANDARD LVCMOS33 } [get_ports { pmod_uio[7] }];
