/* SPDX-License-Identifier: Apache-2.0 */
/* Independent pin-level verification bench for 7 zero-RTL-change post-fab
 * stretch protocols running on the frozen v3.1-final Timing Boundary Explorer:
 *   1. USB 1.1 Low-Speed OUT token (1.515 Mbps, dual-lane lockstep D+/D-, NRZI, bit-stuff, CRC-5, SE0+J)
 *   2. CAN 2.0A Standard Frame (1.000 Mbps, strict open-drain, 5-bit bit-stuff, CRC-15, ACK slot)
 *   3. IEEE 802.3 Clause 22 MDIO Read (32-bit preamble, 2.5 MHz MDC, TA=Z0, 16-bit PHY read)
 *   4. Philips I2S 16-bit Stereo TX (1-BCLK WS-to-MSB delay, L=0x1234, R=0xABCD)
 *   5. WS2812B 1-Wire RGB LED (24-bit GRB pulse-width spec check + >=50 us reset pulse)
 *   6. Quad-SPI 4-Bit Nibble TX/RX (2 TX nibbles, Hi-Z turnaround, 2 RX nibbles)
 *   7. SPI + Hardware CRC-16-CCITT (poly 0x1021, init 0xFFFF, dual CRC_TO_TX_HI, 0x0000 residue)
 */
`timescale 1ns/1ps
`default_nettype none

