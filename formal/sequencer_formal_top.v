/* SPDX-License-Identifier: Apache-2.0 */
`timescale 1ns/1ps
`default_nettype none

// Top-level formal wrapper for unbounded SymbiYosys BMC + k-induction proofs
// on protocol_sequencer (companion to whitebox SVA properties inside src/protocol_sequencer.v).
module sequencer_formal_top (
    input  wire        clk,
    input  wire        rst_n,

    input  wire        prog_we,
    input  wire [5:0]  prog_addr,
    input  wire [15:0] prog_wdata,
    input  wire        prog_valid,
    input  wire        prog_clear,

    input  wire        cmd_start,
    input  wire [11:0] cmd_param,
    input  wire [11:0] cmd_param2,
    input  wire        cmd_halt,

    input  wire [7:0]  cfg_sync_mask,
    input  wire [15:0] cfg_cycle_budget,
    input  wire [7:0]  cfg_cap_mask,
    input  wire [1:0]  cfg_cap_mode,
    input  wire        cfg_rx_lsb,
    input  wire [1:0]  cfg_crc_mode,
    input  wire        cfg_crc_on_rx,
    input  wire [15:0] cfg_crc_poly,
    input  wire        crc_seed_we,
    input  wire [15:0] crc_seed_wdata,

    input  wire        tx_fifo_clear,
    input  wire        tx_fifo_push,
    input  wire [7:0]  tx_fifo_wdata,

    input  wire [7:0]  peer_mbox_data,
    input  wire        peer_mbox_valid,
    input  wire        mbox_tx_pop_in,
    input  wire        peer_trig_in,
    input  wire        ext_trig_in,

    input  wire        event_pop,
    output wire [3:0]  event_count_o,
    output wire        event_overflow_o,
    output wire [7:0]  event_head_tag_o,
    output wire [15:0] event_head_ts_o,

    output wire [1:0]  eng_state_o,
    output wire [5:0]  pc_o,
    output wire        last_sample_o,
    output wire [7:0]  sample_reg_o,
    output wire [15:0] cycle_cnt_o,
    output wire [7:0]  last_mark_tag_o,
    output wire [2:0]  stop_reason_o,
    output wire [15:0] crc_reg_o,
    output wire [3:0]  tx_fifo_count_o,

    output wire [7:0]  mbox_tx_data_o,
    output wire        mbox_tx_valid_o,
    output wire        peer_mbox_pop_o,
    output wire        trig_out_o,

    input  wire [7:0]  uio_in,
    output wire [7:0]  uio_out_o,
    output wire [7:0]  uio_oe_o,
    output wire        trial_active_o
);

  protocol_sequencer #(
      .PROG_DEPTH    (64),
      .ADDR_W        (6),
      .EVENT_DEPTH   (8),
      .EVENT_PTR_W   (3),
      .TX_FIFO_DEPTH (8),
      .TX_FIFO_PTR_W (3)
  ) u_dut (
      .clk              (clk),
      .rst_n            (rst_n),
      .prog_we          (prog_we),
      .prog_addr        (prog_addr),
      .prog_wdata       (prog_wdata),
      .prog_valid       (prog_valid),
      .prog_clear       (prog_clear),
      .cmd_start        (cmd_start),
      .cmd_param        (cmd_param),
      .cmd_param2       (cmd_param2),
      .cmd_halt         (cmd_halt),
      .cfg_sync_mask    (cfg_sync_mask),
      .cfg_cycle_budget (cfg_cycle_budget),
      .cfg_cap_mask     (cfg_cap_mask),
      .cfg_cap_mode     (cfg_cap_mode),
      .cfg_rx_lsb       (cfg_rx_lsb),
      .cfg_crc_mode     (cfg_crc_mode),
      .cfg_crc_on_rx    (cfg_crc_on_rx),
      .cfg_crc_poly     (cfg_crc_poly),
      .crc_seed_we      (crc_seed_we),
      .crc_seed_wdata   (crc_seed_wdata),
      .tx_fifo_clear    (tx_fifo_clear),
      .tx_fifo_push     (tx_fifo_push),
      .tx_fifo_wdata    (tx_fifo_wdata),
      .peer_mbox_data   (peer_mbox_data),
      .peer_mbox_valid  (peer_mbox_valid),
      .mbox_tx_pop_in   (mbox_tx_pop_in),
      .peer_trig_in     (peer_trig_in),
      .ext_trig_in      (ext_trig_in),
      .event_pop        (event_pop),
      .event_count_o    (event_count_o),
      .event_overflow_o (event_overflow_o),
      .event_head_tag_o (event_head_tag_o),
      .event_head_ts_o  (event_head_ts_o),
      .eng_state_o      (eng_state_o),
      .pc_o             (pc_o),
      .last_sample_o    (last_sample_o),
      .sample_reg_o     (sample_reg_o),
      .cycle_cnt_o      (cycle_cnt_o),
      .last_mark_tag_o  (last_mark_tag_o),
      .stop_reason_o    (stop_reason_o),
      .crc_reg_o        (crc_reg_o),
      .tx_fifo_count_o  (tx_fifo_count_o),
      .mbox_tx_data_o   (mbox_tx_data_o),
      .mbox_tx_valid_o  (mbox_tx_valid_o),
      .peer_mbox_pop_o  (peer_mbox_pop_o),
      .trig_out_o       (trig_out_o),
      .uio_in           (uio_in),
      .uio_out_o        (uio_out_o),
      .uio_oe_o         (uio_oe_o),
      .trial_active_o   (trial_active_o)
  );

`ifdef FORMAL
  reg f_past_valid = 1'b0;
  always @(posedge clk) begin
    f_past_valid <= 1'b1;
  end

  always @(*) begin
    if (!f_past_valid) begin
      assume (!rst_n);
    end
  end

  always @(posedge clk) begin
    if (f_past_valid) begin
      // Port-level invariants over all reachable trajectories & induction states
      assert (event_count_o <= 4'd8);
      assert (tx_fifo_count_o <= 4'd8);
      assert ((eng_state_o != 2'd3) || (uio_oe_o == 8'h00));
      assert (trial_active_o == (eng_state_o == 2'd1));
    end

    if (f_past_valid && !$past(rst_n)) begin
      assert (eng_state_o == 2'd0);
      assert (pc_o == 6'd0);
      assert (uio_oe_o == 8'h00);
      assert (uio_out_o == 8'h00);
      assert (event_count_o == 4'd0);
      assert (tx_fifo_count_o == 4'd0);
      assert (stop_reason_o == 3'd0);
      assert (cycle_cnt_o == 16'd0);
      assert (trial_active_o == 1'b0);
    end
  end
`endif

endmodule
`default_nettype wire
