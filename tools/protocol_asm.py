# SPDX-License-Identifier: Apache-2.0
"""Assembler and UART loader frame helpers for the v1 programmable protocol engine."""

from __future__ import annotations

import argparse
import json
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

PROG_DEPTH = 64

OPCODES: Dict[str, int] = {
    "NOP": 0x0,
    "OUT": 0x1,
    "OE": 0x2,
    "WAIT": 0x3,
    "SAMPLE": 0x4,
    "JZ": 0x5,
    "JMP": 0x6,
    "LOOP": 0x7,
    "SETCOUNT": 0x8,
    "MARK": 0x9,
    "HALT": 0xA,
    "OUT_SAMPLE": 0xB,
    "WAIT_PARAM": 0xC,
    "WAIT_PARAM2": 0xC,
    "WAIT_EDGE": 0xD,
    "TX": 0xE,
    "LD_TX": 0xE,
    "LD_TX_OD": 0xE,
    "SHIFT_TX": 0xE,
    "CMP_EQ": 0xE,
    "WAIT_EDGE_GUARD": 0xE,
    "LD_TX_FIFO": 0xE,
    "CRC_CLR_0": 0xE,
    "CRC_CLR_F": 0xE,
    "CRC_TO_TX_LO": 0xE,
    "CRC_TO_TX_LO_OD": 0xE,
    "CRC_TO_TX_HI": 0xE,
    "CRC_CMP_SAMPLE": 0xE,
    "LFSR_STEP": 0xE,
    "CRC_TO_TX_LO_LSB": 0xE,
    "WAIT_LFSR": 0xE,
    "MBOX_SEND_SAMPLE": 0xE,
    "MBOX_SEND_TX": 0xE,
    "MBOX_PEEK": 0xE,
    "MBOX_RECV_SAMPLE": 0xE,
    "MBOX_RECV_TX": 0xE,
    "TRIG_PEER": 0xE,
    "WAIT_PEER_TRIG": 0xE,
    "WAIT_EXT_TRIG": 0xE,
}

EXT_SYS_SIMPLE_OPS: Dict[str, Tuple[int, str]] = {
    "CRC_CLR_0": (0x610, "-"),
    "CRC_CLR_F": (0x611, "-"),
    "CRC_TO_TX_LO": (0x612, "-"),
    "CRC_TO_TX_LO_OD": (0x613, "-"),
    "CRC_TO_TX_HI": (0x614, "-"),
    "CRC_CMP_SAMPLE": (0x615, "-"),
    "LFSR_STEP": (0x616, "-"),
    "CRC_TO_TX_LO_LSB": (0x617, "-"),
    "MBOX_SEND_SAMPLE": (0x620, "-"),
    "MBOX_SEND_TX": (0x621, "-"),
    "MBOX_PEEK": (0x622, "-"),
    "MBOX_RECV_SAMPLE": (0x623, "-"),
    "TRIG_PEER": (0x628, "-"),
    "WAIT_PEER_TRIG": (0x629, "p1"),
    "WAIT_EXT_TRIG": (0x62A, "p1"),
}

EXT_SYS_VALID_SUBS = frozenset([0x00, 0x01, 0x02, 0x03, *range(0x10, 0x2B)])


def is_illegal_word(word: int) -> bool:
    """Return True iff 16-bit word triggers immediate ENG_FAULT / Hi-Z on protocol_sequencer."""
    w = word & 0xFFFF
    op = (w >> 12) & 0xF
    imm = w & 0xFFF
    if op == 0xF:
        return True
    if op == 0xE and ((imm >> 11) & 1) == 0:
        sub = (imm >> 8) & 0x7
        if sub == 4:
            return True
        if sub == 6 and (imm & 0xFF) not in EXT_SYS_VALID_SUBS:
            return True
    return False

UART_OP_PING_INFO = 0x10
UART_OP_BEGIN_LOAD = 0x11
UART_OP_WRITE_WORD = 0x12
UART_OP_COMMIT_LOAD = 0x13
UART_OP_START = 0x14
UART_OP_HALT = 0x15
UART_OP_READ_STATUS = 0x16
UART_OP_POP_EVENT = 0x17
UART_OP_READ_CYCLE_CNT = 0x18
UART_OP_PATCH_WORD = 0x19
UART_OP_CFG_SCAN = 0x1A
UART_OP_START_SCAN = 0x1B
UART_OP_READ_SCAN_STATUS = 0x1C
UART_OP_READ_SCAN_FAIL = 0x1D
UART_OP_SET_CTRL = 0x1E
UART_OP_CFG_SCAN_2D = 0x1F
UART_OP_START_SCAN_2D = 0x20
UART_OP_READ_SCAN_2D = 0x21
UART_OP_SET_LANE_CFG = 0x22
UART_OP_START_DUAL = 0x23
UART_OP_CFG_BER_SCAN = 0x24
UART_OP_START_BER_SCAN = 0x25
UART_OP_TX_FIFO = 0x26
UART_OP_CFG_CRC_RX = 0x27

STOP_REASON_NAMES = {
    0: "NONE",
    1: "HALT_INSN",
    2: "ILLEGAL_OP",
    3: "CMD_HALT",
    4: "CYCLE_LIMIT",
}


def crc8_07(data: Sequence[int]) -> int:
    """Compute CRC-8 (poly 0x07, init 0x00, non-reflected)."""
    crc = 0
    for byte in data:
        crc ^= byte & 0xFF
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if (crc & 0x80) else (crc << 1) & 0xFF
    return crc


def program_checksums(words: Sequence[int]) -> Tuple[int, int]:
    """Return (crc8, sum8) over little-endian byte stream of 16-bit words."""
    raw: List[int] = []
    for w in words:
        raw.append(w & 0xFF)
        raw.append((w >> 8) & 0xFF)
    return crc8_07(raw), sum(raw) & 0xFF


def make_uart_request(
    opcode: int,
    req_id: int = 1,
    arg0: int = 0,
    arg1: int = 0,
    arg2: int = 0,
    arg3: int = 0,
    bad_crc: bool = False,
) -> List[int]:
    frame = [
        0xA5,
        opcode & 0xFF,
        req_id & 0xFF,
        arg0 & 0xFF,
        arg1 & 0xFF,
        arg2 & 0xFF,
        arg3 & 0xFF,
    ]
    frame.append(crc8_07(frame) ^ (1 if bad_crc else 0))
    return frame


def insn(op: str, imm: int) -> int:
    name = op.upper()
    code = OPCODES[name]
    if not (0 <= imm <= 0xFFF):
        raise ValueError(f"12-bit immediate out of range for {op}: {imm}")
    if name == "LD_TX_OD" and (imm & 0xC00) == 0:
        imm = imm | (1 << 9)
    return ((code & 0xF) << 12) | (imm & 0xFFF)


def _parse_int(token: str, labels: Dict[str, int]) -> int:
    if token in labels:
        return labels[token]
    return int(token, 0)


def assemble(lines: Iterable[str]) -> List[int]:
    """Assemble mnemonic lines with optional `label:` definitions into 16-bit words."""
    cleaned: List[str] = []
    labels: Dict[str, int] = {}

    for raw_line in lines:
        line = raw_line.split(";", 1)[0].split("#", 1)[0].strip()
        if not line:
            continue
        while ":" in line:
            lbl, rest = line.split(":", 1)
            lbl = lbl.strip()
            if not lbl:
                raise ValueError(f"Empty label in line: {raw_line!r}")
            if lbl in labels:
                raise ValueError(f"Duplicate label {lbl!r}")
            labels[lbl] = len(cleaned)
            line = rest.strip()
            if not line:
                break
        if line:
            cleaned.append(line)

    words: List[int] = []
    for pc, line in enumerate(cleaned):
        parts = [p.strip() for p in line.replace(",", " ").split() if p.strip()]
        mnem = parts[0].upper()
        args = parts[1:]

        if mnem == "NOP":
            words.append(insn("NOP", 0))
        elif mnem in ("OUT", "OE"):
            val = _parse_int(args[0], labels)
            words.append(insn(mnem, val & 0xFF))
        elif mnem == "WAIT":
            cycles_minus_1 = _parse_int(args[0], labels)
            words.append(insn("WAIT", cycles_minus_1))
        elif mnem == "WAIT_PARAM":
            offset = _parse_int(args[0], labels) if args else 0
            words.append(insn("WAIT_PARAM", offset & 0xFF))
        elif mnem == "WAIT_PARAM2":
            offset = _parse_int(args[0], labels) if args else 0
            words.append(insn("WAIT_PARAM", (1 << 8) | (offset & 0xFF)))
        elif mnem == "WAIT_EDGE":
            pol = _parse_int(args[0], labels) & 0x1
            pin = _parse_int(args[1], labels) & 0x7
            max_wait = (_parse_int(args[2], labels) & 0xFF) if len(args) > 2 else 0
            words.append(insn("WAIT_EDGE", (pol << 11) | (pin << 8) | max_wait))
        elif mnem == "SAMPLE":
            pin = _parse_int(args[0], labels) & 0x7
            no_shift = (_parse_int(args[1], labels) & 0x1) if len(args) > 1 else 0
            words.append(insn("SAMPLE", (no_shift << 11) | pin))
        elif mnem == "OUT_SAMPLE":
            val = _parse_int(args[0], labels) & 0xFF
            pin = _parse_int(args[1], labels) & 0x7
            no_shift = (_parse_int(args[2], labels) & 0x1) if len(args) > 2 else 0
            words.append(insn("OUT_SAMPLE", (no_shift << 11) | (pin << 8) | val))
        elif mnem in ("JZ", "JMP"):
            addr = _parse_int(args[0], labels)
            if not (0 <= addr < PROG_DEPTH):
                raise ValueError(f"Jump target out of range at PC {pc}: {addr}")
            words.append(insn(mnem, addr))
        elif mnem == "LOOP":
            ctr = _parse_int(args[0], labels) & 0x1
            addr = _parse_int(args[1], labels)
            if not (0 <= addr < PROG_DEPTH):
                raise ValueError(f"Loop target out of range at PC {pc}: {addr}")
            words.append(insn("LOOP", (ctr << 8) | addr))
        elif mnem == "SETCOUNT":
            ctr = _parse_int(args[0], labels) & 0x1
            cnt = _parse_int(args[1], labels) & 0xFF
            words.append(insn("SETCOUNT", (ctr << 8) | cnt))
        elif mnem == "MARK":
            tag = _parse_int(args[0], labels) & 0xFF
            use_sample = (_parse_int(args[1], labels) & 0x1) if len(args) > 1 else 0
            words.append(insn("MARK", (use_sample << 8) | tag))
        elif mnem == "MARK_SAMPLE":
            words.append(insn("MARK", 0x100))
        elif mnem == "HALT":
            keep_oe = (_parse_int(args[0], labels) & 0x1) if args else 0
            words.append(insn("HALT", keep_oe))
        elif mnem in ("LD_TX", "LD_TX_OD"):
            val = _parse_int(args[0], labels) & 0xFF
            lsb_first = (_parse_int(args[1], labels) & 0x1) if len(args) > 1 else 0
            od_bit = 1 if mnem == "LD_TX_OD" else 0
            words.append(insn("TX", (od_bit << 9) | (lsb_first << 8) | val))
        elif mnem == "SHIFT_TX":
            tx_pin = _parse_int(args[0], labels) & 0x7
            rx_pin = (_parse_int(args[1], labels) & 0x7) if len(args) > 1 else tx_pin
            clk_pin = (_parse_int(args[2], labels) & 0x7) if len(args) > 2 else tx_pin
            clk_val = (_parse_int(args[3], labels) & 0x1) if len(args) > 3 else 0
            do_shift = (_parse_int(args[4], labels) & 0x1) if len(args) > 4 else 1
            imm = (
                (1 << 11)
                | (do_shift << 10)
                | (clk_val << 9)
                | (clk_pin << 6)
                | (rx_pin << 3)
                | tx_pin
            )
            words.append(insn("TX", imm))
        elif mnem == "CMP_EQ":
            val = _parse_int(args[0], labels) & 0xFF
            words.append(insn("TX", 0x500 | val))
        elif mnem == "WAIT_EDGE_GUARD":
            gpol = _parse_int(args[0], labels) & 0x1
            gpin = _parse_int(args[1], labels) & 0x7
            epol = _parse_int(args[2], labels) & 0x1
            epin = _parse_int(args[3], labels) & 0x7
            words.append(insn("TX", 0x700 | (gpol << 7) | (gpin << 4) | (epol << 3) | epin))
        elif mnem in ("LD_TX_FIFO", "MBOX_RECV_TX"):
            lsb = (_parse_int(args[0], labels) & 0x1) if len(args) > 0 else 0
            od = (_parse_int(args[1], labels) & 0x1) if len(args) > 1 else 0
            base = 0x600 if mnem == "LD_TX_FIFO" else 0x624
            words.append(insn("TX", base | (od << 1) | lsb))
        elif mnem == "WAIT_LFSR":
            mbits = (_parse_int(args[0], labels) & 0x7) if args else 0
            words.append(insn("TX", 0x618 | mbits))
        elif mnem in EXT_SYS_SIMPLE_OPS:
            words.append(insn("TX", EXT_SYS_SIMPLE_OPS[mnem][0]))
        else:
            raise ValueError(f"Unknown mnemonic at PC {pc}: {mnem!r}")

    if len(words) > PROG_DEPTH:
        raise ValueError(f"Program length {len(words)} exceeds {PROG_DEPTH} words")
    return words


