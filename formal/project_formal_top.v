/* SPDX-License-Identifier: Apache-2.0 */
`timescale 1ns/1ps
`default_nettype none

// Top-level formal wrapper for SymbiYosys BMC + k-induction proofs on
// tt_um_harjag_21_timing_explorer (simultaneously verifying both in-situ
// u_lane0 / u_lane1 whitebox SVA blocks inside src/protocol_sequencer.v).
module project_formal_top (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       ena,
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe
);

  tt_um_harjag_21_timing_explorer #(
      .CLKS_PER_BIT(2)
  ) u_dut (
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );

`ifdef FORMAL
  reg f_past_valid = 1'b0;
  always @(posedge clk) begin
    f_past_valid <= 1'b1;
  end

  always @(*) begin
    if (!f_past_valid) begin
      assume (!rst_n || !ena);
    end
  end

  always @(posedge clk) begin
    if (f_past_valid) begin
      // Lane 0 ENG_RUN always asserts TRIAL_ACTIVE on uo_out[1]
      assert ((uo_out[4:3] != 2'd1) || uo_out[1]);
      // Autonomous scanner scan_active (uo_out[6]) and scan_done (uo_out[7]) are mutually exclusive
      assert (!(uo_out[6] && uo_out[7]));
    end

    // Reset & Tiny Tapeout mux deselection safety (rst_active_n = rst_n & ena)
    if (f_past_valid && (!$past(rst_n) || !$past(ena))) begin
      assert (uio_oe == 8'h00);
      assert (uio_out == 8'h00);
      assert (uo_out == 8'b0000_0001);
    end
  end
`endif

endmodule
`default_nettype wire