module tb_postfab_protocols;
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

  // Shared vector memory populated by tools/protocol_dsl.py --emit-hex
  reg [15:0] vec [0:639];
  reg [1023:0] vec_path;

  integer fail_cnt;
  reg [7:0] req_id_ctr;
  reg [7:0] rsp_d0, rsp_d1, rsp_d2, rsp_d3;

  // Open-drain monitor switch (for CAN 2.0A)
  reg        mon_can_od;
  reg        can_ack_drive_low;
  // Active MDIO / QSPI target enables
  reg        en_mdio_phy;
  reg [15:0] mdio_phy_data;
  reg        en_qspi_tgt;
  reg [7:0]  qspi_rx_byte;

  // External pin wiring (strictly modeling external pull-ups & target responders)
  wire can_bus_line = (uio_oe[0] && !uio_out[0]) ? 1'b0 :
                      (can_ack_drive_low ? 1'b0 : 1'b1);
  reg        mdio_drv_en, mdio_drv_val;
  reg        qspi_drv_en;
  reg  [3:0] qspi_drv_val;

  always @(*) begin
    uio_in = 8'hFF;
    if (mon_can_od) begin
      uio_in[0] = can_bus_line;
    end else if (en_mdio_phy) begin
      uio_in[0] = mdio_drv_en ? mdio_drv_val : (uio_oe[0] ? uio_out[0] : 1'b1);
      uio_in[1] = uio_oe[1] ? uio_out[1] : 1'b0;
    end else if (en_qspi_tgt) begin
      uio_in[3:0] = qspi_drv_en ? qspi_drv_val : (uio_oe[3:0] & uio_out[3:0]);
      uio_in[4]   = uio_oe[4] ? uio_out[4] : 1'b1;
      uio_in[5]   = uio_oe[5] ? uio_out[5] : 1'b0;
    end
  end

  // Strict CAN open-drain invariant monitor
  always @(posedge clk) begin
    if (mon_can_od && uio_oe[0] && uio_out[0]) begin
      $display("FAIL: CAN open-drain violation (uio_oe[0]=1 && uio_out[0]=1) at t=%0t", $time);
      fail_cnt = fail_cnt + 1;
    end
  end

  // -------------------------------------------------------------------------
  // UART helper tasks (8N1 LSB-first, exact CRC-8/0x07 host framing)
  // -------------------------------------------------------------------------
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
      ui_in[0] = 1'b0; // start bit
      repeat (CLKS_PER_BIT) @(posedge clk);
      for (i = 0; i < 8; i = i + 1) begin
        ui_in[0] = b[i];
        repeat (CLKS_PER_BIT) @(posedge clk);
      end
      ui_in[0] = 1'b1; // stop bit
      repeat (CLKS_PER_BIT) @(posedge clk);
    end
  endtask

  task automatic uart_recv_byte(output [7:0] b);
    integer i;
    integer guard;
    begin
      guard = 0;
      while (uo_out[0] !== 1'b0 && guard < 2000) begin
        @(posedge clk);
        guard = guard + 1;
      end
      if (guard >= 2000) begin
        $display("FAIL: UART RX timeout waiting for start bit at t=%0t", $time);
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
    reg [7:0] rid;
    reg [7:0] crc;
    reg [7:0] r_sync, r_id, r_st, r_d0, r_d1, r_d2, r_d3, r_crc;
    reg [7:0] rcrc;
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
        $display("FAIL: cmd op=0x%02x bad resp sync=0x%02x id=%0d st=0x%02x crc=0x%02x exp=0x%02x",
                 op, r_sync, r_id, r_st, r_crc, rcrc);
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
    reg [7:0] crc;
    reg [7:0] sum8;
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
      send_cmd(8'h11, nwords[7:0], crc, sum8, 8'h00); // OP_BEGIN_LOAD
      for (k = 0; k < nwords; k = k + 1) begin
        w = vec[slot_base + k];
        send_cmd(8'h12, k[7:0], w[7:0], w[15:8], 8'h00); // OP_WRITE_WORD
      end
      send_cmd(8'h13, 8'h00, 8'h00, 8'h00, 8'h00); // OP_COMMIT_LOAD
    end
  endtask

  task automatic push_fifo_slot(input integer fifo_base, input integer nbytes);
    integer idx;
    reg [7:0] b0, b1, b2;
    integer chunk;
    begin
      send_cmd(8'h26, 8'h00, 8'h00, 8'h00, 8'h00); // clear FIFO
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
        $display("FAIL: timeout waiting for uo_out[1] deassert after %0d cycles", max_cycles);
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
      mon_can_od = 1'b0;
      can_ack_drive_low = 1'b0;
      en_mdio_phy = 1'b0;
      mdio_drv_en = 1'b0;
      mdio_drv_val = 1'b1;
      en_qspi_tgt = 1'b0;
      qspi_drv_en = 1'b0;
      qspi_drv_val = 4'h0;
      ui_in = 8'h01; // UART RX idle high, CLKS_PER_BIT=8
      rst_n = 1'b0;
      ena   = 1'b1;
      repeat (8) @(posedge clk);
      rst_n = 1'b1;
      repeat (8) @(posedge clk);
    end
  endtask

  // -------------------------------------------------------------------------
  // Protocol 1: USB 1.1 LS Dual-Lane Lockstep (D+=uio[0], D-=uio[1])
  // -------------------------------------------------------------------------
  task automatic run_usb_ls_test;
    integer l0_len, l1_len, fifo_len, exp_bits, exp_crc5;
    integer i, j, k, c, prev_dp, ones, out_idx, saw_se0, se0_cyc, j_cyc;
    reg [7:0] raw_b [0:3];
    reg       cap_dp [0:63];
    reg       cap_dm [0:63];
    reg       nrzi_b [0:63];
    reg       destuff [0:63];
    reg [4:0] crc_reg;
    reg       fb;
    reg [7:0] dec_b [0:3];
    reg       dp_val, dm_val;
    integer   bit_cyc;
    integer   cap_cnt;
    integer   first_k_hit;
    reg       done_usb;
    begin
      l0_len   = vec[576];
      l1_len   = vec[577];
      fifo_len = vec[578];
      exp_bits = vec[579];
      exp_crc5 = vec[580];
      for (i = 0; i < 4; i = i + 1) raw_b[i] = vec[581 + i][7:0];
      bit_cyc = 33;

      hard_reset();
      // Configure lane 0 (uio[0]=D+) and load program + FIFO
      send_cmd(8'h22, 8'h00, 8'h00, 8'h01, 8'h02);
      send_cmd(8'h22, 8'h01, 8'h00, 8'h00, 8'h00);
      load_slot(0, l0_len);
      push_fifo_slot(512, fifo_len);
      // Configure lane 1 (uio[1]=D-) and load program + FIFO
      send_cmd(8'h22, 8'h00, 8'h01, 8'h01, 8'h02);
      load_slot(64, l1_len);
      push_fifo_slot(520, fifo_len);

      // Launch BOTH lanes simultaneously via OP_START_DUAL(mask=3) and monitor pins
      cap_cnt = 0;
      first_k_hit = 0;
      saw_se0 = 0;
      se0_cyc = 0;
      j_cyc = 0;
      done_usb = 1'b0;

      fork
        begin
          send_cmd(8'h23, 8'h03, 8'h00, 8'h00, 8'h00); // OP_START_DUAL(mask=3)
          wait_for_done(5000);
          done_usb = 1'b1;
        end
        begin
          // Wait until both lanes are actively driving idle J (oe=2'b11, D+=0, D-=1)
          c = 0;
          while (!(uio_oe[1:0] === 2'b11 && uio_out[1:0] === 2'b10) && c < 20000) begin
            @(posedge clk);
            c = c + 1;
          end
          // Wait for first K transition (start of SYNC: D+=1, D-=0)
          c = 0;
          while (!(uio_oe[1:0] === 2'b11 && uio_out[1:0] === 2'b01) && c < 2000) begin
            @(posedge clk);
            c = c + 1;
          end
          if (c < 2000) first_k_hit = 1;
          // Sample at exact center of each 33-cycle bit (offset +16 cycles)
          repeat (bit_cyc / 2) @(posedge clk);
          for (i = 0; i < exp_bits; i = i + 1) begin
            dp_val = uio_out[0];
            dm_val = uio_out[1];
            if (uio_oe[1:0] !== 2'b11 || dp_val === dm_val) begin
              $display("FAIL: USB-LS bit %0d non-differential oe=%b D+=%b D-=%b", i, uio_oe[1:0], dp_val, dm_val);
              fail_cnt = fail_cnt + 1;
            end
            cap_dp[i] = dp_val;
            cap_dm[i] = dm_val;
            cap_cnt = cap_cnt + 1;
            if (i < exp_bits - 1) repeat (bit_cyc) @(posedge clk);
          end
          // Measure SE0 right after last data bit center
          while (uio_out[1:0] !== 2'b00 && !done_usb) @(posedge clk);
          if (uio_out[1:0] === 2'b00) saw_se0 = 1;
          while (uio_out[1:0] === 2'b00 && uio_oe[1:0] === 2'b11 && !done_usb) begin
            se0_cyc = se0_cyc + 1;
            @(posedge clk);
          end
          while (uio_out[1:0] === 2'b10 && uio_oe[1:0] === 2'b11 && !done_usb) begin
            j_cyc = j_cyc + 1;
            @(posedge clk);
          end
        end
      join

      check_eq("USB-LS first K edge", first_k_hit, 1);
      check_eq("USB-LS captured bits", cap_cnt, exp_bits);
      check_eq("USB-LS SE0 seen", saw_se0, 1);
      check_eq("USB-LS SE0 cycles", se0_cyc, 66);
      check_eq("USB-LS EOP J cycles", j_cyc, 33);

      // Independent NRZI decode (starting from idle J: D+=0)
      prev_dp = 0;
      for (i = 0; i < exp_bits; i = i + 1) begin
        nrzi_b[i] = (cap_dp[i] == prev_dp[0]) ? 1'b1 : 1'b0;
        prev_dp = cap_dp[i];
      end
      // Independent USB bit-destuff (skip stuffed 0 after six 1s)
      ones = 0;
      out_idx = 0;
      for (i = 0; i < exp_bits; i = i + 1) begin
        if (ones == 6) begin
          if (nrzi_b[i] !== 1'b0) begin
            $display("FAIL: USB-LS bad stuff bit at idx %0d", i);
            fail_cnt = fail_cnt + 1;
          end
          ones = 0;
        end else begin
          destuff[out_idx] = nrzi_b[i];
          out_idx = out_idx + 1;
          if (nrzi_b[i]) ones = ones + 1;
          else           ones = 0;
        end
      end
      check_eq("USB-LS destuffed bits", out_idx, 32);
      for (j = 0; j < 4; j = j + 1) begin
        dec_b[j] = 8'h00;
        for (k = 0; k < 8; k = k + 1) begin
          dec_b[j][k] = destuff[j * 8 + k];
        end
        check_eq("USB-LS byte match", dec_b[j], raw_b[j]);
      end
      // USB 1.1 Sec 8.3.5 CRC-5 residue over 16 token bits (bits 16..31) == 5'h0C
      crc_reg = 5'h1F;
      for (i = 16; i < 32; i = i + 1) begin
        fb = destuff[i] ^ crc_reg[4];
        crc_reg = fb ? ((crc_reg << 1) ^ 5'h05) : (crc_reg << 1);
      end
      check_eq("USB-LS CRC-5 residual", crc_reg, 5'h0C);
      // Verify lane tags
      send_cmd(8'h22, 8'h00, 8'h00, 8'h01, 8'h02);
      send_cmd(8'h17, 8'h00, 8'h00, 8'h00, 8'h00);
      check_eq("USB-LS lane0 MARK", rsp_d1, 8'hA1);
      send_cmd(8'h22, 8'h00, 8'h01, 8'h01, 8'h02);
      send_cmd(8'h17, 8'h00, 8'h00, 8'h00, 8'h00);
      check_eq("USB-LS lane1 MARK", rsp_d1, 8'hB1);
      $display("OK [1/7] USB 1.1 LS dual-lane: SYNC=0x%02x PID=0x%02x B2=0x%02x B3=0x%02x CRC5_wire=0x%02x res=0x%02x SE0=%0dcyc J=%0dcyc",
               dec_b[0], dec_b[1], dec_b[2], dec_b[3], exp_crc5[4:0], crc_reg, se0_cyc, j_cyc);
    end
  endtask

  // -------------------------------------------------------------------------
  // Protocol 2: CAN 2.0A Standard Frame (strict open-drain, 1.000 Mbps)
  // -------------------------------------------------------------------------
  task automatic run_can20a_test;
    integer clen, fifo_len, exp_stuffed, exp_id, exp_crc15;
    reg [7:0] exp_p0, exp_p1;
    integer i, c, bit_cyc, run_cnt, last_b, out_idx, ack_val, eof_ok;
    reg     raw_s [0:79];
    reg     destuff [0:79];
    reg [10:0] dec_id;
    reg [3:0]  dec_dlc;
    reg [7:0]  dec_p0, dec_p1;
    reg [14:0] dec_crc, crc_calc;
    reg        fb, crc_delim;
    begin
      clen        = vec[585];
      fifo_len    = vec[586];
      exp_stuffed = vec[587];
      exp_id      = vec[588];
      exp_crc15   = vec[589];
      exp_p0      = vec[590][7:0];
      exp_p1      = vec[591][7:0];
      bit_cyc     = 50;

      hard_reset();
      mon_can_od = 1'b1;
      send_cmd(8'h22, 8'h00, 8'h00, 8'h01, 8'h00);
      load_slot(128, clen);
      push_fifo_slot(528, fifo_len);

      fork
        begin
          send_cmd(8'h14, 8'h00, 8'h00, 8'h00, 8'h00); // OP_START
          wait_for_done(10000);
        end
        begin
          // Wait for SOF falling edge (recessive 1 -> dominant 0)
          c = 0;
          while (can_bus_line !== 1'b0 && c < 30000) begin
            @(posedge clk);
            c = c + 1;
          end
          repeat (bit_cyc / 2) @(posedge clk);
          for (i = 0; i < exp_stuffed; i = i + 1) begin
            raw_s[i] = can_bus_line;
            repeat (bit_cyc) @(posedge clk);
          end
          // Now at center of CRC delimiter (must be recessive 1)
          crc_delim = can_bus_line;
          // Drive dominant ACK low for ACK slot (starts half-bit later)
          repeat (bit_cyc / 2) @(posedge clk);
          can_ack_drive_low = 1'b1;
          repeat (bit_cyc) @(posedge clk);
          can_ack_drive_low = 1'b0;
          // Check ACK delimiter + 7x EOF all recessive 1
          eof_ok = 1;
          repeat (bit_cyc / 2) @(posedge clk);
          for (i = 0; i < 8; i = i + 1) begin
            if (can_bus_line !== 1'b1) eof_ok = 0;
            if (i < 7) repeat (bit_cyc) @(posedge clk);
          end
        end
      join

      // Destuff 5-bit run rule
      out_idx = 0;
      run_cnt = 0;
      last_b = 2;
      for (i = 0; i < exp_stuffed; i = i + 1) begin
        if (run_cnt == 5) begin
          if (raw_s[i] == last_b[0]) begin
            $display("FAIL: CAN 2.0A stuff error at bit %0d", i);
            fail_cnt = fail_cnt + 1;
          end
          last_b = raw_s[i];
          run_cnt = 1;
        end else begin
          destuff[out_idx] = raw_s[i];
          out_idx = out_idx + 1;
          if (last_b == 2 || raw_s[i] != last_b[0]) begin
            last_b = raw_s[i];
            run_cnt = 1;
          end else begin
            run_cnt = run_cnt + 1;
          end
        end
      end
      check_eq("CAN destuffed len", out_idx, 50);
      check_eq("CAN SOF", destuff[0], 0);
      dec_id = 11'd0;
      for (i = 0; i < 11; i = i + 1) dec_id = {dec_id[9:0], destuff[1 + i]};
      dec_dlc = 4'd0;
      for (i = 0; i < 4; i = i + 1) dec_dlc = {dec_dlc[2:0], destuff[15 + i]};
      dec_p0 = 8'd0;
      dec_p1 = 8'd0;
      for (i = 0; i < 8; i = i + 1) begin
        dec_p0 = {dec_p0[6:0], destuff[19 + i]};
        dec_p1 = {dec_p1[6:0], destuff[27 + i]};
      end
      dec_crc = 15'd0;
      for (i = 0; i < 15; i = i + 1) dec_crc = {dec_crc[13:0], destuff[35 + i]};
      // Independent CRC-15 recompute over bits 0..34
      crc_calc = 15'd0;
      for (i = 0; i < 35; i = i + 1) begin
        fb = destuff[i] ^ crc_calc[14];
        crc_calc = fb ? ((crc_calc << 1) ^ 15'h4599) : (crc_calc << 1);
      end
      check_eq("CAN ID", dec_id, exp_id);
      check_eq("CAN RTR/IDE/r0", {destuff[12], destuff[13], destuff[14]}, 0);
      check_eq("CAN DLC", dec_dlc, 2);
      check_eq("CAN DATA0", dec_p0, exp_p0);
      check_eq("CAN DATA1", dec_p1, exp_p1);
      check_eq("CAN CRC15 match", dec_crc, exp_crc15);
      check_eq("CAN CRC15 recompute", crc_calc, exp_crc15);
      check_eq("CAN CRC_DELIM", crc_delim, 1);
      check_eq("CAN ACK_DELIM+EOF", eof_ok, 1);
      send_cmd(8'h17, 8'h00, 8'h00, 8'h00, 8'h00);
      ack_val = rsp_d1;
      check_eq("CAN ACK MARK", ack_val, 8'hAC);
      mon_can_od = 1'b0;
      $display("OK [2/7] CAN 2.0A open-drain: ID=0x%03x DLC=%0d DATA=%02x,%02x CRC15=0x%04x ACK_MARK=0x%02x EOF=OK",
               dec_id, dec_dlc, dec_p0, dec_p1, dec_crc, ack_val);
    end
  endtask

  // -------------------------------------------------------------------------
  // Protocol 3: IEEE 802.3 Clause 22 MDIO Read
  // -------------------------------------------------------------------------
  task automatic run_mdio_test;
    integer mlen, exp_hdr;
    integer i, pre_ones, ta_hiz_seen, mdc_hi;
    reg [13:0] cap_hdr;
    reg [7:0]  ev0, ev1;
    reg        prev_mdc;
    integer    phase;
    integer    bit_idx;
    reg        done_mdio;
    begin
      mlen          = vec[592];
      exp_hdr       = vec[593];
      mdio_phy_data = 16'h5A3C;

      hard_reset();
      en_mdio_phy = 1'b1;
      mdio_drv_en = 1'b0;
      send_cmd(8'h22, 8'h00, 8'h00, 8'h03, 8'h00);
      load_slot(192, mlen);

      pre_ones    = 0;
      cap_hdr     = 14'd0;
      ta_hiz_seen = 0;
      phase       = 0;
      bit_idx     = 0;
      prev_mdc    = 1'b0;
      done_mdio   = 1'b0;

      fork
        begin
          send_cmd(8'h14, 8'h00, 8'h00, 8'h00, 8'h00);
          wait_for_done(5000);
          done_mdio = 1'b1;
        end
        begin
          while (!done_mdio) begin
            @(posedge clk);
            if (!done_mdio && uio_oe[1]) begin
              mdc_hi = uio_out[1];
              // Rising edge of MDC: sample host MDIO
              if (!prev_mdc && mdc_hi) begin
                if (phase == 0) begin
                  if (uio_out[0] === 1'b1 && uio_oe[0] === 1'b1) begin
                    pre_ones = pre_ones + 1;
                    if (pre_ones == 32) begin
                      phase = 1;
                      bit_idx = 0;
                    end
                  end
                end else if (phase == 1) begin
                  cap_hdr = {cap_hdr[12:0], uio_out[0]};
                  bit_idx = bit_idx + 1;
                  if (bit_idx == 14) begin
                    phase = 2;
                    bit_idx = 0;
                  end
                end else if (phase == 2) begin
                  if (uio_oe[0] === 1'b0) ta_hiz_seen = 1;
                  bit_idx = bit_idx + 1;
                  if (bit_idx == 2) begin
                    phase = 3;
                    bit_idx = 0;
                  end
                end else if (phase == 3) begin
                  bit_idx = bit_idx + 1;
                  if (bit_idx == 16) phase = 4;
                end
              end
              // Falling edge of MDC: PHY drives TA=Z0 then 16-bit data
              if (prev_mdc && !mdc_hi) begin
                if (phase == 2 && bit_idx == 1) begin
                  mdio_drv_en  = 1'b1;
                  mdio_drv_val = 1'b0; // TA bit 1 = 0
                end else if (phase == 3 && bit_idx < 16) begin
                  mdio_drv_en  = 1'b1;
                  mdio_drv_val = mdio_phy_data[15 - bit_idx];
                end else if (phase == 4) begin
                  mdio_drv_en = 1'b0;
                end
              end
              prev_mdc = mdc_hi[0];
            end
          end
        end
      join

      check_eq("MDIO preamble ones", pre_ones, 32);
      check_eq("MDIO 14b hdr", cap_hdr, exp_hdr);
      check_eq("MDIO TA Hi-Z", ta_hiz_seen, 1);
      send_cmd(8'h17, 8'h00, 8'h00, 8'h00, 8'h00);
      ev0 = rsp_d1;
      send_cmd(8'h17, 8'h00, 8'h00, 8'h00, 8'h00);
      ev1 = rsp_d1;
      check_eq("MDIO RX HI", ev0, mdio_phy_data[15:8]);
      check_eq("MDIO RX LO", ev1, mdio_phy_data[7:0]);
      en_mdio_phy = 1'b0;
      $display("OK [3/7] IEEE 802.3 MDIO Read: pre=%0d hdr=0x%04x TA_HiZ=%0d data=0x%02x%02x",
               pre_ones, cap_hdr, ta_hiz_seen, ev0, ev1);
    end
  endtask

  // -------------------------------------------------------------------------
  // Protocol 4: Philips I2S 16-bit Stereo TX (1-BCLK WS-to-MSB delay)
  // -------------------------------------------------------------------------
  task automatic run_i2s_test;
    integer ilen, fifo_len, exp_l, exp_r;
    reg [15:0] dec_l, dec_r;
    reg        prev_bclk, prev_ws, active;
    integer    l_cnt, r_cnt, l_skip, r_skip;
    reg        done_i2s;
    begin
      ilen     = vec[594];
      fifo_len = vec[595];
      exp_l    = vec[596];
      exp_r    = vec[597];

      hard_reset();
      send_cmd(8'h22, 8'h00, 8'h00, 8'h07, 8'h00);
      load_slot(256, ilen);
      push_fifo_slot(536, fifo_len);

      dec_l = 16'd0;
      dec_r = 16'd0;
      l_cnt = 0;
      r_cnt = 0;
      l_skip = 0;
      r_skip = 0;
      prev_bclk = 1'b0;
      prev_ws   = 1'b0;
      active    = 1'b0;
      done_i2s  = 1'b0;

      fork
        begin
          send_cmd(8'h14, 8'h00, 8'h00, 8'h00, 8'h00);
          wait_for_done(3000);
          done_i2s = 1'b1;
        end
        begin
          while (!done_i2s) begin
            @(posedge clk);
            if (!done_i2s && uio_oe[2:0] === 3'b111) begin
              if (!active) begin
                active    = 1'b1;
                prev_bclk = uio_out[1];
                prev_ws   = uio_out[2];
              end else begin
                if (!prev_bclk && uio_out[1]) begin
                  if (uio_out[2] === 1'b0) begin
                    if (l_skip == 0) begin
                      l_skip = 1; // Philips I2S 1-BCLK WS-to-MSB delay
                    end else if (l_cnt < 16) begin
                      dec_l = {dec_l[14:0], uio_out[0]};
                      l_cnt = l_cnt + 1;
                    end
                  end else begin
                    if (prev_ws === 1'b0) begin
                      r_skip = 1; // First BCLK rising after WS->1 is dummy slot
                    end else if (r_skip == 1 && r_cnt < 16) begin
                      dec_r = {dec_r[14:0], uio_out[0]};
                      r_cnt = r_cnt + 1;
                    end
                  end
                  prev_ws = uio_out[2];
                end
                prev_bclk = uio_out[1];
              end
            end
          end
        end
      join

      check_eq("I2S left bits", l_cnt, 16);
      check_eq("I2S right bits", r_cnt, 16);
      check_eq("I2S left word", dec_l, exp_l);
      check_eq("I2S right word", dec_r, exp_r);
      $display("OK [4/7] Philips I2S 16b stereo: L=0x%04x R=0x%04x (1-BCLK delay verified)", dec_l, dec_r);
    end
  endtask

  // -------------------------------------------------------------------------
  // Protocol 5: WS2812B 1-Wire RGB LED (24-bit GRB + >=50 us reset)
  // -------------------------------------------------------------------------
  task automatic run_ws2812b_test;
    integer wlen, fifo_len;
    reg [23:0] exp_grb, dec_grb;
    integer pulse_cnt, hi_cyc, lo_cyc, rst_cyc;
    integer min_t0h, max_t0h, min_t1h, max_t1h;
    reg     done_ws;
    begin
      wlen     = vec[598];
      fifo_len = vec[599];
      exp_grb  = {vec[600][7:0], vec[601][7:0], vec[602][7:0]};

      hard_reset();
      // uio[7] scratch internal loopback; uio[0] external LED DIN
      send_cmd(8'h22, 8'h00, 8'h00, 8'h81, 8'h00);
      send_cmd(8'h22, 8'h01, 8'h80, 8'h00, 8'h00);
      load_slot(320, wlen);
      push_fifo_slot(544, fifo_len);

      dec_grb   = 24'd0;
      pulse_cnt = 0;
      rst_cyc   = 0;
      min_t0h   = 9999; max_t0h = 0;
      min_t1h   = 9999; max_t1h = 0;
      done_ws   = 1'b0;

      fork
        begin
          send_cmd(8'h14, 8'h00, 8'h00, 8'h00, 8'h00);
          wait_for_done(10000);
          done_ws = 1'b1;
        end
        begin
          while (pulse_cnt < 24 && !done_ws) begin
            // Wait for rising edge on DIN (uio_out[0])
            while (!(uio_oe[0] === 1'b1 && uio_out[0] === 1'b1) && !done_ws) @(posedge clk);
            if (!done_ws) begin
              hi_cyc = 0;
              while (uio_out[0] === 1'b1 && !done_ws) begin
                hi_cyc = hi_cyc + 1;
                @(posedge clk);
              end
              lo_cyc = 0;
              while (uio_out[0] === 1'b0 && uio_oe[0] === 1'b1 && !done_ws) begin
                lo_cyc = lo_cyc + 1;
                @(posedge clk);
              end
              if (hi_cyc >= 32 && hi_cyc <= 48) begin // T1H = 640..960 ns
                dec_grb = {dec_grb[22:0], 1'b1};
                if (hi_cyc < min_t1h) min_t1h = hi_cyc;
                if (hi_cyc > max_t1h) max_t1h = hi_cyc;
                if (pulse_cnt < 23 && (lo_cyc < 15 || lo_cyc > 30)) begin
                  $display("FAIL: WS2812B bit %0d T1L=%0d cyc out of spec (300..600ns)", pulse_cnt, lo_cyc);
                  fail_cnt = fail_cnt + 1;
                end
              end else if (hi_cyc >= 12 && hi_cyc <= 28) begin // T0H = 240..560 ns
                dec_grb = {dec_grb[22:0], 1'b0};
                if (hi_cyc < min_t0h) min_t0h = hi_cyc;
                if (hi_cyc > max_t0h) max_t0h = hi_cyc;
                if (pulse_cnt < 23 && (lo_cyc < 35 || lo_cyc > 50)) begin
                  $display("FAIL: WS2812B bit %0d T0L=%0d cyc out of spec (700..1000ns)", pulse_cnt, lo_cyc);
                  fail_cnt = fail_cnt + 1;
                end
              end else begin
                $display("FAIL: WS2812B bit %0d invalid high width %0d cyc", pulse_cnt, hi_cyc);
                fail_cnt = fail_cnt + 1;
              end
              if (pulse_cnt == 23) rst_cyc = lo_cyc;
              pulse_cnt = pulse_cnt + 1;
            end
          end
        end
      join

      check_eq("WS2812B pulses", pulse_cnt, 24);
      check_eq("WS2812B GRB", dec_grb, exp_grb);
      if (rst_cyc < 2500) begin
        $display("FAIL: WS2812B reset pulse %0d cyc < 2500 (50 us)", rst_cyc);
        fail_cnt = fail_cnt + 1;
      end
      $display("OK [5/7] WS2812B GRB=0x%06x T0H=%0d..%0dns T1H=%0d..%0dns RST=%0dus",
               dec_grb, min_t0h * 20, max_t0h * 20, min_t1h * 20, max_t1h * 20, (rst_cyc * 20) / 1000);
    end
  endtask

  // -------------------------------------------------------------------------
  // Protocol 6: Quad-SPI 4-bit Nibble TX/RX
  // -------------------------------------------------------------------------
  task automatic run_qspi_test;
    integer qlen;
    reg [7:0] exp_tx, cap_tx, got_rx;
    reg       prev_sclk, done_q;
    integer   edge_idx;
    begin
      qlen         = vec[603];
      exp_tx       = vec[604][7:0];
      qspi_rx_byte = 8'hC9;

      hard_reset();
      en_qspi_tgt = 1'b1;
      qspi_drv_en = 1'b0;
      send_cmd(8'h22, 8'h00, 8'h00, 8'h3F, 8'h00);
      load_slot(384, qlen);

      cap_tx    = 8'h00;
      prev_sclk = 1'b0;
      edge_idx  = 0;
      done_q    = 1'b0;

      fork
        begin
          send_cmd(8'h14, 8'h00, 8'h00, 8'h00, 8'h00);
          wait_for_done(2000);
          done_q = 1'b1;
        end
        begin
          while (!done_q) begin
            @(posedge clk);
            if (!done_q && uio_oe[4] === 1'b1 && uio_out[4] === 1'b0) begin
              if (!prev_sclk && uio_out[5] === 1'b1) begin
                if (edge_idx == 0)      cap_tx[7:4] = uio_out[3:0];
                else if (edge_idx == 1) cap_tx[3:0] = uio_out[3:0];
                edge_idx = edge_idx + 1;
              end
              if (prev_sclk && uio_out[5] === 1'b0) begin
                if (edge_idx == 3) begin
                  qspi_drv_en  = 1'b1;
                  qspi_drv_val = qspi_rx_byte[7:4];
                end else if (edge_idx == 4) begin
                  qspi_drv_en  = 1'b1;
                  qspi_drv_val = qspi_rx_byte[3:0];
                end else if (edge_idx >= 5) begin
                  qspi_drv_en = 1'b0;
                end
              end
              prev_sclk = uio_out[5];
            end
          end
        end
      join

      check_eq("QSPI TX byte", cap_tx, exp_tx);
      send_cmd(8'h17, 8'h00, 8'h00, 8'h00, 8'h00);
      got_rx = rsp_d1;
      check_eq("QSPI RX byte", got_rx, qspi_rx_byte);
      en_qspi_tgt = 1'b0;
      $display("OK [6/7] Quad-SPI nibble: TX=0x%02x RX=0x%02x (4-bit wide)", cap_tx, got_rx);
    end
  endtask

  // -------------------------------------------------------------------------
  // Protocol 7: SPI + Hardware CRC-16-CCITT (poly 0x1021, init 0xFFFF)
  // -------------------------------------------------------------------------
  task automatic run_crc16_test;
    integer clen, fifo_len;
    reg [15:0] exp_crc16, hw_res, sw_crc;
    reg [7:0]  exp_pay [0:3];
    reg [7:0]  cap_bytes [0:5];
    integer    i, bcnt, bit_cnt;
    reg        prev_sclk, done_c, fb;
    begin
      clen      = vec[605];
      fifo_len  = vec[606];
      exp_crc16 = vec[607];
      for (i = 0; i < 4; i = i + 1) exp_pay[i] = vec[608 + i][7:0];

      hard_reset();
      send_cmd(8'h22, 8'h00, 8'h00, 8'h07, 8'h00);
      // Configure HW CRC-16-CCITT on TX: rx_lsb=0, crc_mode=2, crc_on_rx=0, poly=0x1021, seed=0xFFFF
      send_cmd(8'h27, 8'h00, 8'h04, 8'h21, 8'h10);
      send_cmd(8'h27, 8'h01, 8'hFF, 8'hFF, 8'h00);
      load_slot(448, clen);
      push_fifo_slot(552, fifo_len);

      for (i = 0; i < 6; i = i + 1) cap_bytes[i] = 8'h00;
      bcnt      = 0;
      bit_cnt   = 0;
      prev_sclk = 1'b0;
      done_c    = 1'b0;

      fork
        begin
          send_cmd(8'h14, 8'h00, 8'h00, 8'h00, 8'h00);
          wait_for_done(3000);
          done_c = 1'b1;
        end
        begin
          while (!done_c) begin
            @(posedge clk);
            if (!done_c && uio_oe[2] === 1'b1 && uio_out[2] === 1'b0) begin
              if (!prev_sclk && uio_out[1] === 1'b1 && bcnt < 6) begin
                cap_bytes[bcnt] = {cap_bytes[bcnt][6:0], uio_out[0]};
                bit_cnt = bit_cnt + 1;
                if (bit_cnt == 8) begin
                  bit_cnt = 0;
                  bcnt = bcnt + 1;
                end
              end
              prev_sclk = uio_out[1];
            end
          end
        end
      join

      check_eq("CRC16 byte count", bcnt, 6);
      for (i = 0; i < 4; i = i + 1) begin
        check_eq("CRC16 payload", cap_bytes[i], exp_pay[i]);
      end
      check_eq("CRC16 HI", cap_bytes[4], exp_crc16[15:8]);
      check_eq("CRC16 LO", cap_bytes[5], exp_crc16[7:0]);
      // Independent CRC-16-CCITT check over all 6 wire bytes must leave 0x0000
      sw_crc = 16'hFFFF;
      for (i = 0; i < 6; i = i + 1) begin
        sw_crc = sw_crc ^ {cap_bytes[i], 8'h00};
        for (bit_cnt = 0; bit_cnt < 8; bit_cnt = bit_cnt + 1) begin
          fb = sw_crc[15];
          sw_crc = fb ? ((sw_crc << 1) ^ 16'h1021) : (sw_crc << 1);
        end
      end
      check_eq("CRC16 wire residue", sw_crc, 16'h0000);
      // Read on-chip crc_reg_o via OP_CFG_CRC_RX(arg0=2)
      send_cmd(8'h27, 8'h02, 8'h00, 8'h00, 8'h00);
      hw_res = {rsp_d2, rsp_d1};
      check_eq("CRC16 HW residue", hw_res, 16'h0000);
      $display("OK [7/7] SPI+CRC16-CCITT: wire_crc=0x%02x%02x exp=0x%04x hw_res=0x%04x sw_res=0x%04x",
               cap_bytes[4], cap_bytes[5], exp_crc16, hw_res, sw_crc);
    end
  endtask

  initial begin
    fail_cnt   = 0;
    req_id_ctr = 8'd1;
    if (!$value$plusargs("VEC=%s", vec_path)) begin
      vec_path = "test/postfab_vectors.hex";
    end
    $readmemh(vec_path, vec);

    run_usb_ls_test();
    run_can20a_test();
    run_mdio_test();
    run_i2s_test();
    run_ws2812b_test();
    run_qspi_test();
    run_crc16_test();

    if (fail_cnt == 0) begin
      $display("PASS: postfab 7/7 stretch protocols verified on frozen v3.1-final silicon (USB-LS, CAN2.0A, MDIO, I2S, WS2812B, QSPI, CRC16)");
      $finish;
    end else begin
      $display("FAIL: postfab stretch protocols had %0d error(s)", fail_cnt);
      $fatal(1);
    end
  end

endmodule
`default_nettype wire