def build_uart_tx_program(byte_val: int, bit_cycles: int = 8, pin: int = 0) -> List[int]:
    """Build an 8N1 UART TX program on `uio[pin]`."""
    if bit_cycles < 2:
        raise ValueError("bit_cycles must be >= 2")
    mask = 1 << pin
    wait_n = bit_cycles - 2  # OUT (1) + WAIT (bit_cycles - 2 + 1) = bit_cycles
    lines = [
        f"OUT 0x{mask:02x}",
        f"OE  0x{mask:02x}",
        f"WAIT {wait_n}",
        "OUT 0x00",          # start bit
        f"WAIT {wait_n}",
    ]
    for bit in range(8):
        val = mask if ((byte_val >> bit) & 1) else 0
        lines.append(f"OUT 0x{val:02x}")
        lines.append(f"WAIT {wait_n}")
    lines += [
        f"OUT 0x{mask:02x}",  # stop bit
        f"WAIT {wait_n}",
        "HALT 0",
    ]
    return assemble(lines)


def build_uart_tx_multibyte_program(
    bytes_seq: Sequence[int],
    bit_cycles: int = 8,
    pin: int = 0,
    lsb_first: bool = True,
) -> Tuple[List[int], List[int]]:
    """Build a multi-byte 8N1 UART TX program using `LD_TX` + `SHIFT_TX` loops, returning (words, ld_tx_addrs)."""
    if not bytes_seq:
        raise ValueError("bytes_seq must be non-empty")
    if bit_cycles < 3:
        raise ValueError("bit_cycles must be >= 3 for looped UART TX")
    mask = 1 << pin
    wait_idle = bit_cycles - 2
    wait_loop = bit_cycles - 3  # 1 (OUT/SHIFT_TX) + (bit_cycles - 2) (WAIT) + 1 (SETCOUNT/LOOP) = bit_cycles
    lsb_flag = 1 if lsb_first else 0

    lines: List[str] = [
        f"OUT 0x{mask:02x}",
        f"OE  0x{mask:02x}",
        f"WAIT {wait_idle}",
    ]
    ld_tx_addrs: List[int] = []
    for idx, b in enumerate(bytes_seq):
        ld_tx_addrs.append(3 + idx * 9)
        lines += [
            f"LD_TX 0x{b & 0xFF:02x}, {lsb_flag}",
            "OUT 0x00",
            f"WAIT {wait_loop}",
            "SETCOUNT 0, 8",
            f"uart_mb_loop_{idx}:",
            f"SHIFT_TX {pin}, {pin}, {pin}, 0, 1",
            f"WAIT {wait_loop}",
            f"LOOP 0, uart_mb_loop_{idx}",
            f"OUT 0x{mask:02x}",
            f"WAIT {wait_idle}",
        ]
    lines.append("HALT 0")
    return assemble(lines), ld_tx_addrs


def build_spi_program(
    mosi_byte: int,
    mode: int = 0,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
) -> List[int]:
    """Build an 8-bit SPI mode 0/1/2/3 program parameterized via `WAIT_PARAM` (38 or 39 words)."""
    if mode not in (0, 1, 2, 3):
        raise ValueError(f"SPI mode must be 0..3, got {mode}")
    cpol = (mode >> 1) & 1
    cpha = mode & 1
    cs_mask = 1 << cs_pin
    sclk_mask = 1 << sclk_pin
    mosi_mask = 1 << mosi_pin
    oe_mask = cs_mask | sclk_mask | mosi_mask
    sclk_idle = sclk_mask if cpol else 0
    sclk_lead = 0 if cpol else sclk_mask

    lines = [
        f"OUT 0x{(cs_mask | sclk_idle):02x}",
        f"OE  0x{oe_mask:02x}",
    ]
    if cpha == 1:
        # Drop CS_N cleanly before the first leading SCLK shift edge.
        lines.append(f"OUT 0x{sclk_idle:02x}")
    for bit in range(7, -1, -1):
        m = mosi_mask if ((mosi_byte >> bit) & 1) else 0
        if cpha == 0:
            lines.append(f"OUT 0x{(sclk_idle | m):02x}")
            lines.append("WAIT_PARAM 0")
            lines.append(f"OUT_SAMPLE 0x{(sclk_lead | m):02x}, {miso_pin}, 0")
            lines.append("NOP")
        else:
            lines.append(f"OUT 0x{(sclk_lead | m):02x}")
            lines.append("WAIT_PARAM 0")
            lines.append(f"OUT_SAMPLE 0x{(sclk_idle | m):02x}, {miso_pin}, 0")
            lines.append("NOP")
    lines += [
        f"OUT 0x{sclk_idle:02x}",
        f"OUT 0x{(cs_mask | sclk_idle):02x}",
        "MARK_SAMPLE",
        "HALT 0",
    ]
    return assemble(lines)


def build_spi_mode0_program(
    mosi_byte: int,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
) -> List[int]:
    """Build an 8-bit mode-0 SPI program parameterized via `WAIT_PARAM` (`L = param + 2`)."""
    return build_spi_program(
        mosi_byte,
        mode=0,
        cs_pin=cs_pin,
        sclk_pin=sclk_pin,
        mosi_pin=mosi_pin,
        miso_pin=miso_pin,
    )


def build_spi_multibyte_program(
    mosi_bytes: Sequence[int],
    mode: int = 0,
    lsb_first: bool = False,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
) -> Tuple[List[int], List[int]]:
    """Build a multi-byte parameterized SPI Mode 0..3 program using `LD_TX` + `SHIFT_TX`, returning (words, ld_tx_addrs)."""
    if not mosi_bytes:
        raise ValueError("mosi_bytes must be non-empty")
    if mode not in (0, 1, 2, 3):
        raise ValueError(f"SPI mode must be 0..3, got {mode}")
    cpol = (mode >> 1) & 1
    cpha = mode & 1
    cs_mask = 1 << cs_pin
    sclk_mask = 1 << sclk_pin
    mosi_mask = 1 << mosi_pin
    oe_mask = cs_mask | sclk_mask | mosi_mask
    sclk_idle_mask = sclk_mask if cpol else 0
    sclk_idle_bit = 1 if cpol else 0
    sclk_lead_bit = 0 if cpol else 1
    clk_setup = sclk_idle_bit if cpha == 0 else sclk_lead_bit
    clk_sample = sclk_lead_bit if cpha == 0 else sclk_idle_bit
    lsb_flag = 1 if lsb_first else 0

    lines: List[str] = [
        f"OUT 0x{(cs_mask | sclk_idle_mask):02x}",
        f"OE  0x{oe_mask:02x}",
        f"OUT 0x{sclk_idle_mask:02x}",
    ]
    ld_tx_addrs: List[int] = []
    for idx, b in enumerate(mosi_bytes):
        ld_tx_addrs.append(3 + idx * 7)
        lines += [
            f"LD_TX 0x{b & 0xFF:02x}, {lsb_flag}",
            "SETCOUNT 0, 8",
            f"spi_mb_loop_{idx}:",
            f"SHIFT_TX {mosi_pin}, {mosi_pin}, {sclk_pin}, {clk_setup}, 0",
            "WAIT_PARAM 0",
            f"SHIFT_TX {mosi_pin}, {miso_pin}, {sclk_pin}, {clk_sample}, 1",
            f"LOOP 0, spi_mb_loop_{idx}",
            "MARK_SAMPLE",
        ]
    lines += [
        f"OUT 0x{sclk_idle_mask:02x}",
        f"OUT 0x{(cs_mask | sclk_idle_mask):02x}",
        "HALT 0",
    ]
    return assemble(lines), ld_tx_addrs


def build_i2c_write_byte_program(
    byte_val: int,
    half_cycles: int = 4,
    scl_pin: int = 0,
    sda_pin: int = 1,
    ack_tag: int = 0xA0,
    nack_tag: int = 0xF0,
) -> List[int]:
    """Build an open-drain I2C START + 8-bit write + ACK/NACK branch + STOP program."""
    if half_cycles < 2:
        raise ValueError("half_cycles must be >= 2")
    scl_oe = 1 << scl_pin
    sda_oe = 1 << sda_pin
    both_oe = scl_oe | sda_oe
    w = half_cycles - 2
    lines = [
        "OUT 0x00",
        "OE  0x00",
        f"WAIT {w}",
        f"OE  0x{sda_oe:02x}",   # START: SDA low while SCL high
        f"WAIT {w}",
        f"OE  0x{both_oe:02x}",  # SCL low
        f"WAIT {w}",
    ]
    for bit in range(7, -1, -1):
        # Open-drain: 1 -> release SDA (OE bit=0), 0 -> drive SDA low (OE bit=1)
        oe_low = scl_oe if ((byte_val >> bit) & 1) else both_oe
        oe_high = 0 if ((byte_val >> bit) & 1) else sda_oe
        lines += [
            f"OE 0x{oe_low:02x}",
            f"WAIT {w}",
            f"OE 0x{oe_high:02x}",
            f"WAIT {w}",
            f"OE 0x{oe_low:02x}",
        ]
    lines += [
        f"OE 0x{scl_oe:02x}",      # 9th clock: release SDA
        f"WAIT {w}",
        "OE 0x00",                 # release SCL high
        f"WAIT {w}",
        f"SAMPLE {sda_pin}, 1",    # sample SDA without shifting sample_reg
        f"OE 0x{both_oe:02x}",     # SCL=0, SDA=0 for STOP prep
        f"WAIT {w}",
        "JZ ack_label",
        f"MARK 0x{nack_tag:02x}, 0",
        "JMP stop_label",
        "ack_label:",
        f"MARK 0x{ack_tag:02x}, 0",
        "stop_label:",
        f"OE 0x{sda_oe:02x}",      # STOP: release SCL high while SDA low
        f"WAIT {w}",
        "OE 0x00",                 # release SDA high
        "HALT 0",
    ]
    return assemble(lines)


def build_i2c_write_multibyte_program(
    bytes_seq: Sequence[int],
    half_cycles: Optional[int] = None,
    scl_pin: int = 0,
    sda_pin: int = 1,
    ack_tag_base: int = 0xA0,
    nack_tag_base: int = 0xF0,
) -> Tuple[List[int], List[int]]:
    """Build an open-drain multi-byte I2C START + N-byte write (with per-byte ACK/NACK branch) + STOP program.

    Uses `LD_TX_OD` + `SHIFT_TX` loops (`30` words for 1 byte, `49` words for 2 bytes vs `62` words for 1 unrolled byte).
    When `half_cycles` is `None`, emits `WAIT_PARAM 0` so `run_param` tunes bit rate at runtime (`62` -> compliant Fast-mode
    `384.615 kHz` @ `50 MHz`, `248` -> Standard-mode `99.602 kHz`); otherwise uses fixed `WAIT (half_cycles - 2)`.
    Returns `(words, ld_tx_addrs)`.
    """
    if not bytes_seq:
        raise ValueError("bytes_seq must be non-empty")
    if half_cycles is not None and half_cycles < 2:
        raise ValueError("half_cycles must be >= 2")
    scl_oe = 1 << scl_pin
    sda_oe = 1 << sda_pin
    both_oe = scl_oe | sda_oe
    wait_insn = "WAIT_PARAM 0" if half_cycles is None else f"WAIT {half_cycles - 2}"

    lines: List[str] = [
        "OUT 0x00",
        "OE  0x00",
        wait_insn,
        f"OE  0x{sda_oe:02x}",   # START: SDA low while SCL high
        wait_insn,
        f"OE  0x{both_oe:02x}",  # SCL low
        wait_insn,
    ]
    ld_tx_addrs: List[int] = []
    for idx, b in enumerate(bytes_seq):
        ld_tx_addrs.append(7 + idx * 19)
        lines += [
            f"LD_TX_OD 0x{b & 0xFF:02x}, 0",
            "SETCOUNT 0, 8",
            f"i2c_mb_loop_{idx}:",
            f"SHIFT_TX {sda_pin}, {sda_pin}, {scl_pin}, 0, 0",
            wait_insn,
            f"SHIFT_TX {sda_pin}, {sda_pin}, {scl_pin}, 1, 0",
            wait_insn,
            f"SHIFT_TX {sda_pin}, {sda_pin}, {scl_pin}, 0, 1",
            f"LOOP 0, i2c_mb_loop_{idx}",
            f"OE 0x{scl_oe:02x}",      # 9th clock: release SDA
            wait_insn,
            "OE 0x00",                 # release SCL high
            wait_insn,
            f"SAMPLE {sda_pin}, 1",    # sample ACK(0)/NACK(1)
            f"OE 0x{both_oe:02x}",     # SCL=0, SDA=0
            wait_insn,
            f"JZ i2c_mb_ack_{idx}",
            f"MARK 0x{(nack_tag_base + idx) & 0xFF:02x}, 0",
            "JMP i2c_mb_stop",
            f"i2c_mb_ack_{idx}:",
            f"MARK 0x{(ack_tag_base + idx) & 0xFF:02x}, 0",
        ]
    lines += [
        "i2c_mb_stop:",
        f"OE 0x{sda_oe:02x}",          # STOP: release SCL high while SDA low
        wait_insn,
        "OE 0x00",                     # release SDA high
        "HALT 0",
    ]
    return assemble(lines), ld_tx_addrs


