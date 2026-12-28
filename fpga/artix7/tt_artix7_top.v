/* SPDX-License-Identifier: Apache-2.0 */
`timescale 1ns/1ps
`default_nettype none

// Turnkey Xilinx Artix-7 (e.g., Digilent Arty A7-35T/100T) top-level wrapper for
// `tt_um_harjag_21_timing_explorer`.
// - Divides 100 MHz board oscillator -> 50 MHz matching info.yaml `clock_hz: 50000000`.
// - Maps USB-UART (ui_in[0], uo_out[0]), baud switches (ui_in[2:1]), and status LEDs (uo_out[7:1]).
// - Instantiates bidirectional tri-state PMOD buffers on `pmod_uio[7:0]`.
module tt_artix7_top #(
    parameter integer CLKS_PER_BIT = 8
) (
    input  wire       clk_100mhz,
    input  wire       rst_btn_n,
    input  wire       uart_rx,
    input  wire [1:0] sw_baud_sel,
    input  wire       sw_fast_baud,
    input  wire       ext_trig,
    output wire       uart_tx,
    output wire [6:0] status_leds,
    inout  wire [7:0] pmod_uio
);
  reg clk_50mhz = 1'b0;

  always @(posedge clk_100mhz or negedge rst_btn_n) begin
    if (!rst_btn_n) begin
      clk_50mhz <= 1'b0;
    end else begin
      clk_50mhz <= ~clk_50mhz;
    end
  end

  wire clk_50mhz_buf;
`ifdef SYNTHESIS
`define TT_USE_XILINX_BUFG 1
`elsif XILINX_SYNTH
`define TT_USE_XILINX_BUFG 1
`endif
`ifdef TT_USE_XILINX_BUFG
  BUFG u_clk50_bufg (
      .I(clk_50mhz),
      .O(clk_50mhz_buf)
  );
`else
  assign clk_50mhz_buf = clk_50mhz;
`endif
`undef TT_USE_XILINX_BUFG

  reg [1:0] rst_sync_n = 2'b00;
  always @(posedge clk_50mhz_buf or negedge rst_btn_n) begin
    if (!rst_btn_n) begin
      rst_sync_n <= 2'b00;
    end else begin
      rst_sync_n <= {rst_sync_n[0], 1'b1};
    end
  end
  wire core_rst_n = rst_sync_n[1];

  wire [7:0] uio_in;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;
  wire [7:0] uo_out;
  wire [7:0] ui_in = {3'b000, sw_fast_baud, ext_trig, sw_baud_sel, uart_rx};

  assign uart_tx     = uo_out[0];
  assign status_leds = uo_out[7:1];

  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : g_pmod_iobuf
      assign pmod_uio[i] = uio_oe[i] ? uio_out[i] : 1'bz;
      assign uio_in[i]   = pmod_uio[i];
    end
  endgenerate

  tt_um_harjag_21_timing_explorer #(
      .CLKS_PER_BIT(CLKS_PER_BIT)
  ) u_asic (
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (1'b1),
      .clk    (clk_50mhz_buf),
      .rst_n  (core_rst_n)
  );
endmodule
`default_nettype wire
