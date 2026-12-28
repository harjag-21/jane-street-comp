/* SPDX-License-Identifier: Apache-2.0 */
/* Timing Boundary Explorer v3.0: dual-lane sequencer, crossbar, BER/LA scanner, CRC/LFSR & TX FIFO. */
`ifndef __librelane__
`timescale 1ns/1ps
`endif
`default_nettype none

module tt_um_harjag_21_timing_explorer #(
    parameter integer CLKS_PER_BIT = 8
) (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

  localparam integer PROG_DEPTH  = 64;
  localparam integer EVENT_DEPTH = 8;

  // Runtime baud-rate divider selectable via ui_in[2:1], with 8x fast mode on ui_in[4]:
  //   00 -> CLKS_PER_BIT parameter (8 default: fast sim)
  //   01 -> 104 (12 MHz @ 115200) | FAST(ui_in[4]=1): 13  (~923k)
  //   10 -> 217 (25 MHz @ 115200) | FAST(ui_in[4]=1): 27  (~926k)
  //   11 -> 434 (50 MHz @ 115200) | FAST(ui_in[4]=1): 54  (~926k)
  wire fast_baud = ui_in[4];
  wire [15:0] bit_clks = (ui_in[2:1] == 2'b01) ? (fast_baud ? 16'd13  : 16'd104) :
                         (ui_in[2:1] == 2'b10) ? (fast_baud ? 16'd27  : 16'd217) :
                         (ui_in[2:1] == 2'b11) ? (fast_baud ? 16'd54  : 16'd434) :
                                                 CLKS_PER_BIT[15:0];
  wire [15:0] bit_clks_safe     = (bit_clks < 16'd2) ? 16'd2 : bit_clks;
  wire [15:0] half_bit_clks     = {1'b0, bit_clks_safe[15:1]};
  wire [15:0] frame_timeout_lim = {bit_clks_safe[9:0], 6'd0};

  localparam [2:0] RX_IDLE = 3'd0, RX_START = 3'd1, RX_DATA = 3'd2, RX_STOP = 3'd3;
  localparam [1:0] TX_IDLE = 2'd0, TX_START = 2'd1, TX_DATA = 2'd2, TX_STOP = 2'd3;

  localparam [3:0] CMD_SYNC      = 4'd0,
                   CMD_BODY      = 4'd1,
                   CMD_CRC       = 4'd2,
                   CMD_EXEC      = 4'd3,
                   CMD_PREP      = 4'd4,
                   CMD_SEND      = 4'd5,
                   CMD_TX_BUSY   = 4'd6,
                   CMD_TX_DONE   = 4'd7,
                   CMD_FIFO_PUSH = 4'd8;

  localparam [7:0] OP_PING_INFO        = 8'h10,
                   OP_BEGIN_LOAD       = 8'h11,
                   OP_WRITE_WORD       = 8'h12,
                   OP_COMMIT_LOAD      = 8'h13,
                   OP_START            = 8'h14,
                   OP_HALT             = 8'h15,
                   OP_READ_STATUS      = 8'h16,
                   OP_POP_EVENT        = 8'h17,
                   OP_READ_CYCLE_CNT   = 8'h18,
                   OP_PATCH_WORD       = 8'h19,
                   OP_CFG_SCAN         = 8'h1A,
                   OP_START_SCAN       = 8'h1B,
                   OP_READ_SCAN_STATUS = 8'h1C,
                   OP_READ_SCAN_FAIL   = 8'h1D,
                   OP_SET_CTRL         = 8'h1E,
                   OP_CFG_SCAN_2D      = 8'h1F,
                   OP_START_SCAN_2D    = 8'h20,
                   OP_READ_SCAN_2D     = 8'h21,
                   OP_SET_LANE_CFG     = 8'h22,
                   OP_START_DUAL       = 8'h23,
                   OP_CFG_BER_SCAN     = 8'h24,
                   OP_START_BER_SCAN   = 8'h25,
                   OP_TX_FIFO          = 8'h26,
                   OP_CFG_CRC_RX       = 8'h27;

  localparam [7:0] ST_OK        = 8'h00,
                   ST_BAD_CRC   = 8'h01,
                   ST_BAD_OP    = 8'h02,
                   ST_BAD_ARG   = 8'h03,
                   ST_BAD_STATE = 8'h04,
                   ST_CHECKSUM  = 8'h05;

  localparam [1:0] ENG_RUN    = 2'd1,
                   ENG_HALTED = 2'd2;

  localparam [1:0] SCAN_IDLE   = 2'd0,
                   SCAN_LAUNCH = 2'd1,
                   SCAN_ARM    = 2'd2,
                   SCAN_WAIT   = 2'd3;

  localparam [1:0] SCAN_MODE_1D  = 2'd0,
                   SCAN_MODE_2D  = 2'd1,
                   SCAN_MODE_BER = 2'd2;

  wire rst_active_n = rst_n & ena;

  // UART RX + external trigger 2-FF input synchronizers
  reg       rx_d1, rx_d2;
  reg       ext_trig_d1, ext_trig_d2;
  reg [2:0] rx_state;
  reg [15:0] rx_count;
  reg [2:0] rx_bit;
  reg [7:0] rx_shift, rx_byte;
  reg       rx_byte_valid;

  // UART TX
  reg [1:0] tx_state;
  reg [15:0] tx_count;
  reg [2:0] tx_bit;
  reg [7:0] tx_shift, tx_data;
  reg       tx_start, tx_busy;

  // Loader & command FSM
  reg [3:0]  cmd_state;
  reg [2:0]  body_idx, resp_idx;
  reg [15:0] frame_timer;
  reg [7:0]  crc_work, tx_crc;
  reg [7:0]  req_op, req_id, req_arg0, req_arg1, req_arg2, req_arg3;
  reg [7:0]  cmd_status, resp_d0, resp_d1, resp_d2, resp_d3;
  reg [7:0]  response [0:6];

  reg        active_lane;
  reg        cfg_scan_dual_launch;
  reg        cfg_la_en;
  reg [7:0]  cfg_lane0_mask, cfg_lane1_mask, cfg_loopback_mask;
  reg [11:0] lane1_scan_param;

  reg        prog_we, prog_clear, prog_valid_0, prog_valid_1, load_active;
  reg [5:0]  prog_addr;
  reg [15:0] prog_wdata;
  reg [6:0]  load_len, load_idx;
  reg [7:0]  exp_crc, exp_sum, calc_crc, calc_sum;

  reg        cmd_start_0, cmd_halt_0, event_pop_0;
  reg [11:0] cmd_param_0, cmd_param2_0;
  reg [7:0]  cfg_sync_mask_0, cfg_cap_mask_0;
  reg [1:0]  cfg_cap_mode_0;
  reg [15:0] cfg_cycle_budget_0;
  reg        cfg_rx_lsb_0, cfg_crc_on_rx_0, crc_seed_we_0;
  reg [1:0]  cfg_crc_mode_0;
  reg [15:0] cfg_crc_poly_0;
  reg        tx_fifo_clear_0, tx_fifo_push_0;

  reg        cmd_start_1, cmd_halt_1, event_pop_1;
  reg [11:0] cmd_param_1, cmd_param2_1;
  reg [7:0]  cfg_sync_mask_1, cfg_cap_mask_1;
  reg [1:0]  cfg_cap_mode_1;
  reg [15:0] cfg_cycle_budget_1;
  reg        cfg_rx_lsb_1, cfg_crc_on_rx_1, crc_seed_we_1;
  reg [1:0]  cfg_crc_mode_1;
  reg [15:0] cfg_crc_poly_1;
  reg        tx_fifo_clear_1, tx_fifo_push_1;

  reg [15:0] crc_seed_wdata;
  reg [7:0]  tx_fifo_wdata;
  reg [1:0]  tx_push_rem;
  reg [7:0]  tx_push_b1, tx_push_b2;

  // Autonomous on-chip scan controller (1D: 0..32, 2D: 16x32, BER: up to 64x255)
  reg [1:0]  scan_state, scan_mode;
  reg        scan_active, scan_done, scan_pass_mode;
  reg        ber_target_lane;
  reg [7:0]  scan_param_start_lsb, scan_param_step, scan_expected;
  reg [5:0]  scan_num_steps, scan_pass_cnt, scan_fail_cnt;
  reg [6:0]  scan_idx;
  reg [7:0]  ber_repeats, ber_rep_idx;
  reg [6:0]  ber_steps;
  reg [3:0]  ber_y_start_hi;
  reg [11:0] scan_cur_param, scan_y_start;
  reg [31:0] scan_pass_bitmap;
  reg [11:0] scan2_x_start, scan2_cur_x;
  reg [7:0]  scan2_x_step;
  reg [4:0]  scan2_nx, scan2_x_idx;
  reg [15:0] scan2_total_pass, scan2_total_fail;
  reg [31:0] scan2_grid [0:15];
  reg        first_fail_valid;
  reg [5:0]  first_fail_idx;
  reg [11:0] first_fail_param, first_fail_param2;
  reg [3:0]  first_fail_x_idx;
  reg [1:0]  first_fail_state;
  reg [2:0]  first_fail_stop_reason;
  reg [7:0]  first_fail_sample, first_fail_tag;
  reg [15:0] first_fail_cycles;
  reg [3:0]  first_fail_evcnt;

  // Hardware Logic Analyzer (aliases scan2_grid[0:15] when cfg_la_en && !scan_active)
  reg [7:0]  la_prev, la_delta;
  reg [5:0]  la_wptr;
  reg        la_overflow;

  // Lane 0 & Lane 1 outputs
  wire [3:0]  event_count_0, event_count_1;
  wire        event_overflow_0, event_overflow_1;
  wire [7:0]  event_head_tag_0, event_head_tag_1;
  wire [15:0] event_head_ts_0, event_head_ts_1;
  wire [1:0]  eng_state_0, eng_state_1;
  wire [5:0]  pc_0, pc_1;
  wire        last_sample_0, last_sample_1;
  wire [7:0]  sample_reg_0, sample_reg_1;
  wire [15:0] cycle_cnt_0, cycle_cnt_1;
  wire [7:0]  last_mark_tag_0, last_mark_tag_1;
  wire [2:0]  stop_reason_0, stop_reason_1;
  wire [15:0] crc_reg_0, crc_reg_1;
  wire [3:0]  tx_fifo_count_0, tx_fifo_count_1;
  wire [7:0]  mbox_tx_data_0, mbox_tx_data_1;
  wire        mbox_tx_valid_0, mbox_tx_valid_1;
  wire        peer_mbox_pop_0, peer_mbox_pop_1;
  wire        trig_out_0, trig_out_1;
  wire [7:0]  uio_out_0, uio_out_1;
  wire [7:0]  uio_oe_0, uio_oe_1;
  wire        trial_active_0, trial_active_1;

  // Active-lane selected telemetry & config
  wire        sel_prog_valid     = active_lane ? prog_valid_1     : prog_valid_0;
  wire [1:0]  sel_eng_state      = active_lane ? eng_state_1      : eng_state_0;
  wire [5:0]  sel_pc             = active_lane ? pc_1             : pc_0;
  wire        sel_last_sample    = active_lane ? last_sample_1    : last_sample_0;
  wire [7:0]  sel_sample_reg     = active_lane ? sample_reg_1     : sample_reg_0;
  wire [15:0] sel_cycle_cnt      = active_lane ? cycle_cnt_1      : cycle_cnt_0;
  wire [2:0]  sel_stop_reason    = active_lane ? stop_reason_1    : stop_reason_0;
  wire [3:0]  sel_event_count    = active_lane ? event_count_1    : event_count_0;
  wire        sel_event_overflow = active_lane ? event_overflow_1 : event_overflow_0;
  wire [7:0]  sel_event_head_tag = active_lane ? event_head_tag_1 : event_head_tag_0;
  wire [15:0] sel_event_head_ts  = active_lane ? event_head_ts_1  : event_head_ts_0;
  wire [7:0]  sel_cfg_sync_mask  = active_lane ? cfg_sync_mask_1  : cfg_sync_mask_0;
  wire [7:0]  sel_cfg_cap_mask   = active_lane ? cfg_cap_mask_1   : cfg_cap_mask_0;
  wire [1:0]  sel_cfg_cap_mode   = active_lane ? cfg_cap_mode_1   : cfg_cap_mode_0;
  wire [15:0] sel_cfg_cycle_budget = active_lane ? cfg_cycle_budget_1 : cfg_cycle_budget_0;
  wire        sel_cfg_rx_lsb     = active_lane ? cfg_rx_lsb_1     : cfg_rx_lsb_0;
  wire [1:0]  sel_cfg_crc_mode   = active_lane ? cfg_crc_mode_1   : cfg_crc_mode_0;
  wire        sel_cfg_crc_on_rx  = active_lane ? cfg_crc_on_rx_1  : cfg_crc_on_rx_0;
  wire [15:0] sel_crc_reg        = active_lane ? crc_reg_1        : crc_reg_0;
  wire [3:0]  sel_tx_fifo_count  = active_lane ? tx_fifo_count_1  : tx_fifo_count_0;

  // Dual-lane pin crossbar, internal wired-AND virtual bus, and LA observation
  wire [7:0] virt_bus;
  wire [7:0] lane0_uio_in, lane1_uio_in;
  wire [7:0] la_obs;
  genvar b;
  generate
    for (b = 0; b < 8; b = b + 1) begin : g_xbar
      wire l0_oe = uio_oe_0[b] & cfg_lane0_mask[b];
      wire l1_oe = uio_oe_1[b] & cfg_lane1_mask[b];
      assign virt_bus[b]     = (l0_oe && l1_oe) ? (uio_out_0[b] & uio_out_1[b]) :
                               l0_oe ? uio_out_0[b] :
                               l1_oe ? uio_out_1[b] : 1'b1;
      assign lane0_uio_in[b] = cfg_loopback_mask[b] ? virt_bus[b] : uio_in[b];
      assign lane1_uio_in[b] = cfg_loopback_mask[b] ? virt_bus[b] : uio_in[b];
      assign uio_oe[b]       = l0_oe | l1_oe;
      assign uio_out[b]      = (l0_oe && l1_oe) ? (uio_out_0[b] & uio_out_1[b]) :
                               l0_oe ? uio_out_0[b] : uio_out_1[b];
      assign la_obs[b]       = cfg_loopback_mask[b] ? virt_bus[b] :
                               (uio_oe[b] ? uio_out[b] : uio_in[b]);
    end
  endgenerate

  // Autonomous scan evaluation routing
  wire       scan_use_lane1  = (scan_mode == SCAN_MODE_BER) && ber_target_lane;
  wire [1:0] scan_eval_state = scan_use_lane1 ? eng_state_1     : eng_state_0;
  wire [3:0] scan_eval_evcnt = scan_use_lane1 ? event_count_1   : event_count_0;
  wire [7:0] scan_eval_tag   = scan_use_lane1 ? last_mark_tag_1 : last_mark_tag_0;
  wire [7:0] scan_eval_samp  = scan_use_lane1 ? sample_reg_1    : sample_reg_0;
  wire [15:0] scan_eval_cyc  = scan_use_lane1 ? cycle_cnt_1     : cycle_cnt_0;
  wire [2:0] scan_eval_stop  = scan_use_lane1 ? stop_reason_1   : stop_reason_0;
  wire       scan_point_pass = (scan_eval_state == ENG_HALTED) &&
                               (scan_pass_mode
                                 ? ((scan_eval_evcnt != 4'd0) && (scan_eval_tag == scan_expected))
                                 : (scan_eval_samp == scan_expected));
  wire [6:0] scan_idx_next     = scan_idx + 7'd1;
  wire [4:0] scan2_x_idx_next  = scan2_x_idx + 5'd1;
  wire [7:0] ber_rep_idx_next  = ber_rep_idx + 8'd1;
  wire       scan_wait_done    = (eng_state_0 != ENG_RUN) &&
                                 (!(cfg_scan_dual_launch || scan_use_lane1) || (eng_state_1 != ENG_RUN));

  // LA edge detection (defaults to all pins & both edges when cfg_la_en=1 and cfg_cap_* are 0)
  wire       la_capture_active = cfg_la_en && !scan_active;
  wire [7:0] la_mask_eff       = (cfg_cap_mask_0 != 8'h00) ? cfg_cap_mask_0 : 8'hFF;
  wire [1:0] la_mode_eff       = (cfg_cap_mode_0 != 2'b00) ? cfg_cap_mode_0 : 2'b11;
  wire [7:0] la_diff           = (la_obs ^ la_prev) & la_mask_eff;
  wire [7:0] la_rise           = la_mode_eff[0] ? (la_diff & la_obs)  : 8'h00;
  wire [7:0] la_fall           = la_mode_eff[1] ? (la_diff & ~la_obs) : 8'h00;
  wire       la_edge_hit       = ((la_rise | la_fall) != 8'h00);

  wire [4:0] fifo_next_sum     = {1'b0, sel_tx_fifo_count} + {1'b0, req_arg0[3:0]};
  wire [3:0] fifo_next_clamped = (fifo_next_sum > 5'd8) ? 4'd8 : fifo_next_sum[3:0];

  integer i;

  function [7:0] crc8_byte;
    input [7:0] crc_in;
    input [7:0] data_in;
    reg [7:0] c;
    integer k;
    begin
      c = crc_in ^ data_in;
      for (k = 0; k < 8; k = k + 1) begin
        c = c[7] ? ((c << 1) ^ 8'h07) : (c << 1);
      end
      crc8_byte = c;
    end
  endfunction

  wire [7:0] rx_crc_init = crc8_byte(8'h00, 8'hA5);
  wire [7:0] rx_crc_next = crc8_byte(crc_work, rx_byte);
  wire [7:0] prog_crc_s1 = crc8_byte(calc_crc, req_arg1);
  wire [7:0] prog_crc_s2 = crc8_byte(prog_crc_s1, req_arg2);
  wire [7:0] tx_crc_next = crc8_byte(tx_crc, response[resp_idx]);

  protocol_sequencer #(
      .PROG_DEPTH(PROG_DEPTH),
      .ADDR_W(6),
      .EVENT_DEPTH(EVENT_DEPTH),
      .EVENT_PTR_W(3)
  ) u_lane0 (
      .clk             (clk),
      .rst_n           (rst_active_n),
      .prog_we         (prog_we && !active_lane),
      .prog_addr       (prog_addr),
      .prog_wdata      (prog_wdata),
      .prog_valid      (prog_valid_0),
      .prog_clear      (prog_clear && !active_lane),
      .cmd_start       (cmd_start_0),
      .cmd_param       (cmd_param_0),
      .cmd_param2      (cmd_param2_0),
      .cmd_halt        (cmd_halt_0),
      .cfg_sync_mask   (cfg_sync_mask_0),
      .cfg_cycle_budget(cfg_cycle_budget_0),
      .cfg_cap_mask    (cfg_cap_mask_0),
      .cfg_cap_mode    (cfg_cap_mode_0),
      .cfg_rx_lsb      (cfg_rx_lsb_0),
      .cfg_crc_mode    (cfg_crc_mode_0),
      .cfg_crc_on_rx   (cfg_crc_on_rx_0),
      .cfg_crc_poly    (cfg_crc_poly_0),
      .crc_seed_we     (crc_seed_we_0),
      .crc_seed_wdata  (crc_seed_wdata),
      .tx_fifo_clear   (tx_fifo_clear_0),
      .tx_fifo_push    (tx_fifo_push_0),
      .tx_fifo_wdata   (tx_fifo_wdata),
      .peer_mbox_data  (mbox_tx_data_1),
      .peer_mbox_valid (mbox_tx_valid_1),
      .mbox_tx_pop_in  (peer_mbox_pop_1),
      .peer_trig_in    (trig_out_1),
      .ext_trig_in     (ext_trig_d2),
      .event_pop       (event_pop_0),
      .event_count_o   (event_count_0),
      .event_overflow_o(event_overflow_0),
      .event_head_tag_o(event_head_tag_0),
      .event_head_ts_o (event_head_ts_0),
      .eng_state_o     (eng_state_0),
      .pc_o            (pc_0),
      .last_sample_o   (last_sample_0),
      .sample_reg_o    (sample_reg_0),
      .cycle_cnt_o     (cycle_cnt_0),
      .last_mark_tag_o (last_mark_tag_0),
      .stop_reason_o   (stop_reason_0),
      .crc_reg_o       (crc_reg_0),
      .tx_fifo_count_o (tx_fifo_count_0),
      .mbox_tx_data_o  (mbox_tx_data_0),
      .mbox_tx_valid_o (mbox_tx_valid_0),
      .peer_mbox_pop_o (peer_mbox_pop_0),
      .trig_out_o      (trig_out_0),
      .uio_in          (lane0_uio_in),
      .uio_out_o       (uio_out_0),
      .uio_oe_o        (uio_oe_0),
      .trial_active_o  (trial_active_0)
  );

  protocol_sequencer #(
      .PROG_DEPTH(PROG_DEPTH),
      .ADDR_W(6),
      .EVENT_DEPTH(EVENT_DEPTH),
      .EVENT_PTR_W(3)
  ) u_lane1 (
      .clk             (clk),
      .rst_n           (rst_active_n),
      .prog_we         (prog_we && active_lane),
      .prog_addr       (prog_addr),
      .prog_wdata      (prog_wdata),
      .prog_valid      (prog_valid_1),
      .prog_clear      (prog_clear && active_lane),
      .cmd_start       (cmd_start_1),
      .cmd_param       (cmd_param_1),
      .cmd_param2      (cmd_param2_1),
      .cmd_halt        (cmd_halt_1),
      .cfg_sync_mask   (cfg_sync_mask_1),
      .cfg_cycle_budget(cfg_cycle_budget_1),
      .cfg_cap_mask    (cfg_cap_mask_1),
      .cfg_cap_mode    (cfg_cap_mode_1),
      .cfg_rx_lsb      (cfg_rx_lsb_1),
      .cfg_crc_mode    (cfg_crc_mode_1),
      .cfg_crc_on_rx   (cfg_crc_on_rx_1),
      .cfg_crc_poly    (cfg_crc_poly_1),
      .crc_seed_we     (crc_seed_we_1),
      .crc_seed_wdata  (crc_seed_wdata),
      .tx_fifo_clear   (tx_fifo_clear_1),
      .tx_fifo_push    (tx_fifo_push_1),
      .tx_fifo_wdata   (tx_fifo_wdata),
      .peer_mbox_data  (mbox_tx_data_0),
      .peer_mbox_valid (mbox_tx_valid_0),
      .mbox_tx_pop_in  (peer_mbox_pop_0),
      .peer_trig_in    (trig_out_0),
      .ext_trig_in     (ext_trig_d2),
      .event_pop       (event_pop_1),
      .event_count_o   (event_count_1),
      .event_overflow_o(event_overflow_1),
      .event_head_tag_o(event_head_tag_1),
      .event_head_ts_o (event_head_ts_1),
      .eng_state_o     (eng_state_1),
      .pc_o            (pc_1),
      .last_sample_o   (last_sample_1),
      .sample_reg_o    (sample_reg_1),
      .cycle_cnt_o     (cycle_cnt_1),
      .last_mark_tag_o (last_mark_tag_1),
      .stop_reason_o   (stop_reason_1),
      .crc_reg_o       (crc_reg_1),
      .tx_fifo_count_o (tx_fifo_count_1),
      .mbox_tx_data_o  (mbox_tx_data_1),
      .mbox_tx_valid_o (mbox_tx_valid_1),
      .peer_mbox_pop_o (peer_mbox_pop_1),
      .trig_out_o      (trig_out_1),
      .uio_in          (lane1_uio_in),
      .uio_out_o       (uio_out_1),
      .uio_oe_o        (uio_oe_1),
      .trial_active_o  (trial_active_1)
  );

  // UART RX: 8N1, LSB first, 2-FF synchronized + EXT_TRIG 2-FF sync
  always @(posedge clk or negedge rst_active_n) begin
    if (!rst_active_n) begin
      rx_d1         <= 1'b1;
      rx_d2         <= 1'b1;
      ext_trig_d1   <= 1'b0;
      ext_trig_d2   <= 1'b0;
      rx_state      <= RX_IDLE;
      rx_count      <= 16'd0;
      rx_bit        <= 3'd0;
      rx_shift      <= 8'h00;
      rx_byte       <= 8'h00;
      rx_byte_valid <= 1'b0;
    end else begin
      rx_d1         <= ui_in[0];
      rx_d2         <= rx_d1;
      ext_trig_d1   <= ui_in[3];
      ext_trig_d2   <= ext_trig_d1;
      rx_byte_valid <= 1'b0;
      case (rx_state)
        RX_IDLE: begin
          if (!rx_d2) begin
            rx_state <= RX_START;
            rx_count <= half_bit_clks - 16'd1;
          end
        end
        RX_START: begin
          if (rx_count == 16'd0) begin
            if (!rx_d2) begin
              rx_state <= RX_DATA;
              rx_count <= bit_clks_safe - 16'd1;
              rx_bit   <= 3'd0;
            end else begin
              rx_state <= RX_IDLE;
            end
          end else begin
            rx_count <= rx_count - 16'd1;
          end
        end
        RX_DATA: begin
          if (rx_count == 16'd0) begin
            rx_count         <= bit_clks_safe - 16'd1;
            rx_shift[rx_bit] <= rx_d2;
            if (rx_bit == 3'd7) begin
              rx_state <= RX_STOP;
            end else begin
              rx_bit <= rx_bit + 3'd1;
            end
          end else begin
            rx_count <= rx_count - 16'd1;
          end
        end
        RX_STOP: begin
          if (rx_count == 16'd0) begin
            rx_state <= RX_IDLE;
            if (rx_d2) begin
              rx_byte       <= rx_shift;
              rx_byte_valid <= 1'b1;
            end
          end else begin
            rx_count <= rx_count - 16'd1;
          end
        end
        default: rx_state <= RX_IDLE;
      endcase
    end
  end

  // UART TX: 8N1, LSB first.
  always @(posedge clk or negedge rst_active_n) begin
    if (!rst_active_n) begin
      tx_state <= TX_IDLE;
      tx_count <= 16'd0;
      tx_bit   <= 3'd0;
      tx_shift <= 8'hFF;
      tx_busy  <= 1'b0;
    end else begin
      case (tx_state)
        TX_IDLE: begin
          tx_busy <= 1'b0;
          if (tx_start) begin
            tx_shift <= tx_data;
            tx_bit   <= 3'd0;
            tx_count <= bit_clks_safe - 16'd1;
            tx_state <= TX_START;
            tx_busy  <= 1'b1;
          end
        end
        TX_START: begin
          if (tx_count == 16'd0) begin
            tx_state <= TX_DATA;
            tx_count <= bit_clks_safe - 16'd1;
          end else begin
            tx_count <= tx_count - 16'd1;
          end
        end
        TX_DATA: begin
          if (tx_count == 16'd0) begin
            tx_count <= bit_clks_safe - 16'd1;
            if (tx_bit == 3'd7) begin
              tx_state <= TX_STOP;
            end else begin
              tx_bit   <= tx_bit + 3'd1;
              tx_shift <= {1'b0, tx_shift[7:1]};
            end
          end else begin
            tx_count <= tx_count - 16'd1;
          end
        end
        TX_STOP: begin
          if (tx_count == 16'd0) begin
            tx_state <= TX_IDLE;
            tx_busy  <= 1'b0;
          end else begin
            tx_count <= tx_count - 16'd1;
          end
        end
        default: tx_state <= TX_IDLE;
      endcase
    end
  end

  // Loader, Command, Autonomous 1D/2D/BER Scan, & Logic-Analyzer FSM
  always @(posedge clk or negedge rst_active_n) begin
    if (!rst_active_n) begin
      cmd_state   <= CMD_SYNC;
      body_idx    <= 3'd0;
      resp_idx    <= 3'd0;
      frame_timer <= 16'd0;
      crc_work    <= 8'h00;
      tx_crc      <= 8'h00;
      req_op      <= 8'h00;
      req_id      <= 8'h00;
      req_arg0    <= 8'h00;
      req_arg1    <= 8'h00;
      req_arg2    <= 8'h00;
      req_arg3    <= 8'h00;
      cmd_status  <= ST_OK;
      resp_d0     <= 8'h00;
      resp_d1     <= 8'h00;
      resp_d2     <= 8'h00;
      resp_d3     <= 8'h00;
      for (i = 0; i < 7; i = i + 1) begin
        response[i] <= 8'h00;
      end
      tx_start    <= 1'b0;
      tx_data     <= 8'hFF;
      active_lane <= 1'b0;
      cfg_scan_dual_launch <= 1'b0;
      cfg_la_en         <= 1'b0;
      cfg_lane0_mask    <= 8'hFF;
      cfg_lane1_mask    <= 8'h00;
      cfg_loopback_mask <= 8'h00;
      lane1_scan_param  <= 12'd0;
      prog_we      <= 1'b0;
      prog_clear   <= 1'b0;
      prog_valid_0 <= 1'b0;
      prog_valid_1 <= 1'b0;
      load_active  <= 1'b0;
      prog_addr    <= 6'd0;
      prog_wdata   <= 16'h0000;
      load_len     <= 7'd0;
      load_idx     <= 7'd0;
      exp_crc      <= 8'h00;
      exp_sum      <= 8'h00;
      calc_crc     <= 8'h00;
      calc_sum     <= 8'h00;
      cmd_start_0        <= 1'b0;
      cmd_halt_0         <= 1'b0;
      event_pop_0        <= 1'b0;
      cmd_param_0        <= 12'd0;
      cmd_param2_0       <= 12'd0;
      cfg_sync_mask_0    <= 8'h00;
      cfg_cap_mask_0     <= 8'h00;
      cfg_cap_mode_0     <= 2'd0;
      cfg_cycle_budget_0 <= 16'h0000;
      cfg_rx_lsb_0       <= 1'b0;
      cfg_crc_on_rx_0    <= 1'b0;
      crc_seed_we_0      <= 1'b0;
      cfg_crc_mode_0     <= 2'd0;
      cfg_crc_poly_0     <= 16'h0007;
      tx_fifo_clear_0    <= 1'b0;
      tx_fifo_push_0     <= 1'b0;
      cmd_start_1        <= 1'b0;
      cmd_halt_1         <= 1'b0;
      event_pop_1        <= 1'b0;
      cmd_param_1        <= 12'd0;
      cmd_param2_1       <= 12'd0;
      cfg_sync_mask_1    <= 8'h00;
      cfg_cap_mask_1     <= 8'h00;
      cfg_cap_mode_1     <= 2'd0;
      cfg_cycle_budget_1 <= 16'h0000;
      cfg_rx_lsb_1       <= 1'b0;
      cfg_crc_on_rx_1    <= 1'b0;
      crc_seed_we_1      <= 1'b0;
      cfg_crc_mode_1     <= 2'd0;
      cfg_crc_poly_1     <= 16'h0007;
      tx_fifo_clear_1    <= 1'b0;
      tx_fifo_push_1     <= 1'b0;
      crc_seed_wdata     <= 16'h0000;
      tx_fifo_wdata      <= 8'h00;
      tx_push_rem        <= 2'd0;
      tx_push_b1         <= 8'h00;
      tx_push_b2         <= 8'h00;
      scan_state        <= SCAN_IDLE;
      scan_mode         <= SCAN_MODE_1D;
      scan_active       <= 1'b0;
      scan_done         <= 1'b0;
      scan_pass_mode    <= 1'b0;
      ber_target_lane   <= 1'b0;
      scan_param_start_lsb <= 8'd0;
      scan_param_step   <= 8'd0;
      scan_expected     <= 8'h00;
      scan_num_steps    <= 6'd0;
      scan_idx          <= 7'd0;
      scan_pass_cnt     <= 6'd0;
      scan_fail_cnt     <= 6'd0;
      ber_repeats       <= 8'd0;
      ber_rep_idx       <= 8'd0;
      ber_steps         <= 7'd0;
      ber_y_start_hi    <= 4'd0;
      scan_cur_param    <= 12'd0;
      scan_y_start      <= 12'd0;
      scan_pass_bitmap  <= 32'd0;
      scan2_x_start     <= 12'd0;
      scan2_cur_x       <= 12'd0;
      scan2_x_step      <= 8'd0;
      scan2_nx          <= 5'd0;
      scan2_x_idx       <= 5'd0;
      scan2_total_pass  <= 16'd0;
      scan2_total_fail  <= 16'd0;
      for (i = 0; i < 16; i = i + 1) begin
        scan2_grid[i] <= 32'd0;
      end
      first_fail_valid  <= 1'b0;
      first_fail_idx    <= 6'd0;
      first_fail_param  <= 12'd0;
      first_fail_param2 <= 12'd0;
      first_fail_x_idx  <= 4'd0;
      first_fail_state  <= 2'd0;
      first_fail_stop_reason <= 3'd0;
      first_fail_sample <= 8'h00;
      first_fail_tag    <= 8'h00;
      first_fail_cycles <= 16'h0000;
      first_fail_evcnt  <= 4'd0;
      la_prev     <= 8'hFF;
      la_delta    <= 8'd0;
      la_wptr     <= 6'd0;
      la_overflow <= 1'b0;
    end else begin
      tx_start        <= 1'b0;
      prog_we         <= 1'b0;
      prog_clear      <= 1'b0;
      cmd_start_0     <= 1'b0;
      cmd_halt_0      <= 1'b0;
      event_pop_0     <= 1'b0;
      crc_seed_we_0   <= 1'b0;
      tx_fifo_clear_0 <= 1'b0;
      tx_fifo_push_0  <= 1'b0;
      cmd_start_1     <= 1'b0;
      cmd_halt_1      <= 1'b0;
      event_pop_1     <= 1'b0;
      crc_seed_we_1   <= 1'b0;
      tx_fifo_clear_1 <= 1'b0;
      tx_fifo_push_1  <= 1'b0;

      // Hardware 32-entry logic analyzer aliasing scan2_grid[0:15] during single/dual non-scan runs
      if (la_capture_active) begin
        if ((cmd_start_0 || cmd_start_1) && (eng_state_0 != ENG_RUN) && (eng_state_1 != ENG_RUN)) begin
          for (i = 0; i < 16; i = i + 1) begin
            scan2_grid[i] <= 32'd0;
          end
          la_wptr     <= 6'd0;
          la_overflow <= 1'b0;
          la_delta    <= 8'd0;
          la_prev     <= la_obs;
        end else if ((eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN)) begin
          if (la_edge_hit) begin
            if (la_wptr < 6'd32) begin
              if (la_wptr[0]) begin
                scan2_grid[la_wptr[4:1]][31:16] <= {la_obs, la_delta};
              end else begin
                scan2_grid[la_wptr[4:1]][15:0]  <= {la_obs, la_delta};
              end
              la_wptr <= la_wptr + 6'd1;
            end else begin
              la_overflow <= 1'b1;
            end
            la_delta <= 8'd0;
            la_prev  <= la_obs;
          end else if (la_delta != 8'hFF) begin
            la_delta <= la_delta + 8'd1;
          end
        end
      end

      // Autonomous 1D / 2D / Statistical BER Scan progression
      if (scan_active) begin
        case (scan_state)
          SCAN_LAUNCH: begin
            cmd_param_0  <= scan_cur_param;
            cmd_param2_0 <= (scan_mode == SCAN_MODE_2D) ? scan2_cur_x : 12'd0;
            cmd_start_0  <= 1'b1;
            if (cfg_scan_dual_launch || scan_use_lane1) begin
              cmd_param_1  <= (scan_mode == SCAN_MODE_2D) ? scan2_cur_x : lane1_scan_param;
              cmd_param2_1 <= 12'd0;
              cmd_start_1  <= 1'b1;
            end
            scan_state <= SCAN_ARM;
          end

          SCAN_ARM: begin
            scan_state <= SCAN_WAIT;
          end

          SCAN_WAIT: begin
            if (scan_wait_done) begin
              if (scan_point_pass) begin
                if (scan_mode == SCAN_MODE_2D) begin
                  scan2_grid[scan2_x_idx[3:0]][scan_idx[4:0]] <= 1'b1;
                  scan2_total_pass <= scan2_total_pass + 16'd1;
                end else if (scan_mode == SCAN_MODE_BER) begin
                  case (scan_idx[1:0])
                    2'd0: scan2_grid[scan_idx[5:2]][7:0]   <= scan2_grid[scan_idx[5:2]][7:0]   + 8'd1;
                    2'd1: scan2_grid[scan_idx[5:2]][15:8]  <= scan2_grid[scan_idx[5:2]][15:8]  + 8'd1;
                    2'd2: scan2_grid[scan_idx[5:2]][23:16] <= scan2_grid[scan_idx[5:2]][23:16] + 8'd1;
                    2'd3: scan2_grid[scan_idx[5:2]][31:24] <= scan2_grid[scan_idx[5:2]][31:24] + 8'd1;
                  endcase
                  scan2_total_pass <= scan2_total_pass + 16'd1;
                end else begin
                  scan_pass_cnt                   <= scan_pass_cnt + 6'd1;
                  scan_pass_bitmap[scan_idx[4:0]] <= 1'b1;
                end
              end else begin
                if (scan_mode != SCAN_MODE_1D) begin
                  scan2_total_fail <= scan2_total_fail + 16'd1;
                end else begin
                  scan_fail_cnt <= scan_fail_cnt + 6'd1;
                end
                if (!first_fail_valid) begin
                  first_fail_valid       <= 1'b1;
                  first_fail_idx         <= scan_idx[5:0];
                  first_fail_param       <= scan_cur_param;
                  first_fail_x_idx       <= (scan_mode == SCAN_MODE_2D) ? scan2_x_idx[3:0] : 4'd0;
                  first_fail_param2      <= (scan_mode == SCAN_MODE_2D) ? scan2_cur_x : 12'd0;
                  first_fail_state       <= scan_eval_state;
                  first_fail_stop_reason <= scan_eval_stop;
                  first_fail_sample      <= scan_eval_samp;
                  first_fail_tag         <= scan_eval_tag;
                  first_fail_cycles      <= scan_eval_cyc;
                  first_fail_evcnt       <= scan_eval_evcnt;
                end
              end

              if (scan_mode == SCAN_MODE_BER) begin
                if (ber_rep_idx_next < ber_repeats) begin
                  ber_rep_idx <= ber_rep_idx_next;
                  scan_state  <= SCAN_LAUNCH;
                end else begin
                  ber_rep_idx <= 8'd0;
                  if (scan_idx_next < ber_steps) begin
                    scan_idx       <= scan_idx_next;
                    scan_cur_param <= scan_cur_param + {4'd0, scan_param_step};
                    scan_state     <= SCAN_LAUNCH;
                  end else begin
                    scan_idx    <= scan_idx_next;
                    scan_active <= 1'b0;
                    scan_done   <= 1'b1;
                    scan_mode   <= SCAN_MODE_1D;
                    scan_state  <= SCAN_IDLE;
                  end
                end
              end else if (scan_idx_next < {1'b0, scan_num_steps}) begin
                scan_idx       <= scan_idx_next;
                scan_cur_param <= scan_cur_param + {4'd0, scan_param_step};
                scan_state     <= SCAN_LAUNCH;
              end else if ((scan_mode == SCAN_MODE_2D) && (scan2_x_idx_next < scan2_nx)) begin
                scan_idx       <= 7'd0;
                scan_cur_param <= scan_y_start;
                scan2_x_idx    <= scan2_x_idx_next;
                scan2_cur_x    <= scan2_cur_x + {4'd0, scan2_x_step};
                scan_state     <= SCAN_LAUNCH;
              end else begin
                scan_idx    <= scan_idx_next;
                scan_active <= 1'b0;
                scan_done   <= 1'b1;
                scan_mode   <= SCAN_MODE_1D;
                scan_state  <= SCAN_IDLE;
              end
            end
          end

          default: begin
            scan_active <= 1'b0;
            scan_state  <= SCAN_IDLE;
          end
        endcase
      end

      case (cmd_state)
        CMD_SYNC: begin
          frame_timer <= 16'd0;
          if (rx_byte_valid && (rx_byte == 8'hA5)) begin
            crc_work  <= rx_crc_init;
            body_idx  <= 3'd0;
            cmd_state <= CMD_BODY;
          end
        end

        CMD_BODY: begin
          if (rx_byte_valid) begin
            frame_timer <= 16'd0;
            crc_work    <= rx_crc_next;
            case (body_idx)
              3'd0: req_op   <= rx_byte;
              3'd1: req_id   <= rx_byte;
              3'd2: req_arg0 <= rx_byte;
              3'd3: req_arg1 <= rx_byte;
              3'd4: req_arg2 <= rx_byte;
              3'd5: req_arg3 <= rx_byte;
              default: ;
            endcase
            if (body_idx == 3'd5) begin
              cmd_state <= CMD_CRC;
            end else begin
              body_idx <= body_idx + 3'd1;
            end
          end else if (frame_timer == frame_timeout_lim) begin
            cmd_state   <= CMD_SYNC;
            frame_timer <= 16'd0;
          end else begin
            frame_timer <= frame_timer + 16'd1;
          end
        end

        CMD_CRC: begin
          if (rx_byte_valid) begin
            frame_timer <= 16'd0;
            if (rx_byte != crc_work) begin
              cmd_status <= ST_BAD_CRC;
              resp_d0    <= 8'h00;
              resp_d1    <= 8'h00;
              resp_d2    <= 8'h00;
              resp_d3    <= 8'h00;
              cmd_state  <= CMD_PREP;
            end else begin
              cmd_state <= CMD_EXEC;
            end
          end else if (frame_timer == frame_timeout_lim) begin
            cmd_state   <= CMD_SYNC;
            frame_timer <= 16'd0;
          end else begin
            frame_timer <= frame_timer + 16'd1;
          end
        end

        CMD_EXEC: begin
          resp_d0   <= 8'h00;
          resp_d1   <= 8'h00;
          resp_d2   <= 8'h00;
          resp_d3   <= 8'h00;
          cmd_state <= CMD_PREP;
          case (req_op)
            OP_PING_INFO: begin
              if (req_arg0 == 8'd0) begin
                cmd_status <= ST_OK;
                resp_d0    <= 8'h01;
                resp_d1    <= PROG_DEPTH[7:0];
                resp_d2    <= EVENT_DEPTH[7:0];
                resp_d3    <= {4'hF, prog_valid_0, event_overflow_0, eng_state_0};
              end else if (req_arg0 == 8'd1) begin
                cmd_status <= ST_OK;
                resp_d0    <= 8'h03;
                resp_d1    <= 8'd2;
                resp_d2    <= 8'd8;
                resp_d3    <= {prog_valid_1, eng_state_1, la_overflow, 4'hF};
              end else begin
                cmd_status <= ST_BAD_ARG;
              end
            end

            OP_BEGIN_LOAD: begin
              if ((sel_eng_state == ENG_RUN) || scan_active) begin
                cmd_status <= ST_BAD_STATE;
              end else if ((req_arg0 == 8'd0) || (req_arg0 > PROG_DEPTH[7:0])) begin
                cmd_status <= ST_BAD_ARG;
              end else begin
                cmd_status  <= ST_OK;
                prog_clear  <= 1'b1;
                if (active_lane) prog_valid_1 <= 1'b0;
                else             prog_valid_0 <= 1'b0;
                load_active <= 1'b1;
                load_len    <= req_arg0[6:0];
                load_idx    <= 7'd0;
                exp_crc     <= req_arg1;
                exp_sum     <= req_arg2;
                calc_crc    <= 8'h00;
                calc_sum    <= 8'h00;
                resp_d0     <= req_arg0;
                resp_d1     <= req_arg1;
                resp_d2     <= req_arg2;
              end
            end

            OP_WRITE_WORD: begin
              if ((sel_eng_state == ENG_RUN) || scan_active || !load_active) begin
                cmd_status <= ST_BAD_STATE;
              end else if ((req_arg0 >= PROG_DEPTH[7:0]) || ({1'b0, req_arg0[5:0]} != load_idx)) begin
                cmd_status <= ST_BAD_ARG;
              end else begin
                cmd_status <= ST_OK;
                prog_we    <= 1'b1;
                prog_addr  <= req_arg0[5:0];
                prog_wdata <= {req_arg2, req_arg1};
                calc_crc   <= prog_crc_s2;
                calc_sum   <= calc_sum + req_arg1 + req_arg2;
                load_idx   <= load_idx + 7'd1;
                resp_d0    <= req_arg0;
                resp_d1    <= {1'b0, load_idx + 7'd1};
              end
            end

            OP_COMMIT_LOAD: begin
              if ((sel_eng_state == ENG_RUN) || scan_active || !load_active) begin
                cmd_status <= ST_BAD_STATE;
              end else if ((load_idx != load_len) || (calc_crc != exp_crc) || (calc_sum != exp_sum)) begin
                cmd_status  <= ST_CHECKSUM;
                if (active_lane) prog_valid_1 <= 1'b0;
                else             prog_valid_0 <= 1'b0;
                load_active <= 1'b0;
                resp_d0     <= {1'b0, load_idx};
                resp_d1     <= calc_crc;
                resp_d2     <= calc_sum;
                resp_d3     <= 8'h00;
              end else begin
                cmd_status  <= ST_OK;
                if (active_lane) prog_valid_1 <= 1'b1;
                else             prog_valid_0 <= 1'b1;
                load_active <= 1'b0;
                resp_d0     <= {1'b0, load_idx};
                resp_d1     <= calc_crc;
                resp_d2     <= calc_sum;
                resp_d3     <= 8'h01;
              end
            end

            OP_START: begin
              if (!sel_prog_valid || (sel_eng_state == ENG_RUN) || scan_active) begin
                cmd_status <= ST_BAD_STATE;
              end else begin
                cmd_status <= ST_OK;
                if (active_lane) begin
                  cmd_param_1  <= {req_arg1[3:0], req_arg0};
                  cmd_param2_1 <= {req_arg3[3:0], req_arg2};
                  cmd_start_1  <= 1'b1;
                end else begin
                  cmd_param_0  <= {req_arg1[3:0], req_arg0};
                  cmd_param2_0 <= {req_arg3[3:0], req_arg2};
                  cmd_start_0  <= 1'b1;
                end
                resp_d0 <= req_arg0;
                resp_d1 <= {4'd0, req_arg1[3:0]};
                resp_d2 <= req_arg2;
                resp_d3 <= {4'd0, req_arg3[3:0]};
              end
            end

            OP_HALT: begin
              cmd_status  <= ST_OK;
              load_active <= 1'b0;
              if (scan_active) begin
                cmd_halt_0  <= 1'b1;
                cmd_halt_1  <= 1'b1;
                cmd_start_0 <= 1'b0;
                cmd_start_1 <= 1'b0;
                scan_active <= 1'b0;
                scan_mode   <= SCAN_MODE_1D;
                scan_state  <= SCAN_IDLE;
              end else if (req_arg0[1:0] == 2'd3) begin
                cmd_halt_0 <= 1'b1;
                cmd_halt_1 <= 1'b1;
              end else if (active_lane) begin
                cmd_halt_1 <= 1'b1;
              end else begin
                cmd_halt_0 <= 1'b1;
              end
              resp_d0 <= {1'b0,
                          ((sel_eng_state == ENG_RUN) || scan_active) ? 3'd3 : sel_stop_reason,
                          sel_prog_valid,
                          sel_event_overflow,
                          ENG_HALTED};
              resp_d1 <= {2'd0, sel_pc};
            end

            OP_READ_STATUS: begin
              cmd_status <= ST_OK;
              resp_d0    <= {1'b0, sel_stop_reason, sel_prog_valid, sel_event_overflow, sel_eng_state};
              resp_d1    <= {2'd0, sel_pc};
              resp_d2    <= sel_sample_reg;
              resp_d3    <= {sel_last_sample, 3'd0, sel_event_count};
            end

            OP_POP_EVENT: begin
              cmd_status <= ST_OK;
              resp_d0    <= {4'd0, sel_event_count};
              resp_d1    <= sel_event_head_tag;
              resp_d2    <= sel_event_head_ts[7:0];
              resp_d3    <= sel_event_head_ts[15:8];
              if (sel_event_count != 4'd0) begin
                if (active_lane) event_pop_1 <= 1'b1;
                else             event_pop_0 <= 1'b1;
              end
            end

            OP_READ_CYCLE_CNT: begin
              cmd_status <= ST_OK;
              resp_d0    <= sel_cycle_cnt[7:0];
              resp_d1    <= sel_cycle_cnt[15:8];
              resp_d2    <= sel_sample_reg;
              resp_d3    <= {4'd0, sel_event_count};
            end

            OP_PATCH_WORD: begin
              if ((sel_eng_state == ENG_RUN) || scan_active || !sel_prog_valid) begin
                cmd_status <= ST_BAD_STATE;
              end else if (req_arg0 >= PROG_DEPTH[7:0]) begin
                cmd_status <= ST_BAD_ARG;
              end else begin
                cmd_status <= ST_OK;
                prog_we    <= 1'b1;
                prog_addr  <= req_arg0[5:0];
                prog_wdata <= {req_arg2, req_arg1};
                resp_d0    <= req_arg0;
                resp_d1    <= req_arg1;
                resp_d2    <= req_arg2;
                resp_d3    <= 8'h01;
              end
            end

            OP_CFG_SCAN: begin
              if ((eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN) || scan_active) begin
                cmd_status <= ST_BAD_STATE;
              end else if ((req_arg2[5:0] == 6'd0) || (req_arg2[5:0] > 6'd32)) begin
                cmd_status <= ST_BAD_ARG;
              end else begin
                cmd_status           <= ST_OK;
                scan_param_start_lsb <= req_arg0;
                scan_param_step      <= req_arg1;
                scan_num_steps       <= req_arg2[5:0];
                scan_pass_mode       <= req_arg2[6];
                scan_expected        <= req_arg3;
                scan_done            <= 1'b0;
                resp_d0              <= req_arg0;
                resp_d1              <= req_arg1;
                resp_d2              <= {1'b0, req_arg2[6], req_arg2[5:0]};
                resp_d3              <= req_arg3;
              end
            end

            OP_START_SCAN: begin
              if (!prog_valid_0 || (cfg_scan_dual_launch && !prog_valid_1) ||
                  (eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN) || scan_active || (scan_num_steps == 6'd0)) begin
                cmd_status <= ST_BAD_STATE;
              end else begin
                cmd_status        <= ST_OK;
                scan_state        <= SCAN_LAUNCH;
                scan_active       <= 1'b1;
                scan_mode         <= SCAN_MODE_1D;
                scan2_x_idx       <= 5'd0;
                scan_done         <= 1'b0;
                scan_idx          <= 7'd0;
                scan_pass_cnt     <= 6'd0;
                scan_fail_cnt     <= 6'd0;
                scan_pass_bitmap  <= 32'd0;
                scan_y_start      <= {req_arg0[3:0], scan_param_start_lsb};
                scan_cur_param    <= {req_arg0[3:0], scan_param_start_lsb};
                first_fail_valid  <= 1'b0;
                first_fail_idx    <= 6'd0;
                first_fail_param  <= 12'd0;
                first_fail_param2 <= 12'd0;
                first_fail_x_idx  <= 4'd0;
                first_fail_state  <= 2'd0;
                first_fail_stop_reason <= 3'd0;
                first_fail_sample <= 8'h00;
                first_fail_tag    <= 8'h00;
                first_fail_cycles <= 16'h0000;
                first_fail_evcnt  <= 4'd0;
                resp_d0           <= scan_param_start_lsb;
                resp_d1           <= {4'd0, req_arg0[3:0]};
                resp_d2           <= {2'd0, scan_num_steps};
                resp_d3           <= {scan_pass_mode, 7'd0};
              end
            end

            OP_READ_SCAN_STATUS: begin
              cmd_status <= ST_OK;
              if (req_arg0 == 8'd0) begin
                resp_d0 <= {6'd0, scan_done, scan_active};
                resp_d1 <= {1'b0, scan_idx};
                resp_d2 <= {2'd0, scan_pass_cnt};
                resp_d3 <= {2'd0, scan_fail_cnt};
              end else begin
                resp_d0 <= scan_pass_bitmap[7:0];
                resp_d1 <= scan_pass_bitmap[15:8];
                resp_d2 <= scan_pass_bitmap[23:16];
                resp_d3 <= scan_pass_bitmap[31:24];
              end
            end

            OP_READ_SCAN_FAIL: begin
              cmd_status <= ST_OK;
              if (req_arg0 == 8'd0) begin
                resp_d0 <= {first_fail_valid, 1'b0, first_fail_idx};
                resp_d1 <= first_fail_param[7:0];
                resp_d2 <= {first_fail_state, 2'd0, first_fail_param[11:8]};
                resp_d3 <= first_fail_sample;
              end else if (req_arg0 == 8'd1) begin
                resp_d0 <= first_fail_cycles[7:0];
                resp_d1 <= first_fail_cycles[15:8];
                resp_d2 <= first_fail_tag;
                resp_d3 <= {first_fail_stop_reason, 1'b0, first_fail_evcnt};
              end else begin
                resp_d0 <= {4'd0, first_fail_x_idx};
                resp_d1 <= first_fail_param2[7:0];
                resp_d2 <= {first_fail_stop_reason, 1'b0, first_fail_param2[11:8]};
                resp_d3 <= (scan2_nx != 5'd0) ? {3'd0, scan2_nx} : 8'd0;
              end
            end

            OP_SET_CTRL: begin
              if (req_arg0 == 8'd0) begin
                if ((sel_eng_state == ENG_RUN) || scan_active) begin
                  cmd_status <= ST_BAD_STATE;
                end else begin
                  cmd_status <= ST_OK;
                  if (active_lane) begin
                    cfg_sync_mask_1 <= req_arg1;
                    cfg_cap_mask_1  <= req_arg2;
                    cfg_cap_mode_1  <= req_arg3[1:0];
                  end else begin
                    cfg_sync_mask_0 <= req_arg1;
                    cfg_cap_mask_0  <= req_arg2;
                    cfg_cap_mode_0  <= req_arg3[1:0];
                  end
                  resp_d0 <= req_arg1;
                  resp_d1 <= req_arg2;
                  resp_d2 <= {6'd0, req_arg3[1:0]};
                  resp_d3 <= {5'd0, sel_stop_reason};
                end
              end else if (req_arg0 == 8'd1) begin
                if ((sel_eng_state == ENG_RUN) || scan_active) begin
                  cmd_status <= ST_BAD_STATE;
                end else begin
                  cmd_status <= ST_OK;
                  if (active_lane) cfg_cycle_budget_1 <= {req_arg2, req_arg1};
                  else             cfg_cycle_budget_0 <= {req_arg2, req_arg1};
                  resp_d0 <= req_arg1;
                  resp_d1 <= req_arg2;
                  resp_d2 <= {5'd0, sel_stop_reason};
                end
              end else if (req_arg0 == 8'd2) begin
                cmd_status <= ST_OK;
                resp_d0    <= sel_cfg_sync_mask;
                resp_d1    <= sel_cfg_cap_mask;
                resp_d2    <= {6'd0, sel_cfg_cap_mode};
                resp_d3    <= {5'd0, sel_stop_reason};
              end else if (req_arg0 == 8'd3) begin
                cmd_status <= ST_OK;
                resp_d0    <= sel_cfg_cycle_budget[7:0];
                resp_d1    <= sel_cfg_cycle_budget[15:8];
                resp_d2    <= {5'd0, sel_stop_reason};
              end else begin
                cmd_status <= ST_BAD_ARG;
              end
            end

            OP_CFG_SCAN_2D: begin
              if ((eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN) || scan_active) begin
                cmd_status <= ST_BAD_STATE;
              end else if ((req_arg2[4:0] == 5'd0) || (req_arg2[4:0] > 5'd16)) begin
                cmd_status <= ST_BAD_ARG;
              end else begin
                cmd_status    <= ST_OK;
                scan2_x_start <= {req_arg3[3:0], req_arg0};
                scan2_x_step  <= req_arg1;
                scan2_nx      <= req_arg2[4:0];
                scan_done     <= 1'b0;
                resp_d0       <= req_arg0;
                resp_d1       <= req_arg1;
                resp_d2       <= {3'd0, req_arg2[4:0]};
                resp_d3       <= {4'd0, req_arg3[3:0]};
              end
            end

            OP_START_SCAN_2D: begin
              if (!prog_valid_0 || (cfg_scan_dual_launch && !prog_valid_1) ||
                  (eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN) || scan_active ||
                  (scan_num_steps == 6'd0) || (scan2_nx == 5'd0)) begin
                cmd_status <= ST_BAD_STATE;
              end else begin
                cmd_status <= ST_OK;
                for (i = 0; i < 16; i = i + 1) begin
                  scan2_grid[i] <= 32'd0;
                end
                scan_mode         <= SCAN_MODE_2D;
                scan_state        <= SCAN_LAUNCH;
                scan_active       <= 1'b1;
                scan_done         <= 1'b0;
                scan_idx          <= 7'd0;
                scan_pass_cnt     <= 6'd0;
                scan_fail_cnt     <= 6'd0;
                scan_pass_bitmap  <= 32'd0;
                scan_y_start      <= {req_arg0[3:0], scan_param_start_lsb};
                scan_cur_param    <= {req_arg0[3:0], scan_param_start_lsb};
                scan2_x_idx       <= 5'd0;
                scan2_cur_x       <= scan2_x_start;
                scan2_total_pass  <= 16'd0;
                scan2_total_fail  <= 16'd0;
                first_fail_valid  <= 1'b0;
                first_fail_idx    <= 6'd0;
                first_fail_param  <= 12'd0;
                first_fail_param2 <= 12'd0;
                first_fail_x_idx  <= 4'd0;
                first_fail_state  <= 2'd0;
                first_fail_stop_reason <= 3'd0;
                first_fail_sample <= 8'h00;
                first_fail_tag    <= 8'h00;
                first_fail_cycles <= 16'h0000;
                first_fail_evcnt  <= 4'd0;
                resp_d0           <= scan2_x_start[7:0];
                resp_d1           <= scan_param_start_lsb;
                resp_d2           <= {3'd0, scan2_nx};
                resp_d3           <= {2'd0, scan_num_steps};
              end
            end

            OP_READ_SCAN_2D: begin
              if (req_arg0 == 8'hFF) begin
                cmd_status <= ST_OK;
                resp_d0    <= {6'd0, scan_done, scan_active};
                resp_d1    <= scan2_total_pass[7:0];
                resp_d2    <= scan2_total_pass[15:8];
                resp_d3    <= {scan2_x_idx[3:0], first_fail_x_idx};
              end else if (req_arg0 == 8'hFE) begin
                cmd_status <= ST_OK;
                resp_d0    <= scan2_total_fail[7:0];
                resp_d1    <= scan2_total_fail[15:8];
                resp_d2    <= {3'd0, scan2_nx};
                resp_d3    <= {2'd0, scan_num_steps};
              end else if (req_arg0 < 8'd16) begin
                cmd_status <= ST_OK;
                resp_d0    <= scan2_grid[req_arg0[3:0]][7:0];
                resp_d1    <= scan2_grid[req_arg0[3:0]][15:8];
                resp_d2    <= scan2_grid[req_arg0[3:0]][23:16];
                resp_d3    <= scan2_grid[req_arg0[3:0]][31:24];
              end else begin
                cmd_status <= ST_BAD_ARG;
              end
            end

            OP_SET_LANE_CFG: begin
              if (req_arg0 == 8'd0) begin
                if ((eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN) || scan_active || load_active) begin
                  cmd_status <= ST_BAD_STATE;
                end else begin
                  cmd_status           <= ST_OK;
                  active_lane          <= req_arg1[0];
                  cfg_scan_dual_launch <= req_arg1[1];
                  cfg_la_en            <= req_arg1[2];
                  cfg_lane0_mask       <= req_arg2;
                  cfg_lane1_mask       <= req_arg3;
                  resp_d0              <= {5'd0, req_arg1[2:0]};
                  resp_d1              <= req_arg2;
                  resp_d2              <= req_arg3;
                  resp_d3              <= {2'b00, prog_valid_1, prog_valid_0, eng_state_1, eng_state_0};
                end
              end else if (req_arg0 == 8'd1) begin
                if ((eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN) || scan_active) begin
                  cmd_status <= ST_BAD_STATE;
                end else begin
                  cmd_status        <= ST_OK;
                  cfg_loopback_mask <= req_arg1;
                  lane1_scan_param  <= {req_arg3[3:0], req_arg2};
                  resp_d0           <= req_arg1;
                  resp_d1           <= req_arg2;
                  resp_d2           <= {4'd0, req_arg3[3:0]};
                  resp_d3           <= {6'd0, la_overflow, cfg_la_en};
                end
              end else if (req_arg0 == 8'd2) begin
                cmd_status <= ST_OK;
                resp_d0    <= {5'd0, cfg_la_en, cfg_scan_dual_launch, active_lane};
                resp_d1    <= cfg_lane0_mask;
                resp_d2    <= cfg_lane1_mask;
                resp_d3    <= cfg_loopback_mask;
              end else if (req_arg0 == 8'd3) begin
                cmd_status <= ST_OK;
                resp_d0    <= {la_overflow, cfg_la_en, la_wptr};
                resp_d1    <= lane1_scan_param[7:0];
                resp_d2    <= {4'd0, lane1_scan_param[11:8]};
                resp_d3    <= {2'b00, prog_valid_1, prog_valid_0, eng_state_1, eng_state_0};
              end else begin
                cmd_status <= ST_BAD_ARG;
              end
            end

            OP_START_DUAL: begin
              if (req_arg0[1:0] == 2'b00) begin
                cmd_status <= ST_BAD_ARG;
              end else if (scan_active ||
                           (req_arg0[0] && (!prog_valid_0 || (eng_state_0 == ENG_RUN))) ||
                           (req_arg0[1] && (!prog_valid_1 || (eng_state_1 == ENG_RUN)))) begin
                cmd_status <= ST_BAD_STATE;
              end else begin
                cmd_status <= ST_OK;
                if (req_arg0[0]) begin
                  cmd_start_0  <= 1'b1;
                  cmd_param_0  <= {req_arg2[3:0], req_arg1};
                  cmd_param2_0 <= 12'd0;
                end
                if (req_arg0[1]) begin
                  cmd_start_1  <= 1'b1;
                  cmd_param_1  <= {req_arg2[7:4], req_arg3};
                  cmd_param2_1 <= 12'd0;
                end
                resp_d0 <= {6'd0, req_arg0[1:0]};
                resp_d1 <= req_arg1;
                resp_d2 <= req_arg2;
                resp_d3 <= req_arg3;
              end
            end

            OP_CFG_BER_SCAN: begin
              if ((eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN) || scan_active) begin
                cmd_status <= ST_BAD_STATE;
              end else if ((req_arg0 == 8'd0) || (req_arg1[6:0] == 7'd0) || (req_arg1[6:0] > 7'd64)) begin
                cmd_status <= ST_BAD_ARG;
              end else begin
                cmd_status      <= ST_OK;
                ber_repeats     <= req_arg0;
                ber_steps       <= req_arg1[6:0];
                ber_y_start_hi  <= req_arg2[3:0];
                ber_target_lane <= req_arg2[4];
                scan_done       <= 1'b0;
                resp_d0         <= req_arg0;
                resp_d1         <= {1'b0, req_arg1[6:0]};
                resp_d2         <= {3'd0, req_arg2[4:0]};
                resp_d3         <= scan_expected;
              end
            end

            OP_START_BER_SCAN: begin
              if (!prog_valid_0 || ((cfg_scan_dual_launch || ber_target_lane) && !prog_valid_1) ||
                  (eng_state_0 == ENG_RUN) || (eng_state_1 == ENG_RUN) || scan_active ||
                  (ber_steps == 7'd0) || (ber_repeats == 8'd0)) begin
                cmd_status <= ST_BAD_STATE;
              end else begin
                cmd_status <= ST_OK;
                for (i = 0; i < 16; i = i + 1) begin
                  scan2_grid[i] <= 32'd0;
                end
                scan_mode         <= SCAN_MODE_BER;
                scan_state        <= SCAN_LAUNCH;
                scan_active       <= 1'b1;
                scan_done         <= 1'b0;
                scan_idx          <= 7'd0;
                ber_rep_idx       <= 8'd0;
                scan_pass_cnt     <= 6'd0;
                scan_fail_cnt     <= 6'd0;
                scan_pass_bitmap  <= 32'd0;
                scan_y_start      <= {ber_y_start_hi, scan_param_start_lsb};
                scan_cur_param    <= {ber_y_start_hi, scan_param_start_lsb};
                scan2_total_pass  <= 16'd0;
                scan2_total_fail  <= 16'd0;
                first_fail_valid  <= 1'b0;
                first_fail_idx    <= 6'd0;
                first_fail_param  <= 12'd0;
                first_fail_param2 <= 12'd0;
                first_fail_x_idx  <= 4'd0;
                first_fail_state  <= 2'd0;
                first_fail_stop_reason <= 3'd0;
                first_fail_sample <= 8'h00;
                first_fail_tag    <= 8'h00;
                first_fail_cycles <= 16'h0000;
                first_fail_evcnt  <= 4'd0;
                resp_d0           <= scan_param_start_lsb;
                resp_d1           <= ber_repeats;
                resp_d2           <= {1'b0, ber_steps};
                resp_d3           <= {2'd0, ber_target_lane, scan_pass_mode, ber_y_start_hi};
              end
            end

            OP_TX_FIFO: begin
              if ((sel_eng_state == ENG_RUN) || scan_active) begin
                cmd_status <= ST_BAD_STATE;
              end else if (req_arg0 == 8'd0) begin
                cmd_status <= ST_OK;
                if (active_lane) tx_fifo_clear_1 <= 1'b1;
                else             tx_fifo_clear_0 <= 1'b1;
                resp_d0 <= {4'd0, sel_tx_fifo_count};
                resp_d1 <= 8'd0;
              end else if ((req_arg0 >= 8'd1) && (req_arg0 <= 8'd3)) begin
                cmd_status    <= ST_OK;
                tx_fifo_wdata <= req_arg1;
                if (active_lane) tx_fifo_push_1 <= 1'b1;
                else             tx_fifo_push_0 <= 1'b1;
                resp_d0 <= {4'd0, sel_tx_fifo_count};
                resp_d1 <= {4'd0, fifo_next_clamped};
                if (req_arg0 != 8'd1) begin
                  tx_push_rem <= (req_arg0 == 8'd2) ? 2'd1 : 2'd2;
                  tx_push_b1  <= req_arg2;
                  tx_push_b2  <= req_arg3;
                  cmd_state   <= CMD_FIFO_PUSH;
                end
              end else begin
                cmd_status <= ST_BAD_ARG;
              end
            end

            OP_CFG_CRC_RX: begin
              if (req_arg0 == 8'd0) begin
                if ((sel_eng_state == ENG_RUN) || scan_active) begin
                  cmd_status <= ST_BAD_STATE;
                end else begin
                  cmd_status <= ST_OK;
                  if (active_lane) begin
                    cfg_rx_lsb_1    <= req_arg1[0];
                    cfg_crc_mode_1  <= req_arg1[2:1];
                    cfg_crc_on_rx_1 <= req_arg1[3];
                    cfg_crc_poly_1  <= {req_arg3, req_arg2};
                  end else begin
                    cfg_rx_lsb_0    <= req_arg1[0];
                    cfg_crc_mode_0  <= req_arg1[2:1];
                    cfg_crc_on_rx_0 <= req_arg1[3];
                    cfg_crc_poly_0  <= {req_arg3, req_arg2};
                  end
                  resp_d0 <= {4'd0, req_arg1[3:0]};
                  resp_d1 <= req_arg2;
                  resp_d2 <= req_arg3;
                  resp_d3 <= sel_crc_reg[7:0];
                end
              end else if (req_arg0 == 8'd1) begin
                if ((sel_eng_state == ENG_RUN) || scan_active) begin
                  cmd_status <= ST_BAD_STATE;
                end else begin
                  cmd_status     <= ST_OK;
                  crc_seed_wdata <= {req_arg2, req_arg1};
                  if (active_lane) crc_seed_we_1 <= 1'b1;
                  else             crc_seed_we_0 <= 1'b1;
                  resp_d0 <= req_arg1;
                  resp_d1 <= req_arg2;
                  resp_d2 <= 8'd0;
                  resp_d3 <= 8'd1;
                end
              end else if (req_arg0 == 8'd2) begin
                cmd_status <= ST_OK;
                resp_d0    <= {4'd0, sel_cfg_crc_on_rx, sel_cfg_crc_mode, sel_cfg_rx_lsb};
                resp_d1    <= sel_crc_reg[7:0];
                resp_d2    <= sel_crc_reg[15:8];
                resp_d3    <= {4'd0, sel_tx_fifo_count};
              end else begin
                cmd_status <= ST_BAD_ARG;
              end
            end

            default: begin
              cmd_status <= ST_BAD_OP;
            end
          endcase
        end

        CMD_FIFO_PUSH: begin
          tx_fifo_wdata <= tx_push_b1;
          if (active_lane) tx_fifo_push_1 <= 1'b1;
          else             tx_fifo_push_0 <= 1'b1;
          if (tx_push_rem == 2'd1) begin
            tx_push_rem <= 2'd0;
            cmd_state   <= CMD_PREP;
          end else begin
            tx_push_b1  <= tx_push_b2;
            tx_push_rem <= 2'd1;
          end
        end

        CMD_PREP: begin
          response[0] <= 8'h5A;
          response[1] <= req_id;
          response[2] <= cmd_status;
          response[3] <= resp_d0;
          response[4] <= resp_d1;
          response[5] <= resp_d2;
          response[6] <= resp_d3;
          tx_crc      <= 8'h00;
          resp_idx    <= 3'd0;
          cmd_state   <= CMD_SEND;
        end

        CMD_SEND: begin
          if (!tx_busy) begin
            if (resp_idx == 3'd7) begin
              tx_data <= tx_crc;
            end else begin
              tx_data <= response[resp_idx];
              tx_crc  <= tx_crc_next;
            end
            tx_start  <= 1'b1;
            cmd_state <= CMD_TX_BUSY;
          end
        end

        CMD_TX_BUSY: begin
          if (tx_busy) begin
            cmd_state <= CMD_TX_DONE;
          end
        end

        CMD_TX_DONE: begin
          if (!tx_busy) begin
            if (resp_idx == 3'd7) begin
              cmd_state <= CMD_SYNC;
            end else begin
              resp_idx  <= resp_idx + 3'd1;
              cmd_state <= CMD_SEND;
            end
          end
        end

        default: cmd_state <= CMD_SYNC;
      endcase
    end
  end

  assign uo_out[0]   = (tx_state == TX_START) ? 1'b0 : (tx_state == TX_DATA) ? tx_shift[0] : 1'b1;
  assign uo_out[1]   = trial_active_0 | trial_active_1;
  assign uo_out[2]   = prog_valid_0;
  assign uo_out[4:3] = eng_state_0;
  assign uo_out[5]   = event_overflow_0;
  assign uo_out[6]   = scan_active;
  assign uo_out[7]   = scan_done;

  wire _unused = &{ui_in[7:5], 1'b0};

endmodule
`default_nettype wire