def build_i2c_stretch_probe_program(
    scl_pin: int = 0,
    sda_pin: int = 1,
    half_cycles: int = 4,
    released_tag: int = 0x51,
    timeout_tag: int = 0xEE,
) -> List[int]:
    """Drive one open-drain SCL low pulse, release SCL, and timestamp slave clock-stretch release."""
    scl_oe = 1 << scl_pin
    w = max(0, half_cycles - 2)
    lines = [
        "OUT 0x00",
        f"OE 0x{scl_oe:02x}",       # pull SCL low
        f"WAIT {w}",
        "MARK 0x50, 0",             # release marker before freeing SCL
        "OE 0x00",                  # release SCL; slave may hold SCL low (stretch)
        f"WAIT_EDGE 1, {scl_pin}, 0",  # wait up to run_param cycles for SCL==1
        "JZ timeout_lbl",
        f"MARK 0x{released_tag:02x}, 0",
        "JMP done_lbl",
        "timeout_lbl:",
        f"MARK 0x{timeout_tag:02x}, 0",
        "done_lbl:",
        "HALT 0",
    ]
    return assemble(lines)


def build_spi_target_responder_program(
    miso_byte: int,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
    max_wait: int = 0,
) -> List[int]:
    """SPI mode-0 responder (target) polling CS_N and SCLK via WAIT_EDGE."""
    miso_oe = 1 << miso_pin
    lines = [
        "OUT 0x00",
        f"OE 0x{miso_oe:02x}",
        f"WAIT_EDGE 0, {cs_pin}, {max_wait}",
        "JZ cs_timeout",
    ]
    for bit in range(7, -1, -1):
        val = miso_oe if ((miso_byte >> bit) & 1) else 0
        lines += [
            f"OUT 0x{val:02x}",
            f"WAIT_EDGE 1, {sclk_pin}, {max_wait}",
            f"SAMPLE {mosi_pin}, 0",
            f"WAIT_EDGE 0, {sclk_pin}, {max_wait}",
        ]
    lines += [
        "MARK_SAMPLE",
        "JMP end_lbl",
        "cs_timeout:",
        "MARK 0xEE, 0",
        "end_lbl:",
        "HALT 0",
    ]
    return assemble(lines)


def bitrev8(val: int) -> int:
    """Reverse bits of an 8-bit integer (MSB-first <-> LSB-first conversion)."""
    return int(f"{val & 0xFF:08b}"[::-1], 2)


def build_jtag_idcode_program(
    ir_opcode: int = 0x1,
    dr_bytes: int = 4,
    tck_pin: int = 0,
    tms_pin: int = 1,
    tdi_pin: int = 2,
    tdo_pin: int = 3,
) -> List[int]:
    """Assemble an IEEE 1149.1 TAP reset + Shift-IR + parameterized Shift-DR IDCODE reader (<=64 words)."""
    if not (1 <= dr_bytes <= 8):
        raise ValueError(f"dr_bytes must be in 1..8 to fit MARK FIFO, got {dr_bytes}")
    tck = 1 << tck_pin
    tms = 1 << tms_pin
    tdi = 1 << tdi_pin
    oe_mask = tck | tms | tdi

    lines = [
        f"OUT 0x{tms:02x}",       # hold TMS=1, TCK=0
        f"OE  0x{oe_mask:02x}",
        "SETCOUNT 0, 5",          # 5 TCK edges with TMS=1 -> Test-Logic-Reset from any state
        "jtag_rst_loop:",
        f"OUT 0x{(tms | tck):02x}",
        f"OUT 0x{tms:02x}",
        "LOOP 0, jtag_rst_loop",
    ]

    def tick(tms_bit: int, tdi_bit: int = 0) -> None:
        base = (tms if tms_bit else 0) | (tdi if tdi_bit else 0)
        lines.append(f"OUT 0x{base:02x}")
        lines.append(f"OUT 0x{(base | tck):02x}")

    # TLR -> RTI (0) -> Sel-DR (1) -> Sel-IR (1) -> Cap-IR (0) -> Shift-IR (0)
    for t in (0, 1, 1, 0, 0):
        tick(t, 0)

    # Shift 4-bit IR instruction LSB-first; assert TMS=1 on MSB to enter Exit1-IR
    for bit in range(4):
        tick(1 if bit == 3 else 0, (ir_opcode >> bit) & 1)

    # Exit1-IR -> Update-IR (1) -> Sel-DR (1) -> Cap-DR (0) -> Shift-DR (0)
    for t in (1, 1, 0, 0):
        tick(t, 0)

    # Shift dr_bytes * 8 bits from DR (LSB-first on TDO), parameterizing low-half TCK via WAIT_PARAM
    lines += [
        f"SETCOUNT 1, {dr_bytes}",
        "jtag_byte_loop:",
        "SETCOUNT 0, 8",
        "jtag_bit_loop:",
        "OUT 0x00",               # TCK falling edge shifts next bit onto TDO
        "WAIT_PARAM 0",           # wait run_param + 1 extra cycles before sampling TDO
        f"SAMPLE {tdo_pin}, 0",   # shifts sampled bit into LSB of sample_reg
        f"OUT 0x{tck:02x}",       # TCK rising edge shifts TAP DR
        "WAIT 1",
        "LOOP 0, jtag_bit_loop",
        "MARK_SAMPLE",            # log bit-reversed captured byte & cycle_cnt
        "LOOP 1, jtag_byte_loop",
    ]

    # Shift-DR -> Exit1-DR (1) -> Update-DR (1) -> RTI (0), park TCK=0 and halt
    for t in (1, 1, 0):
        tick(t, 0)
    lines += [
        "OUT 0x00",
        "HALT 0",
    ]
    return assemble(lines)


def decode_jtag_idcode_events(events: Sequence[Dict[str, Any]]) -> int:
    """Reconstruct a little-endian integer (e.g. 32-bit IDCODE) from 8-bit MARK_SAMPLE events."""
    val = 0
    for idx, ev in enumerate(events):
        val |= bitrev8(int(ev["tag"])) << (8 * idx)
    return val


def build_spi_two_txn_sequence(
    cmd0: int,
    cmd1: int,
    bit_low_wait: int = 4,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
) -> Tuple[List[int], Dict[str, int]]:
    """Build a parameterized 2-transaction SPI sequence returning word indices for patching."""
    cs_mask = 1 << cs_pin
    sclk_mask = 1 << sclk_pin
    mosi_mask = 1 << mosi_pin
    oe_mask = cs_mask | sclk_mask | mosi_mask
    lines = [
        f"OUT 0x{cs_mask:02x}",
        f"OE 0x{oe_mask:02x}",
    ]
    # Note: keep compact loop over bits using explicit unrolled or loop pattern?
    # Loop fits well inside 64 words!
    # Put cmd0 bytes as unrolled fast path: 2 transactions in <= 52 words
    #Wait: 2 * 8 bits = 16 bits * 3 insns = 48 words if unrolled! Or use WAIT fixed and WAIT_PARAM only on inter-CS gap!
    # 16 bits * 3 words + overhead = 56 words <= 64, AND byte0/byte1 offsets are patchable!
    meta: Dict[str, int] = {"cmd0_word_start": 2, "cmd1_word_start": 0, "gap_word": 0}
    w = max(0, bit_low_wait)

    def emit_byte(byte_val: int) -> None:
        lines.append("OUT 0x00")
        lines.append("WAIT 0")
        for bit in range(7, -1, -1):
            m = mosi_mask if ((byte_val >> bit) & 1) else 0
            lines.append(f"OUT 0x{m:02x}")
            if w > 0:
                lines.append(f"WAIT {w - 1}")
            lines.append(f"OUT_SAMPLE 0x{(sclk_mask | m):02x}, {miso_pin}, 0")

    emit_byte(cmd0)
    lines.append("OUT 0x00")
    lines.append("MARK_SAMPLE")
    lines.append(f"OUT 0x{cs_mask:02x}")  # deassert CS_N
    meta["gap_word"] = len(lines)
    lines.append("WAIT_PARAM 0")           # swept inter-transaction CS_N high gap
    meta["cmd1_word_start"] = len(lines) + 2
    emit_byte(cmd1)
    lines.append("OUT 0x00")
    lines.append(f"OUT 0x{cs_mask:02x}")
    lines.append("MARK_SAMPLE")
    lines.append("HALT 0")
    words = assemble(lines)
    return words, meta


def build_spi_2d_program(
    cmd0: int,
    cmd1: int,
    sclk_low_cycles: Optional[int] = 4,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
) -> List[int]:
    """Assemble a 2-txn SPI program (59 words <= 64).

    When `sclk_low_cycles` is an int (>=2), emits fixed `WAIT (sclk_low_cycles - 2)` for X and
    `WAIT_PARAM 0` for Y. When `sclk_low_cycles is None`, emits `WAIT_PARAM2 0` so a single loaded
    program sweeps both X (`run_param2 = sclk_low_cycles - 2`) and Y (`run_param`) on-chip.
    """
    if sclk_low_cycles is not None and sclk_low_cycles < 2:
        raise ValueError("sclk_low_cycles must be >= 2 when fixed")
    w_insn = "WAIT_PARAM2 0" if sclk_low_cycles is None else f"WAIT {sclk_low_cycles - 2}"
    cs_mask = 1 << cs_pin
    sclk_mask = 1 << sclk_pin
    mosi_mask = 1 << mosi_pin
    oe_mask = cs_mask | sclk_mask | mosi_mask

    lines = [
        f"OUT 0x{cs_mask:02x}",
        f"OE  0x{oe_mask:02x}",
    ]
    for idx, cmd in enumerate((cmd0, cmd1)):
        if idx > 0:
            lines.append("WAIT_PARAM 0")
        lines.append("OUT 0x00")
        for bit in range(7, -1, -1):
            m = mosi_mask if ((cmd >> bit) & 1) else 0
            lines.append(f"OUT 0x{m:02x}")
            lines.append(w_insn)
            lines.append(f"OUT_SAMPLE 0x{(sclk_mask | m):02x}, {miso_pin}, 0")
        lines.append("OUT 0x00")
        lines.append(f"OUT 0x{cs_mask:02x}")
        if idx == 0:
            lines.append("MARK_SAMPLE")
    lines.append("HALT 0")
    return assemble(lines)


def _rev8(val: int) -> int:
    """Reverse the bit order of an 8-bit integer."""
    out = 0
    for i in range(8):
        if (val >> i) & 1:
            out |= 1 << (7 - i)
    return out


def build_swd_dpidr_program(half_cycles: Optional[int] = None) -> List[int]:
    """Assemble an ARM SWD DPIDR read transaction (43 words <= 64) on uio[0]=SWCLK, uio[1]=SWDIO.

    Sends request 0xA5 (LSB-first via `LD_TX` + `SHIFT_TX`), executes 1 turnaround cycle, checks ACK[0],
    then reads 32-bit DPIDR across nested loops into `MARK_SAMPLE` FIFO entries. When `half_cycles` is `None`,
    uses `WAIT_PARAM 0` to sweep clock-to-data turnaround delay at runtime.
    """
    if half_cycles is not None and half_cycles < 1:
        raise ValueError("half_cycles must be >= 1 when fixed")
    w_insn = "WAIT_PARAM 0" if half_cycles is None else f"WAIT {half_cycles - 1}"
    lines = [
        "OUT 0x02",
        "OE  0x03",
        "LD_TX 0xA5, 1",
        "SETCOUNT 0, 8",
        "swd_hdr:",
        "SHIFT_TX 1, 1, 0, 0, 0",
        w_insn,
        "SHIFT_TX 1, 1, 0, 1, 1",
        w_insn,
        "LOOP 0, swd_hdr",
        "OUT 0x00",
        "OE  0x01",
        w_insn,
        "OUT 0x01",
        w_insn,
        "OUT 0x00",
        w_insn,
        "OUT_SAMPLE 0x01, 1, 1",
        "JZ swd_fault",
        w_insn,
        "OUT 0x00",
        w_insn,
        "OUT 0x01",
        w_insn,
        "OUT 0x00",
        w_insn,
        "OUT 0x01",
        w_insn,
        "SETCOUNT 1, 4",
        "swd_byte:",
        "SETCOUNT 0, 8",
        "swd_bit:",
        "OUT 0x00",
        w_insn,
        "OUT_SAMPLE 0x01, 1, 0",
        w_insn,
        "LOOP 0, swd_bit",
        "MARK_SAMPLE",
        "LOOP 1, swd_byte",
        "OUT 0x00",
        w_insn,
        "OUT 0x01",
        "OUT 0x00",
        "HALT 0",
        "swd_fault:",
        "MARK 0xEE",
        "HALT 0",
    ]
    return assemble(lines)


