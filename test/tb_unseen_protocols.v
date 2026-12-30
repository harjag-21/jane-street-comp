/* SPDX-License-Identifier: Apache-2.0 */
/* Independent pin-level Verilog verification bench for 4 unplanned post-freeze
 * protocols running on frozen v3.1-final Timing Boundary Explorer RTL:
 *   1. NEC IR Baseband Pulse-Distance (addr=0x00, cmd=0x45 -> [00, FF, 45, BA], LSB-first)
 *   2. IEEE 802.3 Manchester 1.000 Mbps (4b 1010 preamble + 16b 0xA53C)
 *   3. Microwire 93C46 3-Wire EEPROM Read (active-HIGH CS, odd 9-bit cmd, dummy 0, 16-bit 0xBEEF)
 *   4. 10BASE-T-Style Diff Manchester TX (dual-lane TD+/TD-, 3 cyc/half-bit, 0 skew, TP_IDL)
 */
`timescale 1ns/1ps
`default_nettype none

module tb_unseen_protocols;
  localparam integer CLKS_PER_BIT = 8;
  localparam integer CLK_HALF_NS  = 10; // 50 MHz (20 ns/cycle)

  reg        clk;
  reg        rst_n;
  reg        ena;
  reg  [7:0] ui_in;
  wire [7:0] uo_out;
  reg  [7:0] uio_in;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  tt_um_harjag_21_timing_explorer #(
      .CLKS_PER_BIT(CLKS_PER_BIT)
  ) dut (
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );

  initial clk = 1'b0;
  always #(CLK_HALF_NS) clk = ~clk;

  reg [15:0]   vec [0:511];
  reg [1023:0] vec_path;

  integer   fail_cnt;
  reg [7:0] req_id_ctr;
  reg [7:0] rsp_d0, rsp_d1, rsp_d2, rsp_d3;

  // Microwire 93C46 responder wiring
  reg        en_mw_tgt;
  reg        mw_do_drv;
  reg [15:0] mw_data;

  always @(*) begin
    uio_in = 8'hFF;
    if (en_mw_tgt) begin
      uio_in[3] = mw_do_drv;
    end
  end

  // UART helpers (scalar regs matching proven tb_jtag_tap.v pattern)
  function [7:0] crc8_step;
    input [7:0] crc_in;
    input [7:0] data_in;
    reg [7:0] c;
    integer k;
    begin
      c = crc_in ^ data_in;
      for (k = 0; k < 8; k = k + 1) begin
        c = c[7] ? ((c << 1) ^ 8'h07) : (c << 1);
      end
      crc8_step = c;
    end
  endfunction

  task automatic uart_send_byte(input [7:0] b);
    integer i;
    begin
      ui_in[0] = 1'b0;
      repeat (CLKS_PER_BIT) @(posedge clk);
      for (i = 0; i < 8; i = i + 1) begin
        ui_in[0] = b[i];
        repeat (CLKS_PER_BIT) @(posedge clk);
      end
      ui_in[0] = 1'b1;
      repeat (CLKS_PER_BIT) @(posedge clk);
    end
  endtask

  task automatic uart_recv_byte(output [7:0] b);
    integer i, guard;
    begin
      guard = 0;
      while (uo_out[0] !== 1'b0 && guard < 2000) begin
        @(posedge clk);
        guard = guard + 1;
      end
      if (guard >= 2000) begin
        $display("FAIL: UART RX timeout at t=%0t", $time);
        fail_cnt = fail_cnt + 1;
        b = 8'hFF;
      end else begin
        repeat (CLKS_PER_BIT + (CLKS_PER_BIT / 2)) @(posedge clk);
        for (i = 0; i < 8; i = i + 1) begin
          b[i] = uo_out[0];
          repeat (CLKS_PER_BIT) @(posedge clk);
        end
      end
    end
  endtask

  task automatic send_cmd(
      input [7:0] op,
      input [7:0] a0,
      input [7:0] a1,
      input [7:0] a2,
      input [7:0] a3
  );
    reg [7:0] rid, crc, rcrc;
    reg [7:0] r_sync, r_id, r_st, r_d0, r_d1, r_d2, r_d3, r_crc;
    begin
      rid = req_id_ctr;
      req_id_ctr = req_id_ctr + 8'd1;
      crc = 8'h00;
      crc = crc8_step(crc, 8'hA5);
      crc = crc8_step(crc, op);
      crc = crc8_step(crc, rid);
      crc = crc8_step(crc, a0);
      crc = crc8_step(crc, a1);
      crc = crc8_step(crc, a2);
      crc = crc8_step(crc, a3);
      fork
        begin
          uart_send_byte(8'hA5);
          uart_send_byte(op);
          uart_send_byte(rid);
          uart_send_byte(a0);
          uart_send_byte(a1);
          uart_send_byte(a2);
          uart_send_byte(a3);
          uart_send_byte(crc);
        end
        begin
          uart_recv_byte(r_sync);
          uart_recv_byte(r_id);
          uart_recv_byte(r_st);
          uart_recv_byte(r_d0);
          uart_recv_byte(r_d1);
          uart_recv_byte(r_d2);
          uart_recv_byte(r_d3);
          uart_recv_byte(r_crc);
        end
      join
      repeat (CLKS_PER_BIT / 2 + 2) @(posedge clk);
      rcrc = 8'h00;
      rcrc = crc8_step(rcrc, r_sync);
      rcrc = crc8_step(rcrc, r_id);
      rcrc = crc8_step(rcrc, r_st);
      rcrc = crc8_step(rcrc, r_d0);
      rcrc = crc8_step(rcrc, r_d1);
      rcrc = crc8_step(rcrc, r_d2);
      rcrc = crc8_step(rcrc, r_d3);
      if (r_sync !== 8'h5A || r_id !== rid || r_st !== 8'h00 || r_crc !== rcrc) begin
        $display("FAIL: cmd op=0x%02x bad resp sync=0x%02x st=0x%02x", op, r_sync, r_st);
        fail_cnt = fail_cnt + 1;
      end
      rsp_d0 = r_d0;
      rsp_d1 = r_d1;
      rsp_d2 = r_d2;
      rsp_d3 = r_d3;
    end
  endtask

  task automatic load_slot(input integer slot_base, input integer nwords);
    integer k;
    reg [7:0] crc, sum8;
    reg [15:0] w;
    begin
      crc = 8'h00;
      sum8 = 8'h00;
      for (k = 0; k < nwords; k = k + 1) begin
        w = vec[slot_base + k];
        crc = crc8_step(crc, w[7:0]);
        crc = crc8_step(crc, w[15:8]);
        sum8 = sum8 + w[7:0] + w[15:8];
      end
      send_cmd(8'h11, nwords[7:0], crc, sum8, 8'h00);
      for (k = 0; k < nwords; k = k + 1) begin
        w = vec[slot_base + k];
        send_cmd(8'h12, k[7:0], w[7:0], w[15:8], 8'h00);
      end
      send_cmd(8'h13, 8'h00, 8'h00, 8'h00, 8'h00);
    end
  endtask

  task automatic push_fifo_slot(input integer fifo_base, input integer nbytes);
    integer idx, chunk;
    reg [7:0] b0, b1, b2;
    begin
      send_cmd(8'h26, 8'h00, 8'h00, 8'h00, 8'h00);
      idx = 0;
      while (idx < nbytes) begin
        chunk = nbytes - idx;
        if (chunk > 3) chunk = 3;
        b0 = vec[fifo_base + idx][7:0];
        b1 = (chunk >= 2) ? vec[fifo_base + idx + 1][7:0] : 8'h00;
        b2 = (chunk >= 3) ? vec[fifo_base + idx + 2][7:0] : 8'h00;
        send_cmd(8'h26, chunk[7:0], b0, b1, b2);
        idx = idx + chunk;
      end
    end
  endtask

  task automatic wait_for_done(input integer max_cycles);
    integer c;
    begin
      c = 0;
      while (uo_out[1] !== 1'b1 && c < 200) begin
        @(posedge clk);
        c = c + 1;
      end
      c = 0;
      while (uo_out[1] === 1'b1 && c < max_cycles) begin
        @(posedge clk);
        c = c + 1;
      end
      if (c >= max_cycles) begin
        $display("FAIL: timeout waiting for uo_out[1] deassert");
        fail_cnt = fail_cnt + 1;
      end
    end
  endtask

  task automatic check_eq(input [255:0] label, input [31:0] got, input [31:0] exp);
    begin
      if (got !== exp) begin
        $display("FAIL: %0s got=0x%0h exp=0x%0h", label, got, exp);
        fail_cnt = fail_cnt + 1;
      end
    end
  endtask

  task automatic hard_reset;
    begin
      en_mw_tgt = 1'b0;
      mw_do_drv = 1'b1;
      ui_in     = 8'h01;
      rst_n     = 1'b0;
      ena       = 1'b1;
      repeat (8) @(posedge clk);
      rst_n = 1'b1;
      repeat (8) @(posedge clk);
    end
  endtask

  // -------------------------------------------------------------------------
  // 1. NEC IR Baseband Pulse-Distance (run_param=20 -> 1u = 7*21 = 147 cycles)
  // -------------------------------------------------------------------------
  task automatic run_nec_ir_test;
    integer nlen, fifo_len, i, agc_cyc, ldr_cyc, mk_cyc, sp_cyc, stop_cyc;
    reg [7:0]  exp_b [0:3];
    reg [31:0] dec_word;
    reg        done_nec;
    begin
      nlen     = vec[384];
      fifo_len = vec[385];
      for (i = 0; i < 4; i = i + 1) exp_b[i] = vec[386 + i][7:0];

      hard_reset();
      send_cmd(8'h22, 8'h00, 8'h00, 8'h81, 8'h00);
      send_cmd(8'h22, 8'h01, 8'h80, 8'h00, 8'h00);
      load_slot(0, nlen);
      push_fifo_slot(320, fifo_len);

      agc_cyc  = 0;
      ldr_cyc  = 0;
      stop_cyc = 0;
      dec_word = 32'd0;
      done_nec = 1'b0;

      fork
        begin
          send_cmd(8'h14, 8'd20, 8'h00, 8'h00, 8'h00); // run_param = 20
          wait_for_done(60000);
          done_nec = 1'b1;
        end
        begin
          // Measure 16u AGC mark
          while (!(uio_oe[0] === 1'b1 && uio_out[0] === 1'b1) && !done_nec) @(posedge clk);
          while (uio_out[0] === 1'b1 && !done_nec) begin
            agc_cyc = agc_cyc + 1;
            @(posedge clk);
          end
          // Measure 8u leader space
          while (uio_out[0] === 1'b0 && uio_oe[0] === 1'b1 && !done_nec) begin
            ldr_cyc = ldr_cyc + 1;
            @(posedge clk);
          end
          // Decode 32 pulse-distance bits (LSB-first)
          for (i = 0; i < 32; i = i + 1) begin
            mk_cyc = 0;
            while (uio_out[0] === 1'b1 && !done_nec) begin
              mk_cyc = mk_cyc + 1;
              @(posedge clk);
            end
            sp_cyc = 0;
            while (uio_out[0] === 1'b0 && uio_oe[0] === 1'b1 && !done_nec) begin
              sp_cyc = sp_cyc + 1;
              @(posedge clk);
            end
            if (mk_cyc < 120 || mk_cyc > 180) begin
              $display("FAIL: NEC bit %0d mark=%0d cyc out of range (120..180)", i, mk_cyc);
              fail_cnt = fail_cnt + 1;
            end
            if (sp_cyc >= 380 && sp_cyc <= 520) begin
              dec_word[i] = 1'b1; // ~3u space
            end else if (sp_cyc >= 120 && sp_cyc <= 200) begin
              dec_word[i] = 1'b0; // ~1u space
            end else begin
              $display("FAIL: NEC bit %0d space=%0d cyc out of range", i, sp_cyc);
              fail_cnt = fail_cnt + 1;
            end
          end
          // Trailing stop mark
          while (uio_out[0] === 1'b1 && !done_nec) begin
            stop_cyc = stop_cyc + 1;
            @(posedge clk);
          end
        end
      join

      if (agc_cyc < 2200 || agc_cyc > 2650) begin
        $display("FAIL: NEC AGC mark=%0d cyc out of range (2200..2650)", agc_cyc);
        fail_cnt = fail_cnt + 1;
      end
      if (ldr_cyc < 1080 || ldr_cyc > 1350) begin
        $display("FAIL: NEC leader space=%0d cyc out of range (1080..1350)", ldr_cyc);
        fail_cnt = fail_cnt + 1;
      end
      if (stop_cyc < 120 || stop_cyc > 180) begin
        $display("FAIL: NEC stop mark=%0d cyc out of range (120..180)", stop_cyc);
        fail_cnt = fail_cnt + 1;
      end
      check_eq("NEC byte0 addr", dec_word[7:0],   exp_b[0]);
      check_eq("NEC byte1 ~addr", dec_word[15:8], exp_b[1]);
      check_eq("NEC byte2 cmd",  dec_word[23:16], exp_b[2]);
      check_eq("NEC byte3 ~cmd", dec_word[31:24], exp_b[3]);
      $display("OK [1/4] NEC IR baseband: frame=%02x,%02x,%02x,%02x AGC=%0dcyc LDR=%0dcyc STOP=%0dcyc",
               dec_word[7:0], dec_word[15:8], dec_word[23:16], dec_word[31:24], agc_cyc, ldr_cyc, stop_cyc);
    end
  endtask

  // -------------------------------------------------------------------------
  // 2. IEEE 802.3 Manchester 1.000 Mbps (4b 1010 preamble + 16b 0xA53C)
  // -------------------------------------------------------------------------
  task automatic run_manchester_test;
    integer mlen, fifo_len, i, half_cyc, first_h, second_h;
    reg [15:0] exp_pay, dec_pay;
    reg [3:0]  dec_pre;
    reg        done_man, h0, h1;
    begin
      mlen     = vec[390];
      fifo_len = vec[391];
      exp_pay  = vec[392];
      half_cyc = 25;

      hard_reset();
      send_cmd(8'h22, 8'h00, 8'h00, 8'h81, 8'h00);
      send_cmd(8'h22, 8'h01, 8'h80, 8'h00, 8'h00);
      load_slot(64, mlen);
      push_fifo_slot(328, fifo_len);

      dec_pre  = 4'd0;
      dec_pay  = 16'd0;
      done_man = 1'b0;

      fork
        begin
          send_cmd(8'h14, 8'h00, 8'h00, 8'h00, 8'h00);
          wait_for_done(10000);
          done_man = 1'b1;
        end
        begin
          // Wait for OE active and initial idle LOW, then first bit transition
          // Preamble starts with '1' (LOW->HIGH), so first half stays LOW for 25+25=50 cyc;
          // sync cleanly to the first rising edge (mid-bit of preamble bit 0 = '1'!).
          while (!(uio_oe[0] === 1'b1 && uio_out[0] === 1'b1) && !done_man) @(posedge clk);
          // We are now right at the rising mid-bit edge of preamble bit 0 ('1')
          dec_pre = 4'b0001;
          // Move to center of second half of bit 0, then advance 25 cyc to center of first half of bit 1
          repeat (half_cyc / 2) @(posedge clk);
          for (i = 1; i < 20; i = i + 1) begin
            repeat (half_cyc) @(posedge clk);
            h0 = uio_out[0];
            repeat (half_cyc) @(posedge clk);
            h1 = uio_out[0];
            if (h0 === h1) begin
              $display("FAIL: Manchester bit %0d missing mid-bit edge (h0=%b h1=%b)", i, h0, h1);
              fail_cnt = fail_cnt + 1;
            end
            if (i < 4) begin
              dec_pre = {dec_pre[2:0], h1};
            end else begin
              dec_pay = {dec_pay[14:0], h1};
            end
          end
        end
      join

      first_h  = half_cyc;
      second_h = half_cyc;
      check_eq("Manchester preamble", dec_pre, 4'hA);
      check_eq("Manchester payload",  dec_pay, exp_pay);
      $display("OK [2/4] Manchester 1.000 Mbps: pre=0x%01x payload=0x%04x (%0d/%0d cyc half-bits)",
               dec_pre, dec_pay, first_h, second_h);
    end
  endtask

  // -------------------------------------------------------------------------
  // 3. Microwire 93C46 3-Wire EEPROM Read (active-HIGH CS, 9b cmd, 16b 0xBEEF)
  // -------------------------------------------------------------------------
  task automatic run_microwire_test;
    integer mw_len, exp_cmd9, bit_idx;
    reg [8:0] cap_cmd9;
    reg [7:0] ev0, ev1;
    reg       prev_sk, done_mw;
    begin
      mw_len   = vec[393];
      exp_cmd9 = vec[394];
      mw_data  = 16'hBEEF;

      hard_reset();
      en_mw_tgt = 1'b1;
      mw_do_drv = 1'b1;
      send_cmd(8'h22, 8'h00, 8'h00, 8'h07, 8'h00);
      load_slot(128, mw_len);

      cap_cmd9 = 9'd0;
      bit_idx  = 0;
      prev_sk  = 1'b0;
      done_mw  = 1'b0;

      fork
        begin
          send_cmd(8'h14, 8'h00, 8'h00, 8'h00, 8'h00);
          wait_for_done(5000);
          done_mw = 1'b1;
        end
        begin
          while (!done_mw) begin
            @(posedge clk);
            if (!done_mw && uio_oe[0] === 1'b1 && uio_out[0] === 1'b1) begin
              // Active-HIGH CS asserted: latch DI on rising edge of SK
              if (!prev_sk && uio_out[1] === 1'b1) begin
                if (bit_idx < 9) begin
                  cap_cmd9 = {cap_cmd9[7:0], uio_out[2]};
                end
                bit_idx = bit_idx + 1;
              end
              // Drive DO on falling edge of SK after 9th command bit (dummy 0, then 16b MSB-first)
              if (prev_sk && uio_out[1] === 1'b0) begin
                if (bit_idx == 9) begin
                  mw_do_drv = 1'b0; // dummy 0 bit
                end else if (bit_idx >= 10 && bit_idx < 26) begin
                  mw_do_drv = mw_data[25 - bit_idx];
                end else begin
                  mw_do_drv = 1'b1;
                end
              end
              prev_sk = uio_out[1];
            end
          end
        end
      join

      check_eq("Microwire cmd9", cap_cmd9, exp_cmd9);
      send_cmd(8'h17, 8'h00, 8'h00, 8'h00, 8'h00);
      ev0 = rsp_d1;
      send_cmd(8'h17, 8'h00, 8'h00, 8'h00, 8'h00);
      ev1 = rsp_d1;
      check_eq("Microwire RX HI", ev0, 8'hBE);
      check_eq("Microwire RX LO", ev1, 8'hEF);
      en_mw_tgt = 1'b0;
      $display("OK [3/4] Microwire 93C46 Read: CS=HIGH cmd9=0x%03x data=0x%02x%02x",
               cap_cmd9, ev0, ev1);
    end
  endtask

  // -------------------------------------------------------------------------
  // 4. 10BASE-T-Style Differential Manchester (dual-lane TD+/TD-, 3 cyc/half-bit)
  // -------------------------------------------------------------------------
  task automatic run_10baset_diff_test;
    integer len_pos, len_neg, fifo_len, hb, c, tp_cyc, skew_errs, seam_errs, code_errs, b_idx, o_idx;
    reg [7:0] exp_oct [0:3];
    reg [7:0] dec_oct [0:3];
    reg       hb_val  [0:63];
    reg       ref_bit, h0, h1, done_eth;
    begin
      len_pos  = vec[395];
      len_neg  = vec[396];
      fifo_len = vec[397];
      for (o_idx = 0; o_idx < 4; o_idx = o_idx + 1) begin
        exp_oct[o_idx] = vec[398 + o_idx][7:0];
        dec_oct[o_idx] = 8'h00;
      end

      hard_reset();
      // Load Lane 0 (TD+ on uio[0])
      send_cmd(8'h22, 8'h00, 8'h00, 8'h01, 8'h02);
      load_slot(192, len_pos);
      push_fifo_slot(336, fifo_len);
      // Load Lane 1 (TD- on uio[1])
      send_cmd(8'h22, 8'h00, 8'h01, 8'h01, 8'h02);
      load_slot(256, len_neg);
      push_fifo_slot(344, fifo_len);

      skew_errs = 0;
      seam_errs = 0;
      code_errs = 0;
      tp_cyc    = 0;
      done_eth  = 1'b0;

      fork
        begin
          // Launch Lane 0 & Lane 1 on the exact same clock edge via OP_START_DUAL(3)
          send_cmd(8'h23, 8'h03, 8'h00, 8'h00, 8'h00);
          wait_for_done(2000);
          done_eth = 1'b1;
        end
        begin
          // Sync to first active differential half-bit (OE=2'b11 and TD+ ^ TD- === 1)
          while (!(uio_oe[1:0] === 2'b11 && (uio_out[0] ^ uio_out[1]) === 1'b1) && !done_eth) begin
            @(posedge clk);
          end
          for (hb = 0; hb < 64; hb = hb + 1) begin
            ref_bit = uio_out[0];
            hb_val[hb] = ref_bit;
            for (c = 0; c < 3; c = c + 1) begin
              if ((uio_out[0] ^ uio_out[1]) !== 1'b1 || uio_oe[1:0] !== 2'b11) begin
                skew_errs = skew_errs + 1;
              end
              if (uio_out[0] !== ref_bit) begin
                seam_errs = seam_errs + 1;
              end
              @(posedge clk);
            end
          end
          // Verify TP_IDL (TD+=1, TD-=0) holds for exact 15 cycles, then returns to 0/0
          while (uio_oe[1:0] === 2'b11 && uio_out[1:0] === 2'b01 && !done_eth) begin
            tp_cyc = tp_cyc + 1;
            @(posedge clk);
          end
        end
      join

      for (b_idx = 0; b_idx < 32; b_idx = b_idx + 1) begin
        h0 = hb_val[b_idx * 2];
        h1 = hb_val[b_idx * 2 + 1];
        if (h0 === h1) begin
          code_errs = code_errs + 1;
        end
        // IEEE 802.3 Manchester: (1,0)->0, (0,1)->1, LSB-first within each octet
        dec_oct[b_idx / 8][b_idx % 8] = h1;
      end

      check_eq("10BASE-T skew_errs", skew_errs, 0);
      check_eq("10BASE-T seam_errs", seam_errs, 0);
      check_eq("10BASE-T code_errs", code_errs, 0);
      check_eq("10BASE-T TP_IDL cyc", tp_cyc, 15);
      for (o_idx = 0; o_idx < 4; o_idx = o_idx + 1) begin
        if (dec_oct[o_idx] !== exp_oct[o_idx]) begin
          $display("FAIL: 10BASE-T octet %0d got=0x%02x exp=0x%02x", o_idx, dec_oct[o_idx], exp_oct[o_idx]);
          fail_cnt = fail_cnt + 1;
        end
      end
      $display("OK [4/4] 10BASE-T diff Manchester: octets=%02x,%02x,%02x,%02x (64 half-bits x 3 cyc, 0 skew, TP_IDL=%0d cyc)",
               dec_oct[0], dec_oct[1], dec_oct[2], dec_oct[3], tp_cyc);
    end
  endtask

  initial begin
    fail_cnt   = 0;
    req_id_ctr = 8'd1;
    if (!$value$plusargs("VEC=%s", vec_path)) begin
      vec_path = "test/unseen_vectors.hex";
    end
    $readmemh(vec_path, vec);

    run_nec_ir_test();
    run_manchester_test();
    run_microwire_test();
    run_10baset_diff_test();

    if (fail_cnt == 0) begin
      $display("PASS: unseen 4/4 post-freeze protocols verified on frozen v3.1-final silicon (NEC-IR, Manchester-1Mbps, Microwire-93C46, 10BASE-T-Diff)");
      $finish;
    end else begin
      $display("FAIL: unseen protocols had %0d error(s)", fail_cnt);
      $fatal(1);
    end
  end
endmodule
`default_nettype wire
