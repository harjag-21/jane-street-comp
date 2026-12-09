/* SPDX-License-Identifier: Apache-2.0 */
`timescale 1ns/1ps
`default_nettype none

// End-to-end testbench for the Artix-7 FPGA wrapper (`tt_artix7_top.v`):
// verifies 100->50 MHz clock divider, UART PING_INFO frame over uart_rx/uart_tx,
// status LEDs (`uo_out[7:1]`), and bidirectional tri-state open-drain PMOD pads.
module tb_fpga_artix7;
  localparam integer CLKS_PER_BIT = 8;
  localparam integer BIT_100M_CLKS = 2 * CLKS_PER_BIT; // 50 MHz core = 100 MHz / 2

  reg        clk_100mhz = 1'b0;
  reg        rst_btn_n  = 1'b0;
  reg        uart_rx    = 1'b1;
  reg  [1:0] sw_baud_sel = 2'b00;
  reg        sw_fast_baud = 1'b0;
  reg        ext_trig     = 1'b0;
  wire       uart_tx;
  wire [6:0] status_leds;
  tri1 [7:0] pmod_uio;

  always #5 clk_100mhz = ~clk_100mhz;

  tt_artix7_top #(
      .CLKS_PER_BIT(CLKS_PER_BIT)
  ) dut (
      .clk_100mhz  (clk_100mhz),
      .rst_btn_n   (rst_btn_n),
      .uart_rx     (uart_rx),
      .sw_baud_sel (sw_baud_sel),
      .sw_fast_baud(sw_fast_baud),
      .ext_trig    (ext_trig),
      .uart_tx     (uart_tx),
      .status_leds (status_leds),
      .pmod_uio    (pmod_uio)
  );

  function automatic [7:0] crc8_07_step(input [7:0] cur, input [7:0] b);
    integer k;
    reg [7:0] c;
    begin
      c = cur ^ b;
      for (k = 0; k < 8; k = k + 1) begin
        c = c[7] ? ((c << 1) ^ 8'h07) : (c << 1);
      end
      crc8_07_step = c;
    end
  endfunction

  task automatic send_byte(input [7:0] b);
    integer k;
    begin
      uart_rx = 1'b0;
      repeat (BIT_100M_CLKS) @(posedge clk_100mhz);
      for (k = 0; k < 8; k = k + 1) begin
        uart_rx = b[k];
        repeat (BIT_100M_CLKS) @(posedge clk_100mhz);
      end
      uart_rx = 1'b1;
      repeat (BIT_100M_CLKS) @(posedge clk_100mhz);
    end
  endtask

  task automatic recv_byte(output [7:0] b, output ok);
    integer k;
    integer wait_c;
    begin
      ok = 1'b0;
      b  = 8'h00;
      wait_c = 0;
      while ((uart_tx !== 1'b0) && (wait_c < 4096)) begin
        @(posedge clk_100mhz);
        wait_c = wait_c + 1;
      end
      if (uart_tx === 1'b0) begin
        ok = 1'b1;
        repeat (BIT_100M_CLKS + (BIT_100M_CLKS / 2)) @(posedge clk_100mhz);
        for (k = 0; k < 8; k = k + 1) begin
          b[k] = uart_tx;
          repeat (BIT_100M_CLKS) @(posedge clk_100mhz);
        end
      end
    end
  endtask

  reg [7:0] tx_frame [0:7];
  reg [7:0] rx_frame [0:7];
  reg [15:0] test_prog [0:2];
  reg [7:0] exp_crc, exp_sum;
  integer pi;

  task automatic xfer_frame(
      input [7:0] op, input [7:0] rid,
      input [7:0] a0, input [7:0] a1, input [7:0] a2, input [7:0] a3
  );
    reg [7:0] crc;
    reg       ok0, ok1, ok2, ok3, ok4, ok5, ok6, ok7;
    begin
      tx_frame[0] = 8'hA5;
      tx_frame[1] = op;
      tx_frame[2] = rid;
      tx_frame[3] = a0;
      tx_frame[4] = a1;
      tx_frame[5] = a2;
      tx_frame[6] = a3;
      crc = crc8_07_step(8'h00, tx_frame[0]);
      crc = crc8_07_step(crc, tx_frame[1]);
      crc = crc8_07_step(crc, tx_frame[2]);
      crc = crc8_07_step(crc, tx_frame[3]);
      crc = crc8_07_step(crc, tx_frame[4]);
      crc = crc8_07_step(crc, tx_frame[5]);
      crc = crc8_07_step(crc, tx_frame[6]);
      tx_frame[7] = crc;

      fork
        begin
          send_byte(tx_frame[0]);
          send_byte(tx_frame[1]);
          send_byte(tx_frame[2]);
          send_byte(tx_frame[3]);
          send_byte(tx_frame[4]);
          send_byte(tx_frame[5]);
          send_byte(tx_frame[6]);
          send_byte(tx_frame[7]);
        end
        begin
          recv_byte(rx_frame[0], ok0);
          recv_byte(rx_frame[1], ok1);
          recv_byte(rx_frame[2], ok2);
          recv_byte(rx_frame[3], ok3);
          recv_byte(rx_frame[4], ok4);
          recv_byte(rx_frame[5], ok5);
          recv_byte(rx_frame[6], ok6);
          recv_byte(rx_frame[7], ok7);
        end
      join
      repeat (BIT_100M_CLKS) @(posedge clk_100mhz);
      if (!(ok0 && ok1 && ok2 && ok3 && ok4 && ok5 && ok6 && ok7)) begin
        $display("FAIL FPGA wrapper UART timeout");
        $finish_and_return(1);
      end
      if ((rx_frame[0] !== 8'h5A) || (rx_frame[2] !== 8'h00)) begin
        $display("FAIL FPGA wrapper bad response hdr=%02x st=%02x", rx_frame[0], rx_frame[2]);
        $finish_and_return(1);
      end
    end
  endtask

  initial begin
    rst_btn_n = 1'b1;
    #2;
    rst_btn_n = 1'b0;
    repeat (12) @(posedge clk_100mhz);
    rst_btn_n = 1'b1;
    repeat (12) @(posedge clk_100mhz);

    // Check weak pullup on idle Hi-Z PMOD pads
    if ((pmod_uio[0] !== 1'b1) || (pmod_uio[1] !== 1'b1)) begin
      $display("FAIL idle pullup check pmod=%02x", pmod_uio);
      $finish_and_return(1);
    end

    // PING_INFO (0x10, arg0=0 and arg0=1 v3 telemetry)
    xfer_frame(8'h10, 8'h01, 8'h00, 8'h00, 8'h00, 8'h00);
    if ((rx_frame[4] !== 8'd64) || (rx_frame[5] !== 8'd8) || (rx_frame[6][7:4] !== 4'hF)) begin
      $display("FAIL PING_INFO(0) depth=%0d ev=%0d flags=%02x", rx_frame[4], rx_frame[5], rx_frame[6]);
      $finish_and_return(1);
    end
    xfer_frame(8'h10, 8'h09, 8'h01, 8'h00, 8'h00, 8'h00);
    if ((rx_frame[3] !== 8'h03) || (rx_frame[4] !== 8'd2) || (rx_frame[5] !== 8'd8)) begin
      $display("FAIL PING_INFO(1) ver=%02x lanes=%0d txfifo=%0d", rx_frame[3], rx_frame[4], rx_frame[5]);
      $finish_and_return(1);
    end

    // Load 3-word open-drain pull-low program: OUT 0x00; OE 0x01; HALT 1 (keeps OE driven)
    test_prog[0] = 16'h1000;
    test_prog[1] = 16'h2001;
    test_prog[2] = 16'hA001;
    exp_crc = 8'h00;
    exp_sum = 8'h00;
    for (pi = 0; pi < 3; pi = pi + 1) begin
      exp_crc = crc8_07_step(exp_crc, test_prog[pi][7:0]);
      exp_crc = crc8_07_step(exp_crc, test_prog[pi][15:8]);
      exp_sum = exp_sum + test_prog[pi][7:0] + test_prog[pi][15:8];
    end
    xfer_frame(8'h11, 8'h02, 8'd3, exp_crc, exp_sum, 8'h00); // OP_BEGIN_LOAD
    for (pi = 0; pi < 3; pi = pi + 1) begin
      xfer_frame(8'h12, 8'h03 + pi[7:0], pi[7:0], test_prog[pi][7:0], test_prog[pi][15:8], 8'h00);
    end
    xfer_frame(8'h13, 8'h06, 8'h00, 8'h00, 8'h00, 8'h00); // OP_COMMIT_LOAD
    if (status_leds[1] !== 1'b1) begin // uo_out[2] = prog_valid -> status_leds[1]
      $display("FAIL status_leds prog_valid not set (%b)", status_leds);
      $finish_and_return(1);
    end

    // Run trial -> pmod_uio[0] driven low while pmod_uio[1] stays pulled up
    xfer_frame(8'h14, 8'h07, 8'h00, 8'h00, 8'h00, 8'h00); // OP_START
    repeat (40) @(posedge clk_100mhz);
    if ((pmod_uio[0] !== 1'b0) || (pmod_uio[1] !== 1'b1)) begin
      $display("FAIL PMOD driven state pmod=%02x", pmod_uio);
      $finish_and_return(1);
    end

    // Host HALT clears uio_oe -> pmod_uio[0] releases cleanly back to pull-up 1
    xfer_frame(8'h15, 8'h08, 8'h00, 8'h00, 8'h00, 8'h00); // OP_HALT
    if (pmod_uio[0] !== 1'b1) begin
      $display("FAIL PMOD tri-state release after OP_HALT pmod=%02x", pmod_uio);
      $finish_and_return(1);
    end

    $display("PASS: Artix-7 FPGA top wrapper 100->50 MHz clock, UART PING_INFO, status LEDs, and tri-state PMOD pads verified");
    $finish;
  end
endmodule
`default_nettype wire