def decode_swd_dpidr_events(events: Sequence[Dict[str, Any]]) -> int:
    """Reconstruct a 32-bit little-endian ARM DPIDR value from 4 MSB-sampled MARK events."""
    if len(events) < 4:
        raise ValueError(f"Expected >= 4 SWD DPIDR events, got {len(events)}")
    b0 = _rev8(int(events[0]["tag"]) & 0xFF)
    b1 = _rev8(int(events[1]["tag"]) & 0xFF)
    b2 = _rev8(int(events[2]["tag"]) & 0xFF)
    b3 = _rev8(int(events[3]["tag"]) & 0xFF)
    return (b3 << 24) | (b2 << 16) | (b1 << 8) | b0


def build_ps2_rx_program(max_wait: int = 80) -> List[int]:
    """Assemble a target-clocked open-drain PS/2 receiver (20 words <= 64) on uio[0]=CLK, uio[1]=DATA.

    Synchronizes to external target-driven falling clock edges via `WAIT_EDGE` and sweeps
    sampling phase delay via `WAIT_PARAM 0`. Safe under `open_drain_pins=(0, 1)`.
    """
    if not (1 <= max_wait <= 255):
        raise ValueError("max_wait must be in 1..255")
    lines = [
        "OUT 0x00",
        "OE  0x01",
        "WAIT 2",
        "OE  0x00",
        f"WAIT_EDGE 0, 0, {max_wait}",
        "JZ ps2_timeout",
        f"WAIT_EDGE 1, 0, {max_wait}",
        "JZ ps2_timeout",
        "SETCOUNT 0, 8",
        "ps2_bit:",
        f"WAIT_EDGE 0, 0, {max_wait}",
        "JZ ps2_timeout",
        "WAIT_PARAM 0",
        "SAMPLE 1, 0",
        f"WAIT_EDGE 1, 0, {max_wait}",
        "JZ ps2_timeout",
        "LOOP 0, ps2_bit",
        "MARK_SAMPLE",
        "HALT 0",
        "ps2_timeout:",
        "MARK 0xEE",
        "HALT 0",
    ]
    return assemble(lines)


def build_onewire_program(reset_low_cycles: int = 16) -> List[int]:
    """Assemble an open-drain 1-Wire reset + presence detect + 8-bit read program (23 words <= 64) on uio[0].

    Safe under `open_drain_pins=(0,)`. `WAIT_PARAM 0` sweeps read-slot sampling phase.
    """
    if reset_low_cycles < 2:
        raise ValueError("reset_low_cycles must be >= 2")
    lines = [
        "OUT 0x00",
        "OE  0x01",
        f"WAIT {reset_low_cycles - 1}",
        "OE  0x00",
        "WAIT 4",
        "SAMPLE 0, 1",
        "JZ ow_present",
        "MARK 0xEE",
        "HALT 0",
        "ow_present:",
        "WAIT_EDGE 1, 0, 40",
        "JZ ow_timeout",
        "SETCOUNT 0, 8",
        "ow_slot:",
        "OE  0x01",
        "WAIT 1",
        "OE  0x00",
        "WAIT_PARAM 0",
        "SAMPLE 0, 0",
        "WAIT 8",
        "LOOP 0, ow_slot",
        "MARK_SAMPLE",
        "HALT 0",
        "ow_timeout:",
        "MARK 0xEF",
        "HALT 0",
    ]
    return assemble(lines)


def build_uart_rx_program(max_wait: int = 64) -> List[int]:
    """Assemble a dual-parameter UART RX & 2D eye-diagram scanner (16 words <= 64).

    Pulses trigger uio[1]=1, waits for falling start edge on uio[0], delays `WAIT_PARAM 0` cycles
    (start-to-bit0 phase `run_param`), and loops 8 bits with `WAIT_PARAM2 0` (bit period `3 + run_param2`).
    """
    if not (1 <= max_wait <= 255):
        raise ValueError("max_wait must be in 1..255")
    lines = [
        "OUT 0x00",
        "OE  0x02",
        "OUT 0x02",
        "OUT 0x00",
        "OE  0x00",
        f"WAIT_EDGE 0, 0, {max_wait}",
        "JZ urx_timeout",
        "WAIT_PARAM 0",
        "SETCOUNT 0, 8",
        "urx_bit:",
        "SAMPLE 0, 0",
        "WAIT_PARAM2 0",
        "LOOP 0, urx_bit",
        "MARK_SAMPLE",
        "HALT 0",
        "urx_timeout:",
        "MARK 0xEE",
        "HALT 0",
    ]
    return assemble(lines)


def build_spi_flash_target_program(
    jedec_id: int = 0xEF,
    status_reg: int = 0x02,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
) -> List[int]:
    """Assemble a stateful SPI Flash Target Responder (38 words <= 64) using `WAIT_EDGE_GUARD` + `CMP_EQ`.

    Guards SCLK waits on `CS_N == 0` so CS glitches cleanly abort and releases MISO Hi-Z (`OE 0x00`).
    Decodes command byte: `0x9F` -> replies `jedec_id` (`0xEF`), `0x05` -> replies `status_reg` (`0x02`),
    otherwise replies `0x00`. `run_param` sets max wait limit per edge.
    """
    miso_mask = 1 << miso_pin
    lines = [
        "OUT 0x00",
        "OE 0x00",
        f"WAIT_EDGE 0, {cs_pin}, 0",
        "JZ flash_abort",
        f"OE 0x{miso_mask:02x}",
        "SETCOUNT 0, 8",
        "flash_rx:",
        f"WAIT_EDGE_GUARD 0, {cs_pin}, 1, {sclk_pin}",
        "JZ flash_abort",
        f"SAMPLE {mosi_pin}, 0",
        f"WAIT_EDGE_GUARD 0, {cs_pin}, 0, {sclk_pin}",
        "JZ flash_abort",
        "LOOP 0, flash_rx",
        "CMP_EQ 0x9F",
        "JZ flash_chk_05",
        f"LD_TX 0x{jedec_id & 0xFF:02x}, 0",
        "MARK 0x9F",
        "JMP flash_tx_start",
        "flash_chk_05:",
        "CMP_EQ 0x05",
        "JZ flash_other",
        f"LD_TX 0x{status_reg & 0xFF:02x}, 0",
        "MARK 0x05",
        "JMP flash_tx_start",
        "flash_other:",
        "LD_TX 0x00, 0",
        "MARK_SAMPLE",
        "flash_tx_start:",
        "SETCOUNT 0, 8",
        "flash_tx:",
        f"SHIFT_TX {miso_pin}, {mosi_pin}, {miso_pin}, 0, 0",
        f"WAIT_EDGE_GUARD 0, {cs_pin}, 1, {sclk_pin}",
        "JZ flash_abort",
        f"WAIT_EDGE_GUARD 0, {cs_pin}, 0, {sclk_pin}",
        "JZ flash_abort",
        f"SHIFT_TX {miso_pin}, {mosi_pin}, {miso_pin}, 0, 1",
        "LOOP 0, flash_tx",
        "OE 0x00",
        f"WAIT_EDGE 1, {cs_pin}, 0",
        "HALT 0",
        "flash_abort:",
        "OE 0x00",
        "MARK 0xEE",
        "HALT 0",
    ]
    return assemble(lines)


