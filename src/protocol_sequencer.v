/* SPDX-License-Identifier: Apache-2.0 */
`ifndef __librelane__
`timescale 1ns/1ps
`endif
`default_nettype none

// Deterministic single-issue programmable protocol sequencer (v3.0).
// Owns a 64x16 instruction store, 8-bit pin outputs/enables, sample/loop state,
// 8-byte replayable TX payload FIFO, hardware CRC/parity/LFSR engine,
// inter-lane mailbox/trigger handshake, and an 8-entry timestamped event FIFO.
module protocol_sequencer #(
    parameter integer PROG_DEPTH    = 64,
    parameter integer ADDR_W        = 6,
    parameter integer EVENT_DEPTH   = 8,
    parameter integer EVENT_PTR_W   = 3,
    parameter integer TX_FIFO_DEPTH = 8,
    parameter integer TX_FIFO_PTR_W = 3
) (
    input  wire                   clk,
    input  wire                   rst_n,

    // Program store write port (ignored while ENG_RUN)
    input  wire                   prog_we,
    input  wire [ADDR_W-1:0]      prog_addr,
    input  wire [15:0]            prog_wdata,
    input  wire                   prog_valid,
    input  wire                   prog_clear,

    // Execution control
    input  wire                   cmd_start,
    input  wire [11:0]            cmd_param,
    input  wire [11:0]            cmd_param2,
    input  wire                   cmd_halt,

    // Runtime robustness, budget, passive observation, RX order, and CRC/LFSR controls
    input  wire [7:0]             cfg_sync_mask,
    input  wire [15:0]            cfg_cycle_budget,
    input  wire [7:0]             cfg_cap_mask,
    input  wire [1:0]             cfg_cap_mode,
    input  wire                   cfg_rx_lsb,
    input  wire [1:0]             cfg_crc_mode,
    input  wire                   cfg_crc_on_rx,
    input  wire [15:0]            cfg_crc_poly,
    input  wire                   crc_seed_we,
    input  wire [15:0]            crc_seed_wdata,

    // Replayable TX payload FIFO write port (ignored while ENG_RUN)
    input  wire                   tx_fifo_clear,
    input  wire                   tx_fifo_push,
    input  wire [7:0]             tx_fifo_wdata,

    // Inter-lane mailbox & trigger inputs and external hardware trigger
    input  wire [7:0]             peer_mbox_data,
    input  wire                   peer_mbox_valid,
    input  wire                   mbox_tx_pop_in,
    input  wire                   peer_trig_in,
    input  wire                   ext_trig_in,

    // Event FIFO readback port
    input  wire                   event_pop,
    output wire [EVENT_PTR_W:0]   event_count_o,
    output reg                    event_overflow_o,
    output wire [7:0]             event_head_tag_o,
    output wire [15:0]            event_head_ts_o,

    // Status readback
    output reg  [1:0]             eng_state_o,
    output reg  [ADDR_W-1:0]      pc_o,
    output reg                    last_sample_o,
    output reg  [7:0]             sample_reg_o,
    output reg  [15:0]            cycle_cnt_o,
    output reg  [7:0]             last_mark_tag_o,
    output reg  [2:0]             stop_reason_o,
    output reg  [15:0]            crc_reg_o,
    output wire [TX_FIFO_PTR_W:0] tx_fifo_count_o,

    // Inter-lane mailbox & trigger outputs
    output reg  [7:0]             mbox_tx_data_o,
    output reg                    mbox_tx_valid_o,
    output reg                    peer_mbox_pop_o,
    output reg                    trig_out_o,

    // Protocol I/O pins
    input  wire [7:0]             uio_in,
    output reg  [7:0]             uio_out_o,
    output reg  [7:0]             uio_oe_o,
    output wire                   trial_active_o
);

  localparam [1:0] ENG_IDLE   = 2'd0,
                   ENG_RUN    = 2'd1,
                   ENG_HALTED = 2'd2,
                   ENG_FAULT  = 2'd3;

  localparam [2:0] STOP_NONE        = 3'd0,
                   STOP_HALT_INSN   = 3'd1,
                   STOP_ILLEGAL_OP  = 3'd2,
                   STOP_CMD_HALT    = 3'd3,
                   STOP_CYCLE_LIMIT = 3'd4;

  localparam [2:0] WAIT_NONE  = 3'd0,
                   WAIT_EDGE  = 3'd1,
                   WAIT_GUARD = 3'd2,
                   WAIT_PEER  = 3'd3,
                   WAIT_EXT   = 3'd4;

  localparam [3:0] OP_NOP        = 4'h0,
                   OP_OUT        = 4'h1,
                   OP_OE         = 4'h2,
                   OP_WAIT       = 4'h3,
                   OP_SAMPLE     = 4'h4,
                   OP_JZ         = 4'h5,
                   OP_JMP        = 4'h6,
                   OP_LOOP       = 4'h7,
                   OP_SETCOUNT   = 4'h8,
                   OP_MARK       = 4'h9,
                   OP_HALT       = 4'hA,
                   OP_OUT_SAMPLE = 4'hB,
                   OP_WAIT_PARAM = 4'hC,
                   OP_WAIT_EDGE  = 4'hD,
                   OP_TX         = 4'hE;

  reg [15:0] imem [0:PROG_DEPTH-1];
  reg [11:0] wait_cnt;
  reg [2:0]  wait_mode;
  reg        wait_edge_pol, wait_guard_pol;
  reg [2:0]  wait_edge_pin, wait_guard_pin;
  reg [11:0] run_param, run_param2;
  reg [7:0]  loop_cnt0, loop_cnt1;
  reg [7:0]  tx_reg;
  reg        tx_lsb_first;
  reg        tx_od;
  reg [7:0]  sync_d1, sync_d2;
  reg [7:0]  cap_prev;
  reg        peer_trig_pending;

  reg [7:0]                tx_fifo_mem [0:TX_FIFO_DEPTH-1];
  reg [TX_FIFO_PTR_W:0]    tx_fifo_len;
  reg [TX_FIFO_PTR_W:0]    tx_fifo_rptr;
  reg [15:0]               crc_seed_val;

  reg [7:0] ev_tag [0:EVENT_DEPTH-1];
  reg [15:0] ev_ts [0:EVENT_DEPTH-1];
  reg [EVENT_PTR_W-1:0] ev_wptr, ev_rptr;
  reg [EVENT_PTR_W:0]   ev_count;

  integer idx;

  wire [15:0] ir          = imem[pc_o];
  wire [3:0]  op          = ir[15:12];
  wire [11:0] imm         = ir[11:0];
  wire        ctr_sel     = imm[8];
  wire [7:0]  cur_cnt     = ctr_sel ? loop_cnt1 : loop_cnt0;
  wire [7:0]  uio_eff     = (sync_d2 & cfg_sync_mask) | (uio_in & ~cfg_sync_mask);
  wire        samp_bit_s  = uio_eff[imm[2:0]];
  wire        samp_bit_os = uio_eff[imm[10:8]];
  wire [11:0] selected_param = imm[8] ? run_param2 : run_param;
  wire [12:0] param_sum     = {1'b0, selected_param} + {5'd0, imm[7:0]};
  wire [11:0] param_sat     = param_sum[12] ? 12'hFFF : param_sum[11:0];
  wire [11:0] edge_wait_lim = (imm[7:0] == 8'd0) ? run_param : {4'd0, imm[7:0]};
  wire        edge_now_hit  = (uio_eff[imm[10:8]] == imm[11]);
  wire        edge_wait_hit = (uio_eff[wait_edge_pin] == wait_edge_pol);
  wire        guard_now_ok  = (uio_eff[imm[6:4]] == imm[7]);
  wire        edge_now_gd   = (uio_eff[imm[2:0]] == imm[3]);
  wire        guard_wait_ok = (uio_eff[wait_guard_pin] == wait_guard_pol);

  wire        tx_cur_bit    = tx_lsb_first ? tx_reg[0] : tx_reg[7];
  wire [2:0]  tx_pin_sel    = imm[2:0];
  wire [2:0]  tx_rx_sel     = imm[5:3];
  wire [2:0]  tx_clk_sel    = imm[8:6];
  wire        tx_clk_val    = imm[9];
  wire        tx_do_shift   = imm[10];
  wire        tx_samp_bit   = uio_eff[tx_rx_sel];
  wire [7:0]  tx_pin_mask   = (8'h01 << tx_pin_sel);
  wire [7:0]  tx_clk_mask   = (8'h01 << tx_clk_sel);
  wire [7:0]  tx_out_step1   = tx_cur_bit ? (uio_out_o | tx_pin_mask) : (uio_out_o & ~tx_pin_mask);
  wire [7:0]  tx_out_next    = (tx_clk_sel != tx_pin_sel)
                             ? (tx_clk_val ? (tx_out_step1 | tx_clk_mask) : (tx_out_step1 & ~tx_clk_mask))
                             : tx_out_step1;
  wire [7:0]  tx_od_clr_mask = tx_pin_mask | ((tx_clk_sel != tx_pin_sel) ? tx_clk_mask : 8'h00);
  wire [7:0]  tx_oe_step1    = (!tx_cur_bit) ? (uio_oe_o | tx_pin_mask) : (uio_oe_o & ~tx_pin_mask);
  wire [7:0]  tx_oe_next     = (tx_clk_sel != tx_pin_sel)
                             ? ((!tx_clk_val) ? (tx_oe_step1 | tx_clk_mask) : (tx_oe_step1 & ~tx_clk_mask))
                             : tx_oe_step1;

  wire [15:0] lfsr_next = (crc_reg_o == 16'd0)
                        ? 16'hACE1
                        : (crc_reg_o[0] ? ((crc_reg_o >> 1) ^ 16'hB400) : (crc_reg_o >> 1));
  wire [6:0]  lfsr_mask7     = 7'd127 >> (3'd7 - imm[2:0]);
  wire [6:0]  lfsr_jit_val   = crc_reg_o[6:0] & lfsr_mask7;
  wire [12:0] lfsr_wait_sum  = {1'b0, run_param} + {6'd0, lfsr_jit_val};
  wire [11:0] lfsr_wait_sat  = lfsr_wait_sum[12] ? 12'hFFF : lfsr_wait_sum[11:0];

  wire [TX_FIFO_PTR_W:0] tx_fifo_depth_max = TX_FIFO_DEPTH[TX_FIFO_PTR_W:0];
  wire                   tx_fifo_avail     = (tx_fifo_rptr < tx_fifo_len);
  wire                   peer_mbox_avail   = peer_mbox_valid && !peer_mbox_pop_o;
  wire                   peer_trig_hit     = peer_trig_in || peer_trig_pending;

  wire [EVENT_PTR_W:0] ev_depth_max = EVENT_DEPTH[EVENT_PTR_W:0];
  wire                 budget_hit   = (eng_state_o == ENG_RUN) && (cfg_cycle_budget != 16'd0) && (cycle_cnt_o >= cfg_cycle_budget);
  wire                 active_step  = (eng_state_o == ENG_RUN) && !cmd_halt && !budget_hit;
  wire [7:0]           cap_diff     = (uio_eff ^ cap_prev) & cfg_cap_mask;
  wire [7:0]           cap_rise     = cfg_cap_mode[0] ? (cap_diff & uio_eff)  : 8'h00;
  wire [7:0]           cap_fall     = cfg_cap_mode[1] ? (cap_diff & ~uio_eff) : 8'h00;
  wire                 do_cap       = active_step && (cfg_cap_mode != 2'b00) && ((cap_rise | cap_fall) != 8'h00);
  wire                 do_pop       = event_pop && (ev_count != 0);
  wire                 do_mark      = active_step && (wait_cnt == 12'd0) && (op == OP_MARK);
  wire                 do_ev        = do_mark || do_cap;
  wire [7:0]           mark_payload = imm[8] ? sample_reg_o : imm[7:0];
  wire [7:0]           ev_payload   = do_mark ? mark_payload : uio_eff;
  wire                 do_push      = do_ev && ((ev_count < ev_depth_max) || do_pop);

  wire                 exec_now     = active_step && (wait_cnt == 12'd0);
  wire                 crc_tx_hit   = exec_now && (op == OP_TX) && imm[11] && tx_do_shift;
  wire                 crc_rx_s     = exec_now && (op == OP_SAMPLE) && !imm[11];
  wire                 crc_rx_os    = exec_now && (op == OP_OUT_SAMPLE) && !imm[11];
  wire                 crc_rx_tx    = crc_tx_hit && (tx_rx_sel != tx_pin_sel);
  wire                 crc_step_en  = (cfg_crc_mode != 2'd0) &&
                                      (cfg_crc_on_rx ? (crc_rx_s || crc_rx_os || crc_rx_tx) : crc_tx_hit);
  wire                 crc_in_bit   = cfg_crc_on_rx
                                      ? ((op == OP_SAMPLE) ? samp_bit_s : (op == OP_OUT_SAMPLE) ? samp_bit_os : tx_samp_bit)
                                      : tx_cur_bit;
  wire                 crc8_fb      = crc_reg_o[7] ^ crc_in_bit;
  wire [7:0]           crc8_next    = crc8_fb ? ({crc_reg_o[6:0], 1'b0} ^ cfg_crc_poly[7:0]) : {crc_reg_o[6:0], 1'b0};
  wire                 crc16_fb     = crc_reg_o[15] ^ crc_in_bit;
  wire [15:0]          crc16_next   = crc16_fb ? ({crc_reg_o[14:0], 1'b0} ^ cfg_crc_poly) : {crc_reg_o[14:0], 1'b0};

  assign event_count_o    = ev_count;
  assign event_head_tag_o = (ev_count != 0) ? ev_tag[ev_rptr] : 8'h00;
  assign event_head_ts_o  = (ev_count != 0) ? ev_ts[ev_rptr]  : 16'h0000;
  assign tx_fifo_count_o  = (eng_state_o == ENG_RUN) ? (tx_fifo_len - tx_fifo_rptr) : tx_fifo_len;
  assign trial_active_o   = (eng_state_o == ENG_RUN);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (idx = 0; idx < PROG_DEPTH; idx = idx + 1) begin
        imem[idx] <= 16'h0000;
      end
      for (idx = 0; idx < EVENT_DEPTH; idx = idx + 1) begin
        ev_tag[idx] <= 8'h00;
        ev_ts[idx]  <= 16'h0000;
      end
      for (idx = 0; idx < TX_FIFO_DEPTH; idx = idx + 1) begin
        tx_fifo_mem[idx] <= 8'h00;
      end
      eng_state_o       <= ENG_IDLE;
      pc_o              <= {ADDR_W{1'b0}};
      last_sample_o     <= 1'b0;
      sample_reg_o      <= 8'h00;
      cycle_cnt_o       <= 16'h0000;
      last_mark_tag_o   <= 8'h00;
      stop_reason_o     <= STOP_NONE;
      wait_cnt          <= 12'd0;
      wait_mode         <= WAIT_NONE;
      wait_edge_pol     <= 1'b0;
      wait_guard_pol    <= 1'b0;
      wait_edge_pin     <= 3'd0;
      wait_guard_pin    <= 3'd0;
      run_param         <= 12'd0;
      run_param2        <= 12'd0;
      loop_cnt0         <= 8'd0;
      loop_cnt1         <= 8'd0;
      tx_reg            <= 8'h00;
      tx_lsb_first      <= 1'b0;
      tx_od             <= 1'b0;
      tx_fifo_len       <= {(TX_FIFO_PTR_W+1){1'b0}};
      tx_fifo_rptr      <= {(TX_FIFO_PTR_W+1){1'b0}};
      crc_seed_val      <= 16'h0000;
      crc_reg_o         <= 16'h0000;
      sync_d1           <= 8'h00;
      sync_d2           <= 8'h00;
      cap_prev          <= 8'h00;
      peer_trig_pending <= 1'b0;
      mbox_tx_data_o    <= 8'h00;
      mbox_tx_valid_o   <= 1'b0;
      peer_mbox_pop_o   <= 1'b0;
      trig_out_o        <= 1'b0;
      ev_wptr           <= {EVENT_PTR_W{1'b0}};
      ev_rptr           <= {EVENT_PTR_W{1'b0}};
      ev_count          <= {(EVENT_PTR_W+1){1'b0}};
      event_overflow_o  <= 1'b0;
      uio_out_o         <= 8'h00;
      uio_oe_o          <= 8'h00;
    end else begin
      sync_d1         <= uio_in;
      sync_d2         <= sync_d1;
      peer_mbox_pop_o <= 1'b0;
      trig_out_o      <= 1'b0;

      if (peer_trig_in) begin
        peer_trig_pending <= 1'b1;
      end
      if (mbox_tx_pop_in) begin
        mbox_tx_valid_o <= 1'b0;
      end

      // Clear or write configuration/memory ports only when not executing.
      if (eng_state_o != ENG_RUN) begin
        if (prog_clear) begin
          for (idx = 0; idx < PROG_DEPTH; idx = idx + 1) begin
            imem[idx] <= 16'h0000;
          end
        end else if (prog_we) begin
          imem[prog_addr] <= prog_wdata;
        end

        if (tx_fifo_clear) begin
          tx_fifo_len  <= {(TX_FIFO_PTR_W+1){1'b0}};
          tx_fifo_rptr <= {(TX_FIFO_PTR_W+1){1'b0}};
        end else if (tx_fifo_push && (tx_fifo_len < tx_fifo_depth_max)) begin
          tx_fifo_mem[tx_fifo_len[TX_FIFO_PTR_W-1:0]] <= tx_fifo_wdata;
          tx_fifo_len                                 <= tx_fifo_len + {{TX_FIFO_PTR_W{1'b0}}, 1'b1};
        end

        if (crc_seed_we) begin
          crc_seed_val <= crc_seed_wdata;
          crc_reg_o    <= crc_seed_wdata;
        end
      end

      // Event FIFO pointer and count update (explicit MARK or hardware edge capture).
      if (do_mark) begin
        last_mark_tag_o <= mark_payload;
      end
      if (do_push) begin
        ev_tag[ev_wptr] <= ev_payload;
        ev_ts[ev_wptr]  <= cycle_cnt_o;
        ev_wptr         <= ev_wptr + {{(EVENT_PTR_W-1){1'b0}}, 1'b1};
      end else if (do_ev) begin
        event_overflow_o <= 1'b1;
      end

      if (do_pop) begin
        ev_rptr <= ev_rptr + {{(EVENT_PTR_W-1){1'b0}}, 1'b1};
      end

      if (do_push && !do_pop) begin
        ev_count <= ev_count + {{EVENT_PTR_W{1'b0}}, 1'b1};
      end else if (!do_push && do_pop) begin
        ev_count <= ev_count - {{EVENT_PTR_W{1'b0}}, 1'b1};
      end

      // Hardware CRC/parity auto-step during active RX/TX bit shifts
      if (crc_step_en) begin
        case (cfg_crc_mode)
          2'd1: crc_reg_o <= {8'h00, crc8_next};
          2'd2: crc_reg_o <= crc16_next;
          2'd3: crc_reg_o <= {15'd0, crc_reg_o[0] ^ crc_in_bit};
          default: ;
        endcase
      end

      // Execution control & instruction step.
      if (cmd_halt) begin
        eng_state_o <= ENG_HALTED;
        wait_cnt    <= 12'd0;
        wait_mode   <= WAIT_NONE;
        uio_oe_o    <= 8'h00;
        if (eng_state_o == ENG_RUN) begin
          stop_reason_o <= STOP_CMD_HALT;
        end
      end else if (eng_state_o != ENG_RUN) begin
        if (cmd_start && prog_valid) begin
          eng_state_o       <= ENG_RUN;
          pc_o              <= {ADDR_W{1'b0}};
          last_sample_o     <= 1'b0;
          sample_reg_o      <= 8'h00;
          cycle_cnt_o       <= 16'h0000;
          last_mark_tag_o   <= 8'h00;
          stop_reason_o     <= STOP_NONE;
          wait_cnt          <= 12'd0;
          wait_mode         <= WAIT_NONE;
          run_param         <= cmd_param;
          run_param2        <= cmd_param2;
          loop_cnt0         <= 8'd0;
          loop_cnt1         <= 8'd0;
          tx_reg            <= 8'h00;
          tx_lsb_first      <= 1'b0;
          tx_od             <= 1'b0;
          tx_fifo_rptr      <= {(TX_FIFO_PTR_W+1){1'b0}};
          if (cfg_crc_mode != 2'd0) begin
            crc_reg_o       <= crc_seed_val;
          end
          sync_d1           <= uio_in;
          sync_d2           <= uio_in;
          cap_prev          <= uio_in;
          peer_trig_pending <= 1'b0;
          mbox_tx_valid_o   <= 1'b0;
          ev_wptr           <= {EVENT_PTR_W{1'b0}};
          ev_rptr           <= {EVENT_PTR_W{1'b0}};
          ev_count          <= {(EVENT_PTR_W+1){1'b0}};
          event_overflow_o  <= 1'b0;
        end
      end else if (budget_hit) begin
        eng_state_o   <= ENG_FAULT;
        wait_cnt      <= 12'd0;
        wait_mode     <= WAIT_NONE;
        uio_oe_o      <= 8'h00;
        stop_reason_o <= STOP_CYCLE_LIMIT;
      end else begin
        // ENG_RUN
        if (!do_mark) begin
          cap_prev <= uio_eff;
        end
        cycle_cnt_o <= cycle_cnt_o + 16'd1;

        if (wait_cnt != 12'd0) begin
          case (wait_mode)
            WAIT_EDGE: begin
              if (edge_wait_hit) begin
                wait_mode     <= WAIT_NONE;
                wait_cnt      <= 12'd0;
                last_sample_o <= 1'b1;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else if (wait_cnt == 12'd1) begin
                wait_mode     <= WAIT_NONE;
                wait_cnt      <= 12'd0;
                last_sample_o <= 1'b0;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else begin
                wait_cnt <= wait_cnt - 12'd1;
              end
            end
            WAIT_GUARD: begin
              if (!guard_wait_ok) begin
                wait_mode     <= WAIT_NONE;
                wait_cnt      <= 12'd0;
                last_sample_o <= 1'b0;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else if (edge_wait_hit) begin
                wait_mode     <= WAIT_NONE;
                wait_cnt      <= 12'd0;
                last_sample_o <= 1'b1;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else if (wait_cnt == 12'd1) begin
                wait_mode     <= WAIT_NONE;
                wait_cnt      <= 12'd0;
                last_sample_o <= 1'b0;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else begin
                wait_cnt <= wait_cnt - 12'd1;
              end
            end
            WAIT_PEER: begin
              if (peer_trig_hit) begin
                wait_mode         <= WAIT_NONE;
                wait_cnt          <= 12'd0;
                last_sample_o     <= 1'b1;
                peer_trig_pending <= 1'b0;
                pc_o              <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else if (wait_cnt == 12'd1) begin
                wait_mode     <= WAIT_NONE;
                wait_cnt      <= 12'd0;
                last_sample_o <= 1'b0;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else begin
                wait_cnt <= wait_cnt - 12'd1;
              end
            end
            WAIT_EXT: begin
              if (ext_trig_in) begin
                wait_mode     <= WAIT_NONE;
                wait_cnt      <= 12'd0;
                last_sample_o <= 1'b1;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else if (wait_cnt == 12'd1) begin
                wait_mode     <= WAIT_NONE;
                wait_cnt      <= 12'd0;
                last_sample_o <= 1'b0;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else begin
                wait_cnt <= wait_cnt - 12'd1;
              end
            end
            default: begin
              wait_cnt <= wait_cnt - 12'd1;
              if (wait_cnt == 12'd1) begin
                pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end
            end
          endcase
        end else begin
          case (op)
            OP_NOP: begin
              pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
            end
            OP_OUT: begin
              uio_out_o <= imm[7:0];
              pc_o      <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
            end
            OP_OE: begin
              uio_oe_o <= imm[7:0];
              pc_o     <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
            end
            OP_WAIT: begin
              if (imm == 12'd0) begin
                pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else begin
                wait_mode <= WAIT_NONE;
                wait_cnt  <= imm;
              end
            end
            OP_SAMPLE: begin
              last_sample_o <= samp_bit_s;
              if (!imm[11]) begin
                sample_reg_o <= cfg_rx_lsb ? {samp_bit_s, sample_reg_o[7:1]} : {sample_reg_o[6:0], samp_bit_s};
              end
              pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
            end
            OP_JZ: begin
              pc_o <= (last_sample_o == 1'b0) ? imm[ADDR_W-1:0]
                                              : (pc_o + {{(ADDR_W-1){1'b0}}, 1'b1});
            end
            OP_JMP: begin
              pc_o <= imm[ADDR_W-1:0];
            end
            OP_LOOP: begin
              if (cur_cnt > 8'd1) begin
                if (ctr_sel) loop_cnt1 <= loop_cnt1 - 8'd1;
                else         loop_cnt0 <= loop_cnt0 - 8'd1;
                pc_o <= imm[ADDR_W-1:0];
              end else begin
                if (ctr_sel) loop_cnt1 <= 8'd0;
                else         loop_cnt0 <= 8'd0;
                pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end
            end
            OP_SETCOUNT: begin
              if (ctr_sel) loop_cnt1 <= imm[7:0];
              else         loop_cnt0 <= imm[7:0];
              pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
            end
            OP_MARK: begin
              pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
            end
            OP_HALT: begin
              eng_state_o   <= ENG_HALTED;
              stop_reason_o <= STOP_HALT_INSN;
              if (!imm[0]) begin
                uio_oe_o <= 8'h00;
              end
            end
            OP_OUT_SAMPLE: begin
              uio_out_o     <= imm[7:0];
              last_sample_o <= samp_bit_os;
              if (!imm[11]) begin
                sample_reg_o <= cfg_rx_lsb ? {samp_bit_os, sample_reg_o[7:1]} : {sample_reg_o[6:0], samp_bit_os};
              end
              pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
            end
            OP_WAIT_PARAM: begin
              if (param_sat == 12'd0) begin
                pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else begin
                wait_mode <= WAIT_NONE;
                wait_cnt  <= param_sat;
              end
            end
            OP_WAIT_EDGE: begin
              if (edge_now_hit) begin
                last_sample_o <= 1'b1;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else if (edge_wait_lim == 12'd0) begin
                last_sample_o <= 1'b0;
                pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else begin
                wait_mode     <= WAIT_EDGE;
                wait_edge_pol <= imm[11];
                wait_edge_pin <= imm[10:8];
                wait_cnt      <= edge_wait_lim;
              end
            end
            OP_TX: begin
              if (imm[11]) begin
                // SHIFT_TX: 0xE800..0xEFFF
                if (tx_od) begin
                  uio_out_o <= uio_out_o & ~tx_od_clr_mask;
                  uio_oe_o  <= tx_oe_next;
                end else begin
                  uio_out_o <= tx_out_next;
                end
                if (tx_do_shift) begin
                  tx_reg <= tx_lsb_first ? {1'b0, tx_reg[7:1]} : {tx_reg[6:0], 1'b0};
                  if (tx_rx_sel != tx_pin_sel) begin
                    last_sample_o <= tx_samp_bit;
                    sample_reg_o  <= cfg_rx_lsb ? {tx_samp_bit, sample_reg_o[7:1]} : {sample_reg_o[6:0], tx_samp_bit};
                  end
                end
                pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
              end else begin
                case (imm[10:8])
                  3'd0, 3'd1: begin
                    // LD_TX (0xE000..0xE1FF)
                    tx_reg       <= imm[7:0];
                    tx_lsb_first <= imm[8];
                    tx_od        <= 1'b0;
                    pc_o         <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                  end
                  3'd2, 3'd3: begin
                    // LD_TX_OD (0xE200..0xE3FF)
                    tx_reg       <= imm[7:0];
                    tx_lsb_first <= imm[8];
                    tx_od        <= 1'b1;
                    pc_o         <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                  end
                  3'd5: begin
                    // CMP_EQ imm8 (0xE500..0xE5FF)
                    last_sample_o <= (sample_reg_o == imm[7:0]);
                    pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                  end
                  3'd7: begin
                    // WAIT_EDGE_GUARD (0xE700..0xE7FF)
                    if (!guard_now_ok) begin
                      last_sample_o <= 1'b0;
                      pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                    end else if (edge_now_gd) begin
                      last_sample_o <= 1'b1;
                      pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                    end else if (run_param == 12'd0) begin
                      last_sample_o <= 1'b0;
                      pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                    end else begin
                      wait_mode      <= WAIT_GUARD;
                      wait_guard_pol <= imm[7];
                      wait_guard_pin <= imm[6:4];
                      wait_edge_pol  <= imm[3];
                      wait_edge_pin  <= imm[2:0];
                      wait_cnt       <= run_param;
                    end
                  end
                  3'd6: begin
                    // EXT_SYS (0xE600..0xE6FF)
                    case (imm[7:0])
                      8'h00, 8'h01, 8'h02, 8'h03: begin
                        // LD_TX_FIFO
                        tx_lsb_first <= imm[0];
                        tx_od        <= imm[1];
                        if (tx_fifo_avail) begin
                          tx_reg        <= tx_fifo_mem[tx_fifo_rptr[TX_FIFO_PTR_W-1:0]];
                          tx_fifo_rptr  <= tx_fifo_rptr + {{TX_FIFO_PTR_W{1'b0}}, 1'b1};
                          last_sample_o <= 1'b1;
                        end else begin
                          tx_reg        <= 8'h00;
                          last_sample_o <= 1'b0;
                        end
                        pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h10: begin
                        crc_reg_o <= 16'h0000;
                        pc_o      <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h11: begin
                        crc_reg_o <= 16'hFFFF;
                        pc_o      <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h12: begin
                        tx_reg       <= crc_reg_o[7:0];
                        tx_lsb_first <= 1'b0;
                        tx_od        <= 1'b0;
                        pc_o         <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h13: begin
                        tx_reg       <= crc_reg_o[7:0];
                        tx_lsb_first <= 1'b0;
                        tx_od        <= 1'b1;
                        pc_o         <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h14: begin
                        tx_reg       <= crc_reg_o[15:8];
                        tx_lsb_first <= 1'b0;
                        tx_od        <= 1'b0;
                        pc_o         <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h15: begin
                        last_sample_o <= (crc_reg_o[7:0] == sample_reg_o);
                        pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h16: begin
                        crc_reg_o     <= lfsr_next;
                        last_sample_o <= crc_reg_o[0];
                        pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h17: begin
                        tx_reg       <= crc_reg_o[7:0];
                        tx_lsb_first <= 1'b1;
                        tx_od        <= 1'b0;
                        pc_o         <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h18, 8'h19, 8'h1A, 8'h1B, 8'h1C, 8'h1D, 8'h1E, 8'h1F: begin
                        // WAIT_LFSR mask_bits=imm[2:0]
                        crc_reg_o <= lfsr_next;
                        if (lfsr_wait_sat == 12'd0) begin
                          pc_o <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                        end else begin
                          wait_mode <= WAIT_NONE;
                          wait_cnt  <= lfsr_wait_sat;
                        end
                      end
                      8'h20: begin
                        // MBOX_SEND_SAMPLE
                        mbox_tx_data_o  <= sample_reg_o;
                        mbox_tx_valid_o <= 1'b1;
                        trig_out_o      <= 1'b1;
                        pc_o            <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h21: begin
                        // MBOX_SEND_TX
                        mbox_tx_data_o  <= tx_reg;
                        mbox_tx_valid_o <= 1'b1;
                        trig_out_o      <= 1'b1;
                        pc_o            <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h22: begin
                        // MBOX_PEEK
                        last_sample_o <= peer_mbox_avail;
                        pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h23: begin
                        // MBOX_RECV_SAMPLE
                        if (peer_mbox_avail) begin
                          sample_reg_o <= peer_mbox_data;
                        end
                        last_sample_o   <= peer_mbox_avail;
                        peer_mbox_pop_o <= peer_mbox_avail;
                        pc_o            <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h24, 8'h25, 8'h26, 8'h27: begin
                        // MBOX_RECV_TX
                        tx_lsb_first <= imm[0];
                        tx_od        <= imm[1];
                        if (peer_mbox_avail) begin
                          tx_reg <= peer_mbox_data;
                        end
                        last_sample_o   <= peer_mbox_avail;
                        peer_mbox_pop_o <= peer_mbox_avail;
                        pc_o            <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h28: begin
                        // TRIG_PEER
                        trig_out_o <= 1'b1;
                        pc_o       <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                      end
                      8'h29: begin
                        // WAIT_PEER_TRIG
                        if (peer_trig_hit) begin
                          last_sample_o     <= 1'b1;
                          peer_trig_pending <= 1'b0;
                          pc_o              <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                        end else if (run_param == 12'd0) begin
                          last_sample_o <= 1'b0;
                          pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                        end else begin
                          wait_mode <= WAIT_PEER;
                          wait_cnt  <= run_param;
                        end
                      end
                      8'h2A: begin
                        // WAIT_EXT_TRIG
                        if (ext_trig_in) begin
                          last_sample_o <= 1'b1;
                          pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                        end else if (run_param == 12'd0) begin
                          last_sample_o <= 1'b0;
                          pc_o          <= pc_o + {{(ADDR_W-1){1'b0}}, 1'b1};
                        end else begin
                          wait_mode <= WAIT_EXT;
                          wait_cnt  <= run_param;
                        end
                      end
                      default: begin
                        eng_state_o   <= ENG_FAULT;
                        stop_reason_o <= STOP_ILLEGAL_OP;
                        uio_oe_o      <= 8'h00;
                      end
                    endcase
                  end
                  default: begin
                    // Reserved 0xE400..0xE4FF -> ENG_FAULT + Hi-Z
                    eng_state_o   <= ENG_FAULT;
                    stop_reason_o <= STOP_ILLEGAL_OP;
                    uio_oe_o      <= 8'h00;
                  end
                endcase
              end
            end
            default: begin
              eng_state_o   <= ENG_FAULT;
              stop_reason_o <= STOP_ILLEGAL_OP;
              uio_oe_o      <= 8'h00;
            end
          endcase
        end
      end
    end
  end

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

  (* anyconst *) reg [ADDR_W-1:0] f_watch_addr;
  wire [15:0] f_watch_word = imem[f_watch_addr];

  wire f_ext_sys_valid = (imm[7:0] <= 8'h03) ||
                         ((imm[7:0] >= 8'h10) && (imm[7:0] <= 8'h2A));
  wire f_op_illegal = (op == 4'hF) ||
                      ((op == OP_TX) && !imm[11] && (
                        (imm[10:8] == 3'd4) ||
                        ((imm[10:8] == 3'd6) && !f_ext_sys_valid)
                      ));

  always @(posedge clk) begin
    // Inductive safety & structural invariants
    if (f_past_valid) begin
      assert (ev_count <= ev_depth_max);
      assert (tx_fifo_len <= tx_fifo_depth_max);
      assert (tx_fifo_rptr <= tx_fifo_len);
      assert ((eng_state_o != ENG_FAULT) || (uio_oe_o == 8'h00));
      assert (trial_active_o == (eng_state_o == ENG_RUN));
    end

    // Unbounded reset safety
    if (f_past_valid && !$past(rst_n)) begin
      assert (eng_state_o == ENG_IDLE);
      assert (pc_o == {ADDR_W{1'b0}});
      assert (uio_oe_o == 8'h00);
      assert (uio_out_o == 8'h00);
      assert (ev_count == {(EVENT_PTR_W+1){1'b0}});
      assert (tx_fifo_len == {(TX_FIFO_PTR_W+1){1'b0}});
      assert (tx_fifo_rptr == {(TX_FIFO_PTR_W+1){1'b0}});
      assert (stop_reason_o == STOP_NONE);
      assert (cycle_cnt_o == 16'h0000);
      assert (trial_active_o == 1'b0);
    end

    // Program memory write-protection while ENG_RUN
    if (f_past_valid && rst_n && $past(rst_n) &&
        ($past(eng_state_o) == ENG_RUN) && !$past(cmd_halt)) begin
      assert (f_watch_word == $past(f_watch_word));
    end

    // 1-cycle illegal-opcode fault containment -> ENG_FAULT + Hi-Z
    if (f_past_valid && rst_n && $past(rst_n) && !$past(cmd_halt) &&
        ($past(eng_state_o) == ENG_RUN) && !$past(budget_hit) &&
        ($past(wait_cnt) == 12'd0) && $past(f_op_illegal)) begin
      assert (eng_state_o == ENG_FAULT);
      assert (stop_reason_o == STOP_ILLEGAL_OP);
      assert (uio_oe_o == 8'h00);
    end

    // Cycle-budget preemption -> ENG_FAULT + Hi-Z
    if (f_past_valid && rst_n && $past(rst_n) && !$past(cmd_halt) &&
        ($past(eng_state_o) == ENG_RUN) && $past(budget_hit)) begin
      assert (eng_state_o == ENG_FAULT);
      assert (stop_reason_o == STOP_CYCLE_LIMIT);
      assert (uio_oe_o == 8'h00);
    end

    // Open-drain SHIFT_TX electrical safety: active OD shift pins never drive high
    if (f_past_valid && rst_n && $past(rst_n) && !$past(cmd_halt) &&
        ($past(eng_state_o) == ENG_RUN) && !$past(budget_hit) &&
        ($past(wait_cnt) == 12'd0) && ($past(op) == OP_TX) &&
        $past(imm[11]) && $past(tx_od)) begin
      assert (((uio_oe_o & uio_out_o) & $past(tx_od_clr_mask)) == 8'h00);
    end
  end
`endif

endmodule
`default_nettype wire