def build_i2c_target_addr_program(
    addr7: int = 0x50,
    scl_pin: int = 0,
    sda_pin: int = 1,
    max_wait: int = 120,
) -> List[int]:
    """Assemble an open-drain I2C 7-bit target receiver (44 words <= 64) checking address via `CMP_EQ`.

    Only ACKs when received address+W equals `(addr7 << 1)` and captures the following data byte into
    `sample_reg` + `MARK_SAMPLE`. Safe under `open_drain_pins=(scl_pin, sda_pin)`.
    """
    if not (1 <= max_wait <= 255):
        raise ValueError("max_wait must be in 1..255")
    sda_mask = 1 << sda_pin
    addr_w = (addr7 & 0x7F) << 1
    lines = [
        "OUT 0x00",
        "OE 0x00",
        f"WAIT_EDGE 0, {sda_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        f"WAIT_EDGE 0, {scl_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        "SETCOUNT 0, 8",
        "i2c_tgt_addr:",
        f"WAIT_EDGE 1, {scl_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        f"SAMPLE {sda_pin}, 0",
        f"WAIT_EDGE 0, {scl_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        "LOOP 0, i2c_tgt_addr",
        f"CMP_EQ 0x{addr_w:02x}",
        "JZ i2c_tgt_nack",
        f"OE 0x{sda_mask:02x}",
        f"WAIT_EDGE 1, {scl_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        f"WAIT_EDGE 0, {scl_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        "OE 0x00",
        "SETCOUNT 0, 8",
        "i2c_tgt_data:",
        f"WAIT_EDGE 1, {scl_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        f"SAMPLE {sda_pin}, 0",
        f"WAIT_EDGE 0, {scl_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        "LOOP 0, i2c_tgt_data",
        f"OE 0x{sda_mask:02x}",
        f"WAIT_EDGE 1, {scl_pin}, {max_wait}",
        "JZ i2c_tgt_to",
        f"WAIT_EDGE 0, {scl_pin}, {max_wait}",
        "OE 0x00",
        "MARK_SAMPLE",
        "HALT 0",
        "i2c_tgt_nack:",
        f"WAIT_EDGE 1, {scl_pin}, {max_wait}",
        f"WAIT_EDGE 0, {scl_pin}, {max_wait}",
        "MARK 0xFF",
        "HALT 0",
        "i2c_tgt_to:",
        "OE 0x00",
        "MARK 0xEE",
        "HALT 0",
    ]
    return assemble(lines)


def build_crc8_tx_program(
    n_bytes: int = 2,
    half_cycles: Optional[int] = 2,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
) -> List[int]:
    """Assemble a constant-size (22-word) SPI TX-FIFO + hardware CRC-8/07 trailer transmitter."""
    if not (1 <= n_bytes <= 8):
        raise ValueError("n_bytes must be in 1..8")
    if half_cycles is not None and half_cycles < 2:
        raise ValueError("half_cycles must be >= 2")
    w_insn = "WAIT_PARAM 0" if half_cycles is None else f"WAIT {half_cycles - 2}"
    cs_mask = 1 << cs_pin
    oe_mask = cs_mask | (1 << sclk_pin) | (1 << mosi_pin)
    lines = [
        f"OUT 0x{cs_mask:02x}",
        f"OE 0x{oe_mask:02x}",
        "CRC_CLR_0",
        "OUT 0x00",
        f"SETCOUNT 1, {n_bytes}",
        "crc_byte_loop:",
        "LD_TX_FIFO 0, 0",
        "SETCOUNT 0, 8",
        "crc_bit_loop:",
        f"SHIFT_TX {mosi_pin}, {miso_pin}, {sclk_pin}, 0, 0",
        w_insn,
        f"SHIFT_TX {mosi_pin}, {miso_pin}, {sclk_pin}, 1, 0",
        w_insn,
        f"SHIFT_TX {mosi_pin}, {miso_pin}, {sclk_pin}, 0, 1",
        "LOOP 0, crc_bit_loop",
        "LOOP 1, crc_byte_loop",
        "CRC_TO_TX_LO",
        "SETCOUNT 0, 8",
        "crc_trl_loop:",
        f"SHIFT_TX {mosi_pin}, {miso_pin}, {sclk_pin}, 0, 0",
        w_insn,
        f"SHIFT_TX {mosi_pin}, {miso_pin}, {sclk_pin}, 1, 0",
        w_insn,
        f"SHIFT_TX {mosi_pin}, {miso_pin}, {sclk_pin}, 0, 1",
        "LOOP 0, crc_trl_loop",
        f"OUT 0x{cs_mask:02x}",
        "MARK_SAMPLE",
        "HALT 0",
    ]
    return assemble(lines)


def build_dual_selftest_spi_target_program(
    resp_byte: int = 0xAA,
    jitter_mask_bits: int = 0,
    cs_pin: int = 0,
    sclk_pin: int = 1,
    mosi_pin: int = 2,
    miso_pin: int = 3,
    edge_timeout: int = 30,
) -> List[int]:
    """Assemble Lane-1 programmable-delay / LFSR-jittered SPI target for internal silicon self-test."""
    if not (0 <= jitter_mask_bits <= 7):
        raise ValueError("jitter_mask_bits must be in 0..7")
    if not (1 <= edge_timeout <= 255):
        raise ValueError("edge_timeout must be in 1..255")
    miso_mask = 1 << miso_pin
    dly_insn = f"WAIT_LFSR {jitter_mask_bits}" if jitter_mask_bits > 0 else "WAIT_PARAM 0"
    lines = [
        "OUT 0x00",
        f"OE 0x{miso_mask:02x}",
        f"LD_TX 0x{resp_byte & 0xFF:02x}, 0",
        "SETCOUNT 0, 8",
        "st_bit:",
        dly_insn,
        f"SHIFT_TX {miso_pin}, {mosi_pin}, {miso_pin}, 0, 0",
        f"WAIT_EDGE 1, {sclk_pin}, {edge_timeout}",
        "JZ st_timeout",
        f"WAIT_EDGE 0, {sclk_pin}, {edge_timeout}",
        "JZ st_timeout",
        f"SHIFT_TX {miso_pin}, {mosi_pin}, {miso_pin}, 0, 1",
        "LOOP 0, st_bit",
        "OE 0x00",
        "MARK_SAMPLE",
        "HALT 0",
        "st_timeout:",
        "OE 0x00",
        "MARK 0xEE",
        "HALT 0",
    ]
    return assemble(lines)


def build_mitm_spi_injector_programs(
    *,
    ack_byte: int = 0x5A,
    cs0_pin: int = 0,
    sclk0_pin: int = 1,
    mosi0_pin: int = 2,
    miso0_pin: int = 3,
    cs1_pin: int = 4,
    sclk1_pin: int = 5,
    mosi1_pin: int = 6,
    miso1_pin: int = 7,
) -> Tuple[List[int], List[int]]:
    """Assemble (lane0_rx_target, lane1_perturbed_tx) MitM timing-fault injector over internal mailbox."""
    miso0_mask = 1 << miso0_pin
    cs1_mask = 1 << cs1_pin
    oe1_mask = cs1_mask | (1 << sclk1_pin) | (1 << mosi1_pin)
    lane0 = assemble([
        "OUT 0x00",
        f"OE 0x{miso0_mask:02x}",
        f"LD_TX 0x{ack_byte & 0xFF:02x}, 0",
        f"WAIT_EDGE 0, {cs0_pin}, 200",
        "JZ l0_to",
        "SETCOUNT 0, 8",
        "l0_bit:",
        f"SHIFT_TX {miso0_pin}, {mosi0_pin}, {miso0_pin}, 0, 0",
        f"WAIT_EDGE 1, {sclk0_pin}, 100",
        "JZ l0_to",
        f"SHIFT_TX {miso0_pin}, {mosi0_pin}, {miso0_pin}, 0, 1",
        f"WAIT_EDGE 0, {sclk0_pin}, 100",
        "JZ l0_to",
        "LOOP 0, l0_bit",
        "MBOX_SEND_SAMPLE",
        "OE 0x00",
        "MARK_SAMPLE",
        "HALT 0",
        "l0_to:",
        "OE 0x00",
        "MARK 0xEE",
        "HALT 0",
    ])
    lane1 = assemble([
        f"OUT 0x{cs1_mask:02x}",
        f"OE 0x{oe1_mask:02x}",
        "SETCOUNT 1, 100",
        "l1_poll:",
        "MBOX_PEEK",
        "JZ l1_next",
        "JMP l1_got",
        "l1_next:",
        "LOOP 1, l1_poll",
        "MARK 0xEE",
        "HALT 0",
        "l1_got:",
        "MBOX_RECV_TX 0, 0",
        "OUT 0x00",
        "SETCOUNT 0, 8",
        "l1_tx:",
        f"SHIFT_TX {mosi1_pin}, {miso1_pin}, {sclk1_pin}, 0, 0",
        "WAIT_PARAM 0",
        f"SHIFT_TX {mosi1_pin}, {miso1_pin}, {sclk1_pin}, 1, 0",
        "WAIT 1",
        f"SHIFT_TX {mosi1_pin}, {miso1_pin}, {sclk1_pin}, 0, 1",
        "LOOP 0, l1_tx",
        f"OUT 0x{cs1_mask:02x}",
        "MARK_SAMPLE",
        "HALT 0",
    ])
    return lane0, lane1


def build_protocol_bridge_programs(
    *,
    bit_cycles: int = 8,
    ack_byte: int = 0x5A,
    uart_tx_pin: int = 4,
) -> Tuple[List[int], List[int]]:
    """Assemble (lane0_spi_rx, lane1_uart_tx) concurrent SPI->UART bridge via inter-lane mailbox."""
    if bit_cycles < 3:
        raise ValueError("bit_cycles must be >= 3")
    lane0, _ = build_mitm_spi_injector_programs(ack_byte=ack_byte)
    utx_mask = 1 << uart_tx_pin
    wait_loop = bit_cycles - 3
    wait_idle = bit_cycles - 2
    lane1 = assemble([
        f"OUT 0x{utx_mask:02x}",
        f"OE 0x{utx_mask:02x}",
        "SETCOUNT 1, 200",
        "br_poll:",
        "MBOX_PEEK",
        "JZ br_next",
        "JMP br_got",
        "br_next:",
        "LOOP 1, br_poll",
        "MARK 0xEE",
        "HALT 0",
        "br_got:",
        "MBOX_RECV_TX 1, 0",
        "OUT 0x00",
        f"WAIT {wait_loop}",
        "SETCOUNT 0, 8",
        "br_tx:",
        f"SHIFT_TX {uart_tx_pin}, {uart_tx_pin}, {uart_tx_pin}, 0, 1",
        f"WAIT {wait_loop}",
        "LOOP 0, br_tx",
        f"OUT 0x{utx_mask:02x}",
        f"WAIT {wait_idle}",
        "MARK 0xB1",
        "HALT 0",
    ])
    return lane0, lane1


def disassemble_word(word: int, pc: int = 0) -> Dict[str, Any]:
    """Decode a single 16-bit sequencer instruction word into mnemonic, operands, and cycle cost."""
    w = word & 0xFFFF
    op = (w >> 12) & 0xF
    imm = w & 0xFFF
    mnem = "ILLEGAL"
    ops = f"0x{imm:03x}"
    cyc = "1"
    if op == 0x0:
        mnem, ops, cyc = "NOP", "-", "1"
    elif op == 0x1:
        mnem, ops, cyc = "OUT", f"0x{imm & 0xFF:02x}", "1"
    elif op == 0x2:
        mnem, ops, cyc = "OE", f"0x{imm & 0xFF:02x}", "1"
    elif op == 0x3:
        mnem, ops, cyc = "WAIT", f"{imm}", f"{1 + imm}"
    elif op == 0x4:
        pin = imm & 0x7
        no_shift = (imm >> 11) & 1
        mnem, ops, cyc = "SAMPLE", f"pin={pin}, no_shift={no_shift}", "1"
    elif op == 0x5:
        mnem, ops, cyc = "JZ", f"pc={imm & 0x3F}", "1"
    elif op == 0x6:
        mnem, ops, cyc = "JMP", f"pc={imm & 0x3F}", "1"
    elif op == 0x7:
        ctr = (imm >> 8) & 1
        tgt = imm & 0x3F
        mnem, ops, cyc = "LOOP", f"ctr={ctr}, pc={tgt}", "1"
    elif op == 0x8:
        ctr = (imm >> 8) & 1
        cnt = imm & 0xFF
        mnem, ops, cyc = "SETCOUNT", f"ctr={ctr}, cnt={cnt}", "1"
    elif op == 0x9:
        if (imm >> 8) & 1:
            mnem, ops, cyc = "MARK_SAMPLE", "(sample_reg)", "1"
        else:
            mnem, ops, cyc = "MARK", f"0x{imm & 0xFF:02x}", "1"
    elif op == 0xA:
        mnem, ops, cyc = "HALT", f"keep_oe={imm & 1}", "1 (stop)"
    elif op == 0xB:
        val = imm & 0xFF
        pin = (imm >> 8) & 0x7
        no_shift = (imm >> 11) & 1
        mnem, ops, cyc = "OUT_SAMPLE", f"val=0x{val:02x}, pin={pin}, no_shift={no_shift}", "1"
    elif op == 0xC:
        sel = (imm >> 8) & 1
        off = imm & 0xFF
        mnem = "WAIT_PARAM2" if sel else "WAIT_PARAM"
        pname = "p2" if sel else "p1"
        ops = f"off={off}"
        cyc = f"1+min(4095,{pname}+{off})"
    elif op == 0xD:
        pol = (imm >> 11) & 1
        pin = (imm >> 8) & 0x7
        mw = imm & 0xFF
        mnem = "WAIT_EDGE"
        ops = f"pol={pol}, pin={pin}, max={mw if mw else 'p1'}"
        cyc = f"1..{mw if mw else 'p1'}"
    elif op == 0xE:
        sub = (imm >> 8) & 0x7
        if (imm >> 11) & 1:
            do_sh = (imm >> 10) & 1
            cval = (imm >> 9) & 1
            cpin = (imm >> 6) & 0x7
            rpin = (imm >> 3) & 0x7
            tpin = imm & 0x7
            mnem = "SHIFT_TX"
            ops = f"tx={tpin}, rx={rpin}, clk={cpin}, cval={cval}, shift={do_sh}"
            cyc = "1"
        elif sub in (0, 1, 2, 3):
            od = (imm >> 9) & 1
            lsb = (imm >> 8) & 1
            val = imm & 0xFF
            mnem = "LD_TX_OD" if od else "LD_TX"
            ops = f"val=0x{val:02x}, lsb={lsb}"
            cyc = "1"
        elif sub == 5:
            mnem = "CMP_EQ"
            ops = f"0x{imm & 0xFF:02x}"
            cyc = "1"
        elif sub == 7:
            gpol = (imm >> 7) & 1
            gpin = (imm >> 4) & 0x7
            epol = (imm >> 3) & 1
            epin = imm & 0x7
            mnem = "WAIT_EDGE_GUARD"
            ops = f"gpol={gpol}, gpin={gpin}, epol={epol}, epin={epin}"
            cyc = "1..p1"
        elif sub == 6:
            s8 = imm & 0xFF
            if 0x00 <= s8 <= 0x03:
                mnem, ops, cyc = "LD_TX_FIFO", f"lsb={s8 & 1}, od={(s8 >> 1) & 1}", "1"
            elif 0x18 <= s8 <= 0x1F:
                mbits = s8 & 7
                mnem, ops, cyc = "WAIT_LFSR", f"mask_bits={mbits}", f"1+min(4095,p1+[0..{(1 << mbits) - 1}])"
            elif 0x24 <= s8 <= 0x27:
                mnem, ops, cyc = "MBOX_RECV_TX", f"lsb={s8 & 1}, od={(s8 >> 1) & 1}", "1"
            else:
                rev_map = {v[0]: (k, v[1]) for k, v in EXT_SYS_SIMPLE_OPS.items()}
                if imm in rev_map:
                    mnem, kind = rev_map[imm]
                    ops = "-"
                    cyc = "1..p1" if kind == "p1" else "1"
                else:
                    mnem, ops, cyc = "RESERVED_0xE6", f"0x{w:04x}", "1 (fault)"
        else:
            mnem, ops, cyc = "RESERVED_0xE4", f"0x{w:04x}", "1 (fault)"
    else:
        mnem, ops, cyc = "ILLEGAL_0xF", f"0x{w:04x}", "1 (fault)"
    return {
        "pc": pc,
        "word": w,
        "word_hex": f"0x{w:04x}",
        "opcode": f"0x{op:x}",
        "mnemonic": mnem,
        "operands": ops,
        "cycle_formula": cyc,
    }


def disassemble_program(words: Sequence[int]) -> List[Dict[str, Any]]:
    """Disassemble a sequence of 16-bit instruction words."""
    return [disassemble_word(w, pc=i) for i, w in enumerate(words)]


def format_disassembly_markdown(
    words: Sequence[int],
    *,
    run_param: int = 0,
    run_param2: int = 0,
    open_drain_pins: Sequence[int] = (),
    title: str = "Sequencer Disassembly",
) -> str:
    """Render an annotated Markdown disassembly, timing bounds, and static safety summary."""
    rows = disassemble_program(words)
    bounds = analyze_timing_bounds(words, run_param=run_param, run_param2=run_param2)
    safety = verify_program_safety(
        words,
        run_param=run_param,
        run_param2=run_param2,
        open_drain_pins=open_drain_pins,
    )
    crc, s8 = program_checksums(words)
    lines = [
        f"# {title}",
        "",
        f"- **Length:** `{len(words)} / {PROG_DEPTH}` words (`crc8=0x{crc:02x}`, `sum8=0x{s8:02x}`)",
        f"- **Static timing bounds (`p1={run_param}, p2={run_param2}`):** `bounded={bounds['bounded']}`, `cycles=[{bounds['min_cycles']}, {bounds['max_cycles']}]`",
        f"- **Pre-load safety (`od_pins={list(open_drain_pins)}`):** `{safety['verdict']}`, `driven_pin_mask={safety['driven_pin_mask']}`",
        "",
        "| PC | Word | Mnemonic | Operands | Cycles |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r['pc']:02d} | `{r['word_hex']}` | `{r['mnemonic']}` | `{r['operands']}` | `{r['cycle_formula']}` |")
    return "\n".join(lines) + "\n"


def predict_straight_line_cycles(words: Sequence[int], run_param: int, run_param2: int = 0) -> Dict[str, Any]:
    """Statically compute exact cycle_cnt and MARK offsets for branch/loop-free programs."""
    cycles = 0
    marks: List[int] = []
    for pc, w in enumerate(words):
        op = (w >> 12) & 0xF
        imm = w & 0xFFF
        if is_illegal_word(w):
            raise ValueError(f"Illegal opcode 0x{w:04x} at PC {pc}")
        if op in (0x5, 0x6, 0x7, 0xD) or (op == 0xE and ((imm >> 8) & 0x7) in (6, 7) and (
            ((imm >> 8) & 0x7) == 7 or (imm & 0xFF) in (*range(0x18, 0x20), 0x29, 0x2A)
        )):
            raise ValueError(f"Dynamic branch/edge/wait op 0x{w:04x} at PC {pc} requires dynamic trace")
        if op == 0x9:  # MARK records pre-increment cycle_cnt_o
            marks.append(cycles)
        cycles += 1
        if op == 0x3:  # WAIT adds imm extra cycles
            cycles += imm
        elif op == 0xC:  # WAIT_PARAM / WAIT_PARAM2 adds min(0xFFF, selected_param + imm[7:0])
            sel_p = run_param2 if ((imm >> 8) & 1) else run_param
            cycles += min(0xFFF, sel_p + (imm & 0xFF))
        elif op == 0xA:  # HALT stops incrementing after its decode cycle
            break
    return {"total_cycles": cycles, "mark_cycles": marks}


def _pad_program(words: Sequence[int]) -> List[int]:
    if len(words) > PROG_DEPTH:
        raise ValueError(f"Program length {len(words)} exceeds PROG_DEPTH={PROG_DEPTH}")
    return list(words) + [0] * (PROG_DEPTH - len(words))


def analyze_timing_bounds(
    words: Sequence[int],
    run_param: int,
    *,
    run_param2: int = 0,
    max_states: int = 20000,
) -> Dict[str, Any]:
    """Compute exact reachable cycle bounds across dynamic paths (JZ, JMP, LOOP, WAIT_EDGE)."""
    mem = _pad_program(words)
    start_state = (0, 0, 0, 0)  # (pc, loop_cnt0, loop_cnt1, last_sample)

    def _transitions(state: Tuple[int, int, int, int]) -> Tuple[str, List[Tuple[Optional[Tuple[int, int, int, int]], int, int]]]:
        pc, lc0, lc1, last_s = state
        w = mem[pc]
        op = (w >> 12) & 0xF
        imm = w & 0xFFF
        next_pc = (pc + 1) & (PROG_DEPTH - 1)

        if op in (0x0, 0x1, 0x2, 0x9):  # NOP, OUT, OE, MARK
            return ("step", [((next_pc, lc0, lc1, last_s), 1, 1)])
        if op == 0x3:  # WAIT
            c = 1 + imm
            return ("step", [((next_pc, lc0, lc1, last_s), c, c)])
        if op in (0x4, 0xB):  # SAMPLE, OUT_SAMPLE -> pin can read 0 or 1
            return (
                "step",
                [
                    ((next_pc, lc0, lc1, 0), 1, 1),
                    ((next_pc, lc0, lc1, 1), 1, 1),
                ],
            )
        if op == 0x5:  # JZ
            tgt = imm & (PROG_DEPTH - 1)
            dst = tgt if last_s == 0 else next_pc
            return ("step", [((dst, lc0, lc1, last_s), 1, 1)])
        if op == 0x6:  # JMP
            tgt = imm & (PROG_DEPTH - 1)
            return ("step", [((tgt, lc0, lc1, last_s), 1, 1)])
        if op == 0x7:  # LOOP
            ctr_sel = (imm >> 8) & 0x1
            tgt = imm & (PROG_DEPTH - 1)
            cur = lc1 if ctr_sel else lc0
            if cur > 1:
                nc = cur - 1
                nl0, nl1 = (lc0, nc) if ctr_sel else (nc, lc1)
                return ("step", [((tgt, nl0, nl1, last_s), 1, 1)])
            nl0, nl1 = (lc0, 0) if ctr_sel else (0, lc1)
            return ("step", [((next_pc, nl0, nl1, last_s), 1, 1)])
        if op == 0x8:  # SETCOUNT
            ctr_sel = (imm >> 8) & 0x1
            val = imm & 0xFF
            nl0, nl1 = (lc0, val) if ctr_sel else (val, lc1)
            return ("step", [((next_pc, nl0, nl1, last_s), 1, 1)])
        if op == 0xA:  # HALT
            return ("halt", [(None, 1, 1)])
        if op == 0xC:  # WAIT_PARAM / WAIT_PARAM2
            sel_p = run_param2 if ((imm >> 8) & 1) else run_param
            extra = min(0xFFF, sel_p + (imm & 0xFF))
            c = 1 + extra
            return ("step", [((next_pc, lc0, lc1, last_s), c, c)])
        if op == 0xD:  # WAIT_EDGE: hit in [0..lim] waits (1..1+lim, ls=1) or timeout (1+lim, ls=0)
            lim = run_param if (imm & 0xFF) == 0 else (imm & 0xFF)
            lim = min(0xFFF, max(0, lim))
            if lim == 0:
                return (
                    "step",
                    [
                        ((next_pc, lc0, lc1, 1), 1, 1),
                        ((next_pc, lc0, lc1, 0), 1, 1),
                    ],
                )
            return (
                "step",
                [
                    ((next_pc, lc0, lc1, 1), 1, 1 + lim),
                    ((next_pc, lc0, lc1, 0), 1 + lim, 1 + lim),
                ],
            )
        if op == 0xE:
            if ((imm >> 11) & 1) == 0:
                if is_illegal_word(w):
                    return ("fault", [(None, 1, 1)])
                sub = (imm >> 8) & 0x7
                if sub in (0, 1, 2, 3):  # LD_TX / LD_TX_OD
                    return ("step", [((next_pc, lc0, lc1, last_s), 1, 1)])
                if sub == 5:  # CMP_EQ
                    return ("step", [((next_pc, lc0, lc1, 0), 1, 1), ((next_pc, lc0, lc1, 1), 1, 1)])
                if sub == 7:  # WAIT_EDGE_GUARD
                    lim = min(0xFFF, max(0, run_param))
                    return (
                        "step",
                        [
                            ((next_pc, lc0, lc1, 1), 1, 1 + lim),
                            ((next_pc, lc0, lc1, 0), 1, 1 + lim),
                        ],
                    )
                s8 = imm & 0xFF
                if 0x00 <= s8 <= 0x03:  # LD_TX_FIFO sets last_sample=avail
                    return ("step", [((next_pc, lc0, lc1, 0), 1, 1), ((next_pc, lc0, lc1, 1), 1, 1)])
                if 0x10 <= s8 <= 0x14 or s8 in (0x17, 0x20, 0x21, 0x28):
                    return ("step", [((next_pc, lc0, lc1, last_s), 1, 1)])
                if s8 in (0x15, 0x16, 0x22, 0x23) or (0x24 <= s8 <= 0x27):
                    return ("step", [((next_pc, lc0, lc1, 0), 1, 1), ((next_pc, lc0, lc1, 1), 1, 1)])
                if 0x18 <= s8 <= 0x1F:  # WAIT_LFSR
                    jit_max = (1 << (s8 & 0x7)) - 1
                    wmin = 1 + min(0xFFF, max(0, run_param))
                    wmax = 1 + min(0xFFF, max(0, run_param + jit_max))
                    return ("step", [((next_pc, lc0, lc1, last_s), wmin, wmax)])
                if s8 in (0x29, 0x2A):  # WAIT_PEER_TRIG, WAIT_EXT_TRIG
                    lim = min(0xFFF, max(0, run_param))
                    return (
                        "step",
                        [
                            ((next_pc, lc0, lc1, 1), 1, 1 + lim),
                            ((next_pc, lc0, lc1, 0), 1 + lim, 1 + lim),
                        ],
                    )
                return ("fault", [(None, 1, 1)])
            do_shift = (imm >> 10) & 1
            rx_pin = (imm >> 3) & 7
            tx_pin = imm & 7
            if do_shift and (rx_pin != tx_pin):
                return (
                    "step",
                    [
                        ((next_pc, lc0, lc1, 0), 1, 1),
                        ((next_pc, lc0, lc1, 1), 1, 1),
                    ],
                )
            return ("step", [((next_pc, lc0, lc1, last_s), 1, 1)])
        return ("fault", [(None, 1, 1)])

    # Iterative DFS topological sort + cycle check
    color: Dict[Tuple[int, int, int, int], int] = {}  # 1=gray, 2=black
    topo_rev: List[Tuple[int, int, int, int]] = []
    unbounded_pcs: List[int] = []
    truncated = False

    stack: List[Tuple[Tuple[int, int, int, int], int]] = [(start_state, 0)]
    edges_cache: Dict[
        Tuple[int, int, int, int],
        Tuple[str, List[Tuple[Optional[Tuple[int, int, int, int]], int, int]]],
    ] = {}
    color[start_state] = 1

    while stack:
        st, idx = stack[-1]
        if st not in edges_cache:
            if len(edges_cache) >= max_states:
                truncated = True
                stack.pop()
                color[st] = 2
                continue
            edges_cache[st] = _transitions(st)
        kind, outs = edges_cache[st]
        if idx < len(outs):
            stack[-1] = (st, idx + 1)
            nxt = outs[idx][0]
            if nxt is not None:
                c = color.get(nxt, 0)
                if c == 1:
                    unbounded_pcs.append(nxt[0])
                elif c == 0:
                    color[nxt] = 1
                    stack.append((nxt, 0))
        else:
            stack.pop()
            color[st] = 2
            topo_rev.append(st)

    if unbounded_pcs or truncated:
        return {
            "bounded": False,
            "truncated": truncated,
            "unbounded_pcs": sorted(set(unbounded_pcs)),
            "states_explored": len(edges_cache),
            "min_cycles": None,
            "max_cycles": None,
            "fault_reachable": False,
            "mark_bounds": [],
        }

    topo = list(reversed(topo_rev))
    state_bounds: Dict[Tuple[int, int, int, int], List[int]] = {start_state: [0, 0]}
    halt_min: Optional[int] = None
    halt_max: Optional[int] = None
    fault_min: Optional[int] = None
    fault_max: Optional[int] = None
    mark_by_pc: Dict[int, Dict[str, Any]] = {}

    for st in topo:
        if st not in state_bounds:
            continue
        cur_min, cur_max = state_bounds[st]
        pc = st[0]
        w = mem[pc]
        op = (w >> 12) & 0xF
        imm = w & 0xFFF
        if op == 0x9:
            use_sample = bool((imm >> 8) & 0x1)
            tag = None if use_sample else (imm & 0xFF)
            entry = mark_by_pc.get(pc)
            if entry is None:
                mark_by_pc[pc] = {
                    "pc": pc,
                    "use_sample": use_sample,
                    "tag": tag,
                    "min_ts": cur_min,
                    "max_ts": cur_max,
                }
            else:
                entry["min_ts"] = min(entry["min_ts"], cur_min)
                entry["max_ts"] = max(entry["max_ts"], cur_max)

        kind, outs = edges_cache[st]
        for nxt, dmin, dmax in outs:
            nmin = cur_min + dmin
            nmax = cur_max + dmax
            if kind == "halt":
                halt_min = nmin if halt_min is None else min(halt_min, nmin)
                halt_max = nmax if halt_max is None else max(halt_max, nmax)
            elif kind == "fault":
                fault_min = nmin if fault_min is None else min(fault_min, nmin)
                fault_max = nmax if fault_max is None else max(fault_max, nmax)
            elif nxt is not None:
                prev = state_bounds.get(nxt)
                if prev is None:
                    state_bounds[nxt] = [nmin, nmax]
                else:
                    prev[0] = min(prev[0], nmin)
                    prev[1] = max(prev[1], nmax)

    return {
        "bounded": True,
        "truncated": False,
        "unbounded_pcs": [],
        "states_explored": len(edges_cache),
        "min_cycles": halt_min,
        "max_cycles": halt_max,
        "halt_reachable": halt_min is not None,
        "fault_reachable": fault_min is not None,
        "fault_min_cycles": fault_min,
        "fault_max_cycles": fault_max,
        "mark_bounds": [mark_by_pc[k] for k in sorted(mark_by_pc)],
    }


def predict_dynamic_contract(
    words: Sequence[int],
    run_param: int,
    *,
    run_param2: int = 0,
    sample_bits: Sequence[int] = (),
    edge_waits: Sequence[Optional[int]] = (),
    rx_lsb: bool = False,
    max_cycles: int = 100000,
) -> Dict[str, Any]:
    """Cycle-accurate concrete path predictor supporting JZ, JMP, LOOP, SETCOUNT, and WAIT_EDGE."""
    mem = _pad_program(words)
    pc = 0
    lc0 = 0
    lc1 = 0
    last_sample = 0
    sample_reg = 0
    cycles = 0
    s_idx = 0
    e_idx = 0
    marks: List[Dict[str, Any]] = []
    final_state = "ENG_HALTED"

    while True:
        if cycles > max_cycles:
            raise ValueError(f"Dynamic contract exceeded max_cycles={max_cycles}")
        w = mem[pc]
        op = (w >> 12) & 0xF
        imm = w & 0xFFF
        next_pc = (pc + 1) & (PROG_DEPTH - 1)

        if op == 0x9:  # OP_MARK records pre-increment cycle_cnt_o
            tag = sample_reg if ((imm >> 8) & 0x1) else (imm & 0xFF)
            marks.append({"pc": pc, "tag": tag, "ts_cycles": cycles})
            cycles += 1
            pc = next_pc
        elif op in (0x0, 0x1, 0x2):  # NOP, OUT, OE
            cycles += 1
            pc = next_pc
        elif op == 0x3:  # OP_WAIT
            cycles += 1 + imm
            pc = next_pc
        elif op in (0x4, 0xB):  # OP_SAMPLE, OP_OUT_SAMPLE
            if s_idx >= len(sample_bits):
                raise ValueError(f"Missing sample_bits entry #{s_idx} at PC {pc}")
            bit = int(sample_bits[s_idx]) & 0x1
            s_idx += 1
            last_sample = bit
            if not ((imm >> 11) & 0x1):
                if rx_lsb:
                    sample_reg = ((bit << 7) | (sample_reg >> 1)) & 0xFF
                else:
                    sample_reg = ((sample_reg << 1) | bit) & 0xFF
            cycles += 1
            pc = next_pc
        elif op == 0x5:  # OP_JZ
            cycles += 1
            pc = (imm & (PROG_DEPTH - 1)) if last_sample == 0 else next_pc
        elif op == 0x6:  # OP_JMP
            cycles += 1
            pc = imm & (PROG_DEPTH - 1)
        elif op == 0x7:  # OP_LOOP
            ctr_sel = (imm >> 8) & 0x1
            cur = lc1 if ctr_sel else lc0
            if cur > 1:
                if ctr_sel:
                    lc1 -= 1
                else:
                    lc0 -= 1
                pc = imm & (PROG_DEPTH - 1)
            else:
                if ctr_sel:
                    lc1 = 0
                else:
                    lc0 = 0
                pc = next_pc
            cycles += 1
        elif op == 0x8:  # OP_SETCOUNT
            ctr_sel = (imm >> 8) & 0x1
            if ctr_sel:
                lc1 = imm & 0xFF
            else:
                lc0 = imm & 0xFF
            cycles += 1
            pc = next_pc
        elif op == 0xA:  # OP_HALT
            cycles += 1
            final_state = "ENG_HALTED"
            break
        elif op == 0xC:  # OP_WAIT_PARAM / WAIT_PARAM2
            sel_p = run_param2 if ((imm >> 8) & 1) else run_param
            cycles += 1 + min(0xFFF, sel_p + (imm & 0xFF))
            pc = next_pc
        elif op == 0xD:  # OP_WAIT_EDGE
            if e_idx >= len(edge_waits):
                raise ValueError(f"Missing edge_waits entry #{e_idx} at PC {pc}")
            wait_spec = edge_waits[e_idx]
            e_idx += 1
            lim = run_param if (imm & 0xFF) == 0 else (imm & 0xFF)
            lim = min(0xFFF, max(0, lim))
            if wait_spec is None or wait_spec > lim:
                cycles += 1 + lim
                last_sample = 0
            else:
                if wait_spec < 0:
                    raise ValueError(f"Negative WAIT_EDGE delay at PC {pc}: {wait_spec}")
                cycles += 1 + int(wait_spec)
                last_sample = 1
            pc = next_pc
        elif op == 0xE:  # OP_TX + v3.0 EXT_SYS / CMP_EQ / WAIT_EDGE_GUARD
            if ((imm >> 11) & 1) == 0:
                if is_illegal_word(w):
                    cycles += 1
                    final_state = "ENG_FAULT"
                    break
                sub = (imm >> 8) & 0x7
                if sub == 5:  # CMP_EQ
                    last_sample = 1 if (sample_reg == (imm & 0xFF)) else 0
                    cycles += 1
                    pc = next_pc
                elif sub == 7:  # WAIT_EDGE_GUARD (uses edge_waits entry)
                    if e_idx >= len(edge_waits):
                        raise ValueError(f"Missing edge_waits entry #{e_idx} at PC {pc}")
                    wait_spec = edge_waits[e_idx]
                    e_idx += 1
                    lim = min(0xFFF, max(0, run_param))
                    if wait_spec is None or wait_spec > lim:
                        cycles += 1 + lim
                        last_sample = 0
                    elif wait_spec < 0:
                        # Negative wait_spec indicates guard abort after |wait_spec| - 1 wait cycles
                        cycles += int(-wait_spec)
                        last_sample = 0
                    else:
                        cycles += 1 + int(wait_spec)
                        last_sample = 1
                    pc = next_pc
                elif sub == 6 and (imm & 0xFF) in (0x29, 0x2A):  # WAIT_PEER_TRIG / WAIT_EXT_TRIG
                    if e_idx >= len(edge_waits):
                        raise ValueError(f"Missing edge_waits entry #{e_idx} at PC {pc}")
                    wait_spec = edge_waits[e_idx]
                    e_idx += 1
                    lim = min(0xFFF, max(0, run_param))
                    if wait_spec is None or wait_spec > lim:
                        cycles += 1 + lim
                        last_sample = 0
                    else:
                        cycles += 1 + int(wait_spec)
                        last_sample = 1
                    pc = next_pc
                else:
                    cycles += 1
                    pc = next_pc
            else:
                do_shift = (imm >> 10) & 1
                rx_pin = (imm >> 3) & 7
                tx_pin = imm & 7
                if do_shift and (rx_pin != tx_pin):
                    if s_idx >= len(sample_bits):
                        raise ValueError(f"Missing sample_bits entry #{s_idx} at PC {pc}")
                    bit = int(sample_bits[s_idx]) & 0x1
                    s_idx += 1
                    last_sample = bit
                    if rx_lsb:
                        sample_reg = ((bit << 7) | (sample_reg >> 1)) & 0xFF
                    else:
                        sample_reg = ((sample_reg << 1) | bit) & 0xFF
                cycles += 1
                pc = next_pc
        else:
            cycles += 1
            final_state = "ENG_FAULT"
            break

    return {
        "total_cycles": cycles,
        "mark_cycles": [m["ts_cycles"] for m in marks],
        "mark_events": marks,
        "final_state": final_state,
        "final_pc": pc,
        "sample_reg": sample_reg,
        "last_sample": last_sample,
        "samples_consumed": s_idx,
        "edge_waits_consumed": e_idx,
    }


def check_timing_contract(
    words: Sequence[int],
    run_param: int,
    *,
    run_param2: int = 0,
    observed_cycles: int,
    observed_events: Sequence[Dict[str, Any]],
    eng_state: str = "ENG_HALTED",
    sample_bits: Optional[Sequence[int]] = None,
    edge_waits: Optional[Sequence[Optional[int]]] = None,
    rx_lsb: bool = False,
) -> Dict[str, Any]:
    """Verify RTL-observed cycle counts and MARK timestamps against static bounds and exact trace."""
    bounds = analyze_timing_bounds(words, run_param, run_param2=run_param2)
    errors: List[str] = []

    if not bounds["bounded"]:
        errors.append(f"Program path timing is unbounded (cycles at PCs {bounds['unbounded_pcs']})")
    else:
        if eng_state == "ENG_HALTED":
            if not bounds["halt_reachable"]:
                errors.append("Observed ENG_HALTED but HALT is statically unreachable")
            elif not (bounds["min_cycles"] <= observed_cycles <= bounds["max_cycles"]):
                errors.append(
                    f"Observed cycle_cnt={observed_cycles} outside static HALT bounds "
                    f"[{bounds['min_cycles']}, {bounds['max_cycles']}]"
                )
        elif eng_state == "ENG_FAULT":
            if not bounds["fault_reachable"]:
                errors.append("Observed ENG_FAULT but fault is statically unreachable")
            elif not (bounds["fault_min_cycles"] <= observed_cycles <= bounds["fault_max_cycles"]):
                errors.append(
                    f"Observed fault cycle_cnt={observed_cycles} outside bounds "
                    f"[{bounds['fault_min_cycles']}, {bounds['fault_max_cycles']}]"
                )
        else:
            errors.append(f"Non-terminal eng_state {eng_state!r}")

        mark_bounds = bounds["mark_bounds"]
        for ev in observed_events:
            tag = int(ev["tag"])
            ts = int(ev["ts_cycles"])
            matching = [
                mb
                for mb in mark_bounds
                if (mb["use_sample"] or mb["tag"] == tag) and (mb["min_ts"] <= ts <= mb["max_ts"])
            ]
            if not matching:
                errors.append(f"Observed MARK (tag=0x{tag:02x}, ts={ts}) outside static MARK bounds")

    exact_trace: Optional[Dict[str, Any]] = None
    if sample_bits is not None or edge_waits is not None:
        exact_trace = predict_dynamic_contract(
            words,
            run_param,
            run_param2=run_param2,
            sample_bits=sample_bits or (),
            edge_waits=edge_waits or (),
            rx_lsb=rx_lsb,
        )
        if observed_cycles != exact_trace["total_cycles"]:
            errors.append(
                f"Observed cycle_cnt={observed_cycles} != predicted={exact_trace['total_cycles']}"
            )
        if eng_state != exact_trace["final_state"]:
            errors.append(
                f"Observed eng_state={eng_state} != predicted={exact_trace['final_state']}"
            )
        obs_pairs = [(int(e["tag"]), int(e["ts_cycles"])) for e in observed_events]
        exp_pairs = [(int(m["tag"]), int(m["ts_cycles"])) for m in exact_trace["mark_events"]]
        if sample_bits is None:
            # MARK_SAMPLE value depends on pin data if sample_bits wasn't supplied; still enforce exact timestamps + fixed tags.
            if len(obs_pairs) != len(exp_pairs):
                errors.append(
                    f"Observed event count {len(obs_pairs)} != predicted {len(exp_pairs)}"
                )
            else:
                for idx, ((ot, ots), (et, ets)) in enumerate(zip(obs_pairs, exp_pairs)):
                    if ots != ets:
                        errors.append(f"Event {idx} ts_cycles={ots} != predicted={ets}")
        elif obs_pairs != exp_pairs:
            errors.append(f"Observed MARK events {obs_pairs} != predicted {exp_pairs}")

    return {
        "contract_ok": len(errors) == 0,
        "errors": errors,
        "bounds": bounds,
        "exact_trace": exact_trace,
    }


def verify_program_safety(
    words: Sequence[int],
    *,
    run_param: int = 0,
    run_param2: int = 0,
    cycle_budget: int = 0,
    open_drain_pins: Sequence[int] = (),
) -> Dict[str, Any]:
    """Pre-load static program verifier returning a structured safe-to-run report."""
    errors: List[str] = []
    warnings: List[str] = []
    nwords = len(words)

    if nwords == 0:
        errors.append("Empty program (0 words)")
    elif nwords > PROG_DEPTH:
        errors.append(f"Program length {nwords} exceeds PROG_DEPTH={PROG_DEPTH}")

    raw_words = [int(w) for w in words]
    for pc, w in enumerate(raw_words):
        if not (0 <= w <= 0xFFFF):
            errors.append(f"Word at PC {pc} out of 16-bit range: {w}")

    if errors:
        return {
            "verdict": "UNSAFE",
            "safe": False,
            "word_count": nwords,
            "prog_depth": PROG_DEPTH,
            "errors": errors,
            "warnings": warnings,
            "bounds": None,
            "illegal_opcodes": [],
            "out_of_range_targets": [],
            "keep_oe_halts": [],
            "open_drain_violations": [],
            "pin_conflicts": [],
        }

    bounds = analyze_timing_bounds(raw_words, run_param, run_param2=run_param2)
    od_mask = 0
    for p in open_drain_pins:
        if 0 <= int(p) <= 7:
            od_mask |= 1 << int(p)

    # Abstract state tracking over (pc, lc0, lc1, last_s) with concrete pin drive state when unambiguous
    illegal_opcodes: List[Dict[str, Any]] = []
    out_of_range_targets: List[Dict[str, Any]] = []
    keep_oe_halts: List[int] = []
    open_drain_violations: List[Dict[str, Any]] = []
    pin_conflicts: List[Dict[str, Any]] = []
    driven_pins_seen = 0

    for pc, w in enumerate(raw_words):
        op = (w >> 12) & 0xF
        imm = w & 0xFFF
        if is_illegal_word(w):
            illegal_opcodes.append({"pc": pc, "word": f"0x{w:04x}"})
        if op in (0x5, 0x6, 0x7):
            tgt = imm & (PROG_DEPTH - 1)
            if tgt >= nwords:
                out_of_range_targets.append({"pc": pc, "op": op, "target": tgt, "nwords": nwords})
        if op == 0xA and (imm & 1):
            keep_oe_halts.append(pc)
        if op == 0xE and ((imm >> 11) & 1) == 0:
            sub = (imm >> 8) & 0x7
            if sub in (0, 1, 2, 3):
                is_od = bool((imm >> 9) & 1)
                if od_mask and not is_od:
                    warnings.append(f"PC {pc}: push-pull LD_TX configured alongside open_drain_pins={list(open_drain_pins)}")
            elif sub == 6:
                s8 = imm & 0xFF
                if (0x00 <= s8 <= 0x03 or 0x24 <= s8 <= 0x27) and od_mask and not ((s8 >> 1) & 1):
                    warnings.append(f"PC {pc}: push-pull TX load configured alongside open_drain_pins={list(open_drain_pins)}")
                elif s8 in (0x12, 0x14, 0x17) and od_mask:
                    warnings.append(f"PC {pc}: push-pull CRC_TO_TX configured alongside open_drain_pins={list(open_drain_pins)}")
        if op == 0xE and ((imm >> 11) & 1) == 1:
            do_sh = (imm >> 10) & 1
            clk_val = (imm >> 9) & 1
            tx_p = imm & 7
            rx_p = (imm >> 3) & 7
            clk_p = (imm >> 6) & 7
            if clk_p == tx_p and clk_val != 0:
                pin_conflicts.append({"pc": pc, "reason": "SHIFT_TX clk_pin == tx_pin with clk_val != 0"})
            if do_sh and clk_p == rx_p and rx_p != tx_p:
                pin_conflicts.append({"pc": pc, "reason": "SHIFT_TX clk_pin == rx_pin"})
            if (od_mask >> tx_p) & 1:
                driven_pins_seen |= 1 << tx_p

    # Forward abstract walk of (uio_out, uio_oe) over straight/branching paths using 3-state loop abstraction
    from collections import deque

    visited_io = set()
    q_io: deque[Tuple[int, int, int, int, int, int]] = deque([(0, 0, 0, 0, 0, 0)])  # pc, lc0, lc1, out, oe, tx_od
    padded = _pad_program(raw_words)
    steps_budget = 20000
    fallthrough_pcs: List[int] = []
    while q_io and steps_budget > 0:
        key = q_io.popleft()
        if key in visited_io:
            continue
        steps_budget -= 1
        visited_io.add(key)
        pc, lc0, lc1, out_v, oe_v, tx_od_v = key
        if od_mask and ((out_v & oe_v & od_mask) != 0):
            open_drain_violations.append({"pc": pc, "out": f"0x{out_v:02x}", "oe": f"0x{oe_v:02x}"})
        if pc >= nwords:
            fallthrough_pcs.append(pc)
            continue
        driven_pins_seen |= oe_v
        w = padded[pc]
        op = (w >> 12) & 0xF
        imm = w & 0xFFF
        npc = (pc + 1) & (PROG_DEPTH - 1)
        if op == 0x1:
            q_io.append((npc, lc0, lc1, imm & 0xFF, oe_v, tx_od_v))
        elif op == 0x2:
            q_io.append((npc, lc0, lc1, out_v, imm & 0xFF, tx_od_v))
        elif op == 0x5:
            tgt = imm & (PROG_DEPTH - 1)
            q_io.append((tgt, lc0, lc1, out_v, oe_v, tx_od_v))
            q_io.append((npc, lc0, lc1, out_v, oe_v, tx_od_v))
        elif op == 0x6:
            q_io.append((imm & (PROG_DEPTH - 1), lc0, lc1, out_v, oe_v, tx_od_v))
        elif op == 0x7:
            sel = (imm >> 8) & 1
            cur = lc1 if sel else lc0
            tgt = imm & (PROG_DEPTH - 1)
            if cur == 2:
                for nc in (2, 1):
                    nl0, nl1 = (lc0, nc) if sel else (nc, lc1)
                    q_io.append((tgt, nl0, nl1, out_v, oe_v, tx_od_v))
            else:
                nl0, nl1 = (lc0, 0) if sel else (0, lc1)
                q_io.append((npc, nl0, nl1, out_v, oe_v, tx_od_v))
        elif op == 0x8:
            sel = (imm >> 8) & 1
            val = imm & 0xFF
            abs_val = 0 if val == 0 else (1 if val == 1 else 2)
            nl0, nl1 = (lc0, abs_val) if sel else (abs_val, lc1)
            q_io.append((npc, nl0, nl1, out_v, oe_v, tx_od_v))
        elif op == 0xA:
            continue
        elif op == 0xB:
            q_io.append((npc, lc0, lc1, imm & 0xFF, oe_v, tx_od_v))
        elif op == 0xE:
            if ((imm >> 11) & 1) == 0:
                if is_illegal_word(w):
                    continue
                sub = (imm >> 8) & 0x7
                next_od = tx_od_v
                if sub in (0, 1, 2, 3):
                    next_od = (imm >> 9) & 1
                elif sub == 6:
                    s8 = imm & 0xFF
                    if 0x00 <= s8 <= 0x03 or 0x24 <= s8 <= 0x27:
                        next_od = (s8 >> 1) & 1
                    elif s8 in (0x12, 0x14, 0x17):
                        next_od = 0
                    elif s8 == 0x13:
                        next_od = 1
                q_io.append((npc, lc0, lc1, out_v, oe_v, next_od))
            elif ((imm >> 11) & 1) == 1:
                tx_p = imm & 7
                clk_p = (imm >> 6) & 7
                clk_val = (imm >> 9) & 1
                pmask = 1 << tx_p
                cmask = (1 << clk_p) if clk_p != tx_p else 0
                if tx_od_v:
                    # OD mode clears out bits; can conservatively either pull low (oe=1,out=0) or release (oe=0)
                    nout = out_v & ~(pmask | cmask)
                    base_oe = (oe_v & ~cmask) if clk_val else (oe_v | cmask)
                    for alt_oe in (base_oe | pmask, base_oe & ~pmask):
                        q_io.append((npc, lc0, lc1, nout, alt_oe, tx_od_v))
                else:
                    cout = ((out_v | cmask) if clk_val else (out_v & ~cmask))
                    for bit_v in (0, pmask):
                        q_io.append((npc, lc0, lc1, (cout & ~pmask) | bit_v, oe_v, tx_od_v))
        elif op == 0xF:
            continue
        else:
            q_io.append((npc, lc0, lc1, out_v, oe_v, tx_od_v))

    while q_io and q_io[0] in visited_io:
        q_io.popleft()
    if q_io:
        errors.append("I/O safety state walk truncated before completion")
    if fallthrough_pcs:
        errors.append(
            f"Execution falls through past program length ({nwords}) into unwritten memory at PC(s) {sorted(set(fallthrough_pcs))}"
        )
    if bounds["truncated"]:
        if cycle_budget <= 0:
            errors.append("Timing/state exploration truncated at max_states; program safety cannot be proven")
        else:
            warnings.append(
                f"Timing/state exploration truncated at max_states; hardware cfg_cycle_budget={cycle_budget} guarantees safe Hi-Z termination"
            )

    if illegal_opcodes:
        errors.append(f"Illegal/reserved opcodes present: {illegal_opcodes}")
    if out_of_range_targets:
        errors.append(f"Branch/jump targets point past program length ({nwords}): {out_of_range_targets}")
    if open_drain_violations:
        errors.append(f"Open-drain pin driven high on reachable path: {open_drain_violations[:4]}")
    if pin_conflicts:
        errors.append(f"Pin role conflict detected: {pin_conflicts}")
    if bounds["bounded"] and not bounds["halt_reachable"]:
        errors.append("No HALT instruction reachable along finite paths")
    if bounds["fault_reachable"]:
        errors.append("ENG_FAULT path is statically reachable")
    if keep_oe_halts:
        warnings.append(f"HALT(keep_oe=1) at PC(s) {keep_oe_halts} leaves uio_oe driven after completion")

    unbounded_needs_budget = not bounds["bounded"]
    budget_exceeded = bool(
        cycle_budget > 0
        and bounds["bounded"]
        and bounds["max_cycles"] is not None
        and bounds["max_cycles"] > cycle_budget
    )
    if unbounded_needs_budget and not bounds["truncated"]:
        if cycle_budget <= 0:
            errors.append(f"Unbounded loop/cycle at PC(s) {bounds['unbounded_pcs']} with no cfg_cycle_budget")
        else:
            warnings.append(f"Unbounded loop/cycle at PC(s) {bounds['unbounded_pcs']}; hardware cfg_cycle_budget={cycle_budget} will force safe Hi-Z timeout")
    if budget_exceeded:
        warnings.append(f"Worst-case cycles ({bounds['max_cycles']}) exceed cfg_cycle_budget={cycle_budget}")

    if errors:
        verdict = "UNSAFE"
    elif warnings or unbounded_needs_budget or budget_exceeded:
        verdict = "SAFE_WITH_BUDGET" if unbounded_needs_budget else "SAFE_WITH_WARNINGS"
    else:
        verdict = "SAFE_TO_RUN"

    return {
        "verdict": verdict,
        "safe": verdict != "UNSAFE",
        "word_count": nwords,
        "prog_depth": PROG_DEPTH,
        "cycle_budget": cycle_budget,
        "bounds": bounds,
        "errors": errors,
        "warnings": warnings,
        "illegal_opcodes": illegal_opcodes,
        "out_of_range_targets": out_of_range_targets,
        "keep_oe_halts": keep_oe_halts,
        "open_drain_violations": open_drain_violations,
        "pin_conflicts": pin_conflicts,
        "driven_pin_mask": f"0x{driven_pins_seen:02x}",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="v1 Protocol Engine assembler helper")
    parser.add_argument(
        "--example",
        choices=[
            "uart",
            "uart_multibyte",
            "spi",
            "spi_multibyte",
            "spi_mode1",
            "spi_mode2",
            "spi_mode3",
            "i2c",
            "i2c_multibyte",
            "i2c_100k",
            "i2c_400k_nominal",
            "i2c_fast_compliant",
            "i2c_stretch",
            "spi_target",
            "jtag_idcode",
            "swd",
            "ps2",
            "onewire",
            "uart_rx",
            "spi_flash_target",
            "i2c_target_addr",
            "crc8_tx",
            "dual_selftest",
        ],
        required=True,
    )
    args = parser.parse_args()
    if args.example == "uart":
        prog = build_uart_tx_program(0xA3, bit_cycles=8)
    elif args.example == "uart_multibyte":
        prog, _ = build_uart_tx_multibyte_program([0xA3, 0x5C], bit_cycles=8)
    elif args.example == "spi":
        prog = build_spi_mode0_program(0x55)
    elif args.example == "spi_multibyte":
        prog, _ = build_spi_multibyte_program([0xA5, 0x3C], lsb_first=False)
    elif args.example == "spi_mode1":
        prog = build_spi_program(0x55, mode=1)
    elif args.example == "spi_mode2":
        prog = build_spi_program(0x55, mode=2)
    elif args.example == "spi_mode3":
        prog = build_spi_program(0x55, mode=3)
    elif args.example == "i2c":
        prog = build_i2c_write_byte_program(0xA0)
    elif args.example == "i2c_multibyte":
        prog, _ = build_i2c_write_multibyte_program([0xA0, 0x55], half_cycles=None)
    elif args.example == "i2c_100k":
        prog = build_i2c_write_byte_program(0xA0, half_cycles=250)
    elif args.example == "i2c_400k_nominal":
        prog = build_i2c_write_byte_program(0xA0, half_cycles=62)
    elif args.example == "i2c_fast_compliant":
        prog = build_i2c_write_byte_program(0xA0, half_cycles=64)
    elif args.example == "i2c_stretch":
        prog = build_i2c_stretch_probe_program()
    elif args.example == "spi_target":
        prog = build_spi_target_responder_program(0x5A)
    elif args.example == "swd":
        prog = build_swd_dpidr_program(half_cycles=None)
    elif args.example == "ps2":
        prog = build_ps2_rx_program()
    elif args.example == "onewire":
        prog = build_onewire_program()
    elif args.example == "uart_rx":
        prog = build_uart_rx_program()
    elif args.example == "spi_flash_target":
        prog = build_spi_flash_target_program()
    elif args.example == "i2c_target_addr":
        prog = build_i2c_target_addr_program()
    elif args.example == "crc8_tx":
        prog = build_crc8_tx_program()
    elif args.example == "dual_selftest":
        prog = build_dual_selftest_spi_target_program()
    else:
        prog = build_jtag_idcode_program()
    crc, s8 = program_checksums(prog)
    print(json.dumps({"example": args.example, "length": len(prog), "crc8": crc, "sum8": s8, "words": [f"0x{w:04x}" for w in prog]}, indent=2))
