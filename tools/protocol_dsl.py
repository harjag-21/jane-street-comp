# SPDX-License-Identifier: Apache-2.0
"""Declarative ProtocolDSL compiler and 7 zero-RTL-change post-fab stretch protocols.

Compiles readable Python protocol descriptions directly to the frozen 64x16
Timing Boundary Explorer ISA, running ``verify_program_safety`` and
``analyze_timing_bounds`` automatically at compile time.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from tools.protocol_asm import (
    PROG_DEPTH,
    analyze_timing_bounds,
    assemble,
    program_checksums,
    verify_program_safety,
)

# ---------------------------------------------------------------------------
# Reference CRC / framing helpers (pure Python, independent of RTL)
# ---------------------------------------------------------------------------


def usb_crc5(data11: int) -> int:
    """Compute USB 1.1 CRC-5 over an 11-bit token field (LSB-first input).

    Returns the 5-bit field ready to be placed LSB-first on the wire
    (inverted and MSB-of-LFSR first, per USB 1.1 Section 8.3.5).
    """
    reg = 0x1F
    for i in range(11):
        bit = (data11 >> i) & 1
        fb = bit ^ ((reg >> 4) & 1)
        reg = ((reg << 1) ^ (0x05 if fb else 0)) & 0x1F
    inv = (~reg) & 0x1F
    out = 0
    for i in range(5):
        out |= ((inv >> (4 - i)) & 1) << i
    return out


def can_crc15(bits: Sequence[int]) -> int:
    """Compute CAN 2.0A 15-bit CRC (poly 0x4599, init 0x0000) over MSB-first bits."""
    reg = 0
    for b in bits:
        fb = (b & 1) ^ ((reg >> 14) & 1)
        reg = ((reg << 1) ^ (0x4599 if fb else 0)) & 0x7FFF
    return reg


def crc16_ccitt(data: Sequence[int], poly: int = 0x1021, init: int = 0xFFFF) -> int:
    """Compute non-reflected MSB-first CRC-16-CCITT (default poly 0x1021, init 0xFFFF)."""
    reg = init & 0xFFFF
    for byte in data:
        reg ^= (byte & 0xFF) << 8
        for _ in range(8):
            reg = ((reg << 1) ^ poly) & 0xFFFF if (reg & 0x8000) else ((reg << 1) & 0xFFFF)
    return reg


def usb_bit_stuff(bits: Sequence[int], max_ones: int = 6) -> List[int]:
    """Insert a 0 after ``max_ones`` consecutive 1s (USB 1.1 bit-stuffing)."""
    out: List[int] = []
    ones = 0
    for b in bits:
        bit = b & 1
        out.append(bit)
        if bit == 1:
            ones += 1
            if ones == max_ones:
                out.append(0)
                ones = 0
        else:
            ones = 0
    return out


def nrzi_encode(bits: Sequence[int], idle_dp: int = 0) -> Tuple[List[int], List[int]]:
    """NRZI-encode LSB-first USB bits into (D+, D-) level arrays (0 toggles, 1 holds)."""
    dp_state = idle_dp & 1
    dp_bits: List[int] = []
    dm_bits: List[int] = []
    for b in bits:
        if (b & 1) == 0:
            dp_state ^= 1
        dp_bits.append(dp_state)
        dm_bits.append(dp_state ^ 1)
    return dp_bits, dm_bits


def can_bit_stuff(bits: Sequence[int], run_limit: int = 5) -> List[int]:
    """Insert a complementary bit after ``run_limit`` identical consecutive bits."""
    out: List[int] = []
    last: Optional[int] = None
    run = 0
    for b in bits:
        bit = b & 1
        out.append(bit)
        if last is None or bit != last:
            last = bit
            run = 1
        else:
            run += 1
        if run == run_limit:
            stuff = bit ^ 1
            out.append(stuff)
            last = stuff
            run = 1
    return out


def pack_bits_lsb(bits: Sequence[int]) -> List[int]:
    """Pack a bit sequence LSB-first into bytes (unused tail bits set to 0)."""
    out: List[int] = []
    for i in range(0, len(bits), 8):
        byte = 0
        for j, b in enumerate(bits[i : i + 8]):
            byte |= (b & 1) << j
        out.append(byte)
    return out


def pack_bits_msb(bits: Sequence[int], pad_bit: int = 1) -> List[int]:
    """Pack a bit sequence MSB-first into bytes (unused tail bits set to ``pad_bit``)."""
    out: List[int] = []
    for i in range(0, len(bits), 8):
        byte = 0
        chunk = bits[i : i + 8]
        for j in range(8):
            bit = (chunk[j] & 1) if j < len(chunk) else (pad_bit & 1)
            byte = (byte << 1) | bit
        out.append(byte)
    return out


# ---------------------------------------------------------------------------
# Declarative ProtocolDSL
# ---------------------------------------------------------------------------


@dataclass
class ProtocolProgram:
    """Compiled, statically verified protocol image ready for hardware or sim."""

    name: str
    words: List[int]
    asm_lines: List[str]
    tx_fifo: List[int] = field(default_factory=list)
    open_drain_pins: Tuple[int, ...] = ()
    lane_cfg: Dict[str, Any] = field(default_factory=dict)
    crc_cfg: Dict[str, Any] = field(default_factory=dict)
    safety: Dict[str, Any] = field(default_factory=dict)
    bounds: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def word_count(self) -> int:
        return len(self.words)

    @property
    def checksums(self) -> Tuple[int, int]:
        return program_checksums(self.words)

    def to_dict(self) -> Dict[str, Any]:
        crc8, sum8 = self.checksums
        return {
            "name": self.name,
            "word_count": self.word_count,
            "prog_depth": PROG_DEPTH,
            "crc8": crc8,
            "sum8": sum8,
            "verdict": self.safety.get("verdict"),
            "safe": self.safety.get("safe"),
            "min_cycles": self.bounds.get("min_cycles"),
            "max_cycles": self.bounds.get("max_cycles"),
            "tx_fifo": [f"0x{b:02x}" for b in self.tx_fifo],
            "open_drain_pins": list(self.open_drain_pins),
            "lane_cfg": self.lane_cfg,
            "crc_cfg": self.crc_cfg,
            "metadata": self.metadata,
        }


class ProtocolDSL:
    """Fluent, readable builder that compiles to the 64x16 Timing Explorer ISA."""

    def __init__(
        self,
        name: str,
        *,
        open_drain: Sequence[int] = (),
        lane_cfg: Optional[Dict[str, Any]] = None,
        crc_cfg: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.name = name
        self.open_drain_pins = tuple(int(p) for p in open_drain)
        self.lane_cfg = dict(lane_cfg or {})
        self.crc_cfg = dict(crc_cfg or {})
        self.metadata = dict(metadata or {})
        self.tx_fifo: List[int] = []
        self._lines: List[str] = []

    def comment(self, text: str) -> "ProtocolDSL":
        self._lines.append(f"; {text}")
        return self

    def label(self, name: str) -> "ProtocolDSL":
        self._lines.append(f"{name}:")
        return self

    def nop(self) -> "ProtocolDSL":
        self._lines.append("NOP")
        return self

    def out(self, mask: int) -> "ProtocolDSL":
        self._lines.append(f"OUT 0x{mask & 0xFF:02x}")
        return self

    def oe(self, mask: int) -> "ProtocolDSL":
        self._lines.append(f"OE 0x{mask & 0xFF:02x}")
        return self

    def wait_cycles(self, cycles: int) -> "ProtocolDSL":
        """Emit an exact wait of ``cycles`` >= 1 (0 is a no-op)."""
        if cycles <= 0:
            return self
        if cycles == 1:
            self._lines.append("NOP")
            return self
        rem = cycles
        while rem > 0:
            chunk = min(rem, 4096)
            self._lines.append(f"WAIT {chunk - 1}")
            rem -= chunk
        return self

    def wait_param(self, offset: int = 0, param2: bool = False) -> "ProtocolDSL":
        mnem = "WAIT_PARAM2" if param2 else "WAIT_PARAM"
        self._lines.append(f"{mnem} {offset & 0xFF}")
        return self

    def wait_edge(self, pol: int, pin: int, max_wait: int = 0) -> "ProtocolDSL":
        self._lines.append(f"WAIT_EDGE {pol & 1}, {pin & 7}, {max_wait & 0xFF}")
        return self

    def wait_edge_guard(self, gpol: int, gpin: int, epol: int, epin: int) -> "ProtocolDSL":
        self._lines.append(f"WAIT_EDGE_GUARD {gpol & 1}, {gpin & 7}, {epol & 1}, {epin & 7}")
        return self

    def sample(self, pin: int, *, shift: bool = True) -> "ProtocolDSL":
        self._lines.append(f"SAMPLE {pin & 7}, {0 if shift else 1}")
        return self

    def out_sample(self, out_mask: int, pin: int, *, shift: bool = True) -> "ProtocolDSL":
        self._lines.append(f"OUT_SAMPLE 0x{out_mask & 0xFF:02x}, {pin & 7}, {0 if shift else 1}")
        return self

    def set_count(self, ctr: int, count: int) -> "ProtocolDSL":
        self._lines.append(f"SETCOUNT {ctr & 1}, {count & 0xFF}")
        return self

    def loop(self, ctr: int, target: str) -> "ProtocolDSL":
        self._lines.append(f"LOOP {ctr & 1}, {target}")
        return self

    def jz(self, target: str) -> "ProtocolDSL":
        self._lines.append(f"JZ {target}")
        return self

    def jmp(self, target: str) -> "ProtocolDSL":
        self._lines.append(f"JMP {target}")
        return self

    def load_tx(self, value: int, *, lsb: bool = False, open_drain: bool = False) -> "ProtocolDSL":
        mnem = "LD_TX_OD" if open_drain else "LD_TX"
        self._lines.append(f"{mnem} 0x{value & 0xFF:02x}, {1 if lsb else 0}")
        return self

    def load_tx_fifo(self, *, lsb: bool = False, open_drain: bool = False) -> "ProtocolDSL":
        self._lines.append(f"LD_TX_FIFO {1 if lsb else 0}, {1 if open_drain else 0}")
        return self

    def fifo_push(self, data: Sequence[int]) -> "ProtocolDSL":
        for b in data:
            self.tx_fifo.append(b & 0xFF)
        if len(self.tx_fifo) > 8:
            raise ValueError(f"{self.name}: TX FIFO overflow ({len(self.tx_fifo)} > 8 bytes)")
        return self

    def shift_tx(
        self,
        tx_pin: int,
        rx_pin: Optional[int] = None,
        clk_pin: Optional[int] = None,
        clk_val: int = 0,
        *,
        shift: bool = True,
    ) -> "ProtocolDSL":
        rx = tx_pin if rx_pin is None else rx_pin
        ck = tx_pin if clk_pin is None else clk_pin
        self._lines.append(
            f"SHIFT_TX {tx_pin & 7}, {rx & 7}, {ck & 7}, {clk_val & 1}, {1 if shift else 0}"
        )
        return self

    def cmp_eq(self, value: int) -> "ProtocolDSL":
        self._lines.append(f"CMP_EQ 0x{value & 0xFF:02x}")
        return self

    def crc_clear(self, ones: bool = False) -> "ProtocolDSL":
        self._lines.append("CRC_CLR_F" if ones else "CRC_CLR_0")
        return self

    def crc_to_tx_hi(self) -> "ProtocolDSL":
        self._lines.append("CRC_TO_TX_HI")
        return self

    def crc_to_tx_lo(self, *, lsb: bool = False, open_drain: bool = False) -> "ProtocolDSL":
        if open_drain:
            self._lines.append("CRC_TO_TX_LO_OD")
        elif lsb:
            self._lines.append("CRC_TO_TX_LO_LSB")
        else:
            self._lines.append("CRC_TO_TX_LO")
        return self

    def lfsr_step(self) -> "ProtocolDSL":
        self._lines.append("LFSR_STEP")
        return self

    def wait_lfsr(self, mask_bits: int = 0) -> "ProtocolDSL":
        self._lines.append(f"WAIT_LFSR {mask_bits & 7}")
        return self

    def trig_peer(self) -> "ProtocolDSL":
        self._lines.append("TRIG_PEER")
        return self

    def wait_peer_trig(self) -> "ProtocolDSL":
        self._lines.append("WAIT_PEER_TRIG")
        return self

    def wait_ext_trig(self) -> "ProtocolDSL":
        self._lines.append("WAIT_EXT_TRIG")
        return self

    def mark(self, tag: int) -> "ProtocolDSL":
        self._lines.append(f"MARK 0x{tag & 0xFF:02x}, 0")
        return self

    def mark_sample(self) -> "ProtocolDSL":
        self._lines.append("MARK_SAMPLE")
        return self

    def halt(self, *, keep_oe: bool = False) -> "ProtocolDSL":
        self._lines.append(f"HALT {1 if keep_oe else 0}")
        return self

    def compile(
        self,
        *,
        verify: bool = True,
        run_param: int = 0,
        run_param2: int = 0,
        cycle_budget: int = 0,
        require_exact_safe: bool = True,
    ) -> ProtocolProgram:
        words = assemble(self._lines)
        bounds = analyze_timing_bounds(words, run_param=run_param, run_param2=run_param2)
        safety: Dict[str, Any] = {}
        if verify:
            safety = verify_program_safety(
                words,
                run_param=run_param,
                run_param2=run_param2,
                cycle_budget=cycle_budget,
                open_drain_pins=self.open_drain_pins,
            )
            if not safety["safe"]:
                raise ValueError(f"{self.name}: failed safety check: {safety['errors']}")
            if require_exact_safe and safety["verdict"] != "SAFE_TO_RUN":
                raise ValueError(
                    f"{self.name}: expected SAFE_TO_RUN, got {safety['verdict']} ({safety['warnings']})"
                )
        return ProtocolProgram(
            name=self.name,
            words=words,
            asm_lines=list(self._lines),
            tx_fifo=list(self.tx_fifo),
            open_drain_pins=self.open_drain_pins,
            lane_cfg=dict(self.lane_cfg),
            crc_cfg=dict(self.crc_cfg),
            safety=safety,
            bounds=bounds,
            metadata=dict(self.metadata),
        )


# ---------------------------------------------------------------------------
# 7 zero-RTL-change post-fab stretch protocols (all <= 64 words, SAFE_TO_RUN)
# ---------------------------------------------------------------------------


def _emit_exact_bitstream_tx(
    dsl: ProtocolDSL,
    *,
    pin: int,
    bit_cycles: int,
    total_bits: int,
    lsb_first: bool,
    open_drain: bool,
) -> None:
    """Emit zero-jitter FIFO bitstream TX with exact ``bit_cycles`` per wire bit.

    Overhead balancing:
      - Inner bits 0..6: SHIFT_TX(1) + WAIT(bc-3)(bc-2) + LOOP 0(1) = bc
      - Byte boundary bit 7: SHIFT_TX(1) + WAIT(bc-5)(bc-4) + LOOP 1(1)
        + LD_TX_FIFO(1) + SETCOUNT 0(1) = bc
      - Final partial byte: every bit (incl. last) is bc cycles.
    """
    if bit_cycles < 5:
        raise ValueError(f"bit_cycles must be >= 5, got {bit_cycles}")
    full_bytes = total_bits // 8
    rem_bits = total_bits % 8
    if full_bytes <= 0:
        raise ValueError("total_bits must be >= 8")

    dsl.set_count(1, full_bytes)
    dsl.label("byte_loop")
    dsl.load_tx_fifo(lsb=lsb_first, open_drain=open_drain)
    dsl.set_count(0, 7)
    dsl.label("bit_loop")
    dsl.shift_tx(pin, pin, pin, 0, shift=True)
    dsl.wait_cycles(bit_cycles - 2)
    dsl.loop(0, "bit_loop")
    dsl.shift_tx(pin, pin, pin, 0, shift=True)
    dsl.wait_cycles(bit_cycles - 4)
    dsl.loop(1, "byte_loop")
    if rem_bits > 0:
        dsl.load_tx_fifo(lsb=lsb_first, open_drain=open_drain)
        dsl.set_count(0, rem_bits)
        dsl.label("tail_loop")
        dsl.shift_tx(pin, pin, pin, 0, shift=True)
        dsl.wait_cycles(bit_cycles - 2)
        dsl.loop(0, "tail_loop")
    else:
        dsl.nop()
        dsl.nop()


def build_usb_ls_dual_lane_programs(
    addr: int = 0x3F,
    endp: int = 0x3,
    pid: int = 0xE1,
    bit_cycles: int = 33,
) -> Tuple[ProtocolProgram, ProtocolProgram]:
    """USB 1.1 Low-Speed token packet (1.515 Mbps @ 50 MHz, +1.01%) in dual-lane lockstep.

    Lane 0 drives ``D+`` on ``uio[0]``; Lane 1 drives ``D-`` on ``uio[1]`` via
    ``OP_START_DUAL(mask=3)``. Idle ``J`` is ``D+=0, D-=1``; EOP is ``2*SE0 + J``.
    """
    data11 = ((endp & 0xF) << 7) | (addr & 0x7F)
    crc5 = usb_crc5(data11)
    token16 = (crc5 << 11) | data11
    raw_bytes = [0x80, pid & 0xFF, token16 & 0xFF, (token16 >> 8) & 0xFF]

    sync_bits = [(0x80 >> i) & 1 for i in range(8)]
    body_bits: List[int] = []
    for byte in raw_bytes[1:]:
        body_bits.extend((byte >> i) & 1 for i in range(8))
    stuffed_bits = sync_bits + usb_bit_stuff(body_bits, max_ones=6)
    dp_bits, dm_bits = nrzi_encode(stuffed_bits, idle_dp=0)
    dp_fifo = pack_bits_lsb(dp_bits)
    dm_fifo = pack_bits_lsb(dm_bits)

    meta = {
        "protocol": "USB 1.1 LS OUT Token",
        "addr": addr & 0x7F,
        "endp": endp & 0xF,
        "pid": pid & 0xFF,
        "crc5": crc5,
        "raw_bytes": raw_bytes,
        "stuffed_bit_count": len(stuffed_bits),
        "bit_cycles": bit_cycles,
        "baud_bps_at_50mhz": round(50_000_000 / bit_cycles, 1),
    }

    def _build_lane(name: str, pin: int, idle_val: int, fifo: List[int], tag: int) -> ProtocolProgram:
        dsl = ProtocolDSL(
            name,
            lane_cfg={
                "active_lane": pin,
                "lane0_mask": 0x01,
                "lane1_mask": 0x02,
                "loopback_mask": 0x00,
                "dual_mask": 0x03,
            },
            metadata=meta,
        )
        dsl.fifo_push(fifo)
        dsl.out(idle_val)
        dsl.oe(1 << pin)
        dsl.wait_cycles(bit_cycles)  # 1-bit idle J lead-in
        _emit_exact_bitstream_tx(
            dsl,
            pin=pin,
            bit_cycles=bit_cycles,
            total_bits=len(stuffed_bits),
            lsb_first=True,
            open_drain=False,
        )
        dsl.out(0x00)
        dsl.wait_cycles(2 * bit_cycles - 1)  # SE0 = 2*bit_cycles incl. trailing OUT
        dsl.out(idle_val)
        dsl.wait_cycles(bit_cycles - 2)      # Return-to-J = 1*bit_cycles incl. MARK
        dsl.mark(tag)
        dsl.halt()
        return dsl.compile(verify=True)

    lane0 = _build_lane("usb_ls_lane0_dp", pin=0, idle_val=0x00, fifo=dp_fifo, tag=0xA1)
    lane1 = _build_lane("usb_ls_lane1_dm", pin=1, idle_val=0x02, fifo=dm_fifo, tag=0xB1)
    return lane0, lane1


def build_can20a_tx_program(
    std_id: int = 0x123,
    payload: Sequence[int] = (0xA5, 0x3C),
    bit_cycles: int = 50,
) -> ProtocolProgram:
    """CAN 2.0A Standard Base Frame (1.000 Mbps @ 50 MHz), strictly open-drain on ``uio[0]``."""
    data = [b & 0xFF for b in payload]
    dlc = len(data)
    if dlc > 8:
        raise ValueError("CAN DLC must be <= 8")
    raw_bits: List[int] = [0]  # SOF = dominant 0
    for i in range(10, -1, -1):
        raw_bits.append((std_id >> i) & 1)
    raw_bits.extend([0, 0, 0])  # RTR=0, IDE=0, r0=0
    for i in range(3, -1, -1):
        raw_bits.append((dlc >> i) & 1)
    for byte in data:
        for i in range(7, -1, -1):
            raw_bits.append((byte >> i) & 1)
    crc15 = can_crc15(raw_bits)
    crc_bits = [(crc15 >> i) & 1 for i in range(14, -1, -1)]
    stuffed_bits = can_bit_stuff(raw_bits + crc_bits, run_limit=5)
    if len(stuffed_bits) > 64:
        raise ValueError(
            f"CAN frame stuffed length {len(stuffed_bits)} exceeds 8-byte TX FIFO (64 bits)"
        )
    fifo = pack_bits_msb(stuffed_bits, pad_bit=1)

    dsl = ProtocolDSL(
        "can20a_tx",
        open_drain=(0,),
        lane_cfg={"active_lane": 0, "lane0_mask": 0x01, "lane1_mask": 0x00, "loopback_mask": 0x00},
        metadata={
            "protocol": "CAN 2.0A Standard Frame",
            "std_id": std_id & 0x7FF,
            "dlc": dlc,
            "payload": data,
            "crc15": crc15,
            "unstuffed_bits": len(raw_bits) + 15,
            "stuffed_bit_count": len(stuffed_bits),
            "bit_cycles": bit_cycles,
            "baud_bps_at_50mhz": round(50_000_000 / bit_cycles, 1),
        },
    )
    dsl.fifo_push(fifo)
    dsl.out(0x00)  # Open-drain invariant: output register stays 0 always
    dsl.oe(0x00)   # Recessive idle (external pull-up)
    dsl.wait_cycles(bit_cycles)
    _emit_exact_bitstream_tx(
        dsl,
        pin=0,
        bit_cycles=bit_cycles,
        total_bits=len(stuffed_bits),
        lsb_first=False,
        open_drain=True,
    )
    # CRC delimiter: 1 recessive bit (50 cycles)
    dsl.oe(0x00)
    dsl.wait_cycles(bit_cycles - 1)
    # ACK slot: sample at center (cycle 25), emit 0xAC (ACK) or 0xEE (NACK), balanced to 50 cycles
    half_pre = bit_cycles // 2
    half_post = bit_cycles - half_pre
    dsl.wait_cycles(half_pre)
    dsl.sample(0, shift=False)
    dsl.jz("ack_ok")
    dsl.mark(0xEE)
    dsl.jmp("ack_done")
    dsl.label("ack_ok")
    dsl.mark(0xAC)
    dsl.nop()
    dsl.label("ack_done")
    dsl.wait_cycles(half_post - 4)  # SAMPLE(1) + JZ(1) + MARK(1) + JMP/NOP(1) = 4
    # ACK delimiter (1 bit) + EOF (7 bits) = 8 recessive bits
    dsl.wait_cycles(8 * bit_cycles)
    dsl.halt()
    return dsl.compile(verify=True)


def build_mdio_read_program(
    phy_addr: int = 0x05,
    reg_addr: int = 0x02,
    half_cycles: int = 10,
) -> ProtocolProgram:
    """IEEE 802.3 Clause 22 MDIO Read (32-bit preamble, ST=01, OP=10, TA=Z0, 16-bit data).

    Pin map: ``MDIO = uio[0]`` (bidirectional), ``MDC = uio[1]`` (2.5 MHz @ 50 MHz with hc=10).
    """
    if half_cycles < 3:
        raise ValueError("half_cycles must be >= 3")
    hdr14 = (0b0110 << 10) | ((phy_addr & 0x1F) << 5) | (reg_addr & 0x1F)
    hdr_b0 = (hdr14 >> 6) & 0xFF
    hdr_b1 = (hdr14 << 2) & 0xFC

    dsl = ProtocolDSL(
        "mdio_read",
        lane_cfg={"active_lane": 0, "lane0_mask": 0x03, "lane1_mask": 0x00, "loopback_mask": 0x00},
        metadata={
            "protocol": "IEEE 802.3 Clause 22 MDIO Read",
            "phy_addr": phy_addr & 0x1F,
            "reg_addr": reg_addr & 0x1F,
            "header14": hdr14,
            "half_cycles": half_cycles,
            "mdc_hz_at_50mhz": round(50_000_000 / (2 * half_cycles), 1),
        },
    )
    dsl.out(0x01)
    dsl.oe(0x03)  # Drive MDIO (0) and MDC (1)
    # 32-bit idle preamble of 1s
    dsl.set_count(0, 32)
    dsl.label("pre_loop")
    dsl.out(0x01)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out(0x03)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "pre_loop")
    # Header byte 0 (8 bits: ST=01, OP=10, PHY[4:1])
    dsl.load_tx(hdr_b0, lsb=False)
    dsl.set_count(0, 8)
    dsl.label("hdr0_loop")
    dsl.shift_tx(0, 0, 1, 0, shift=False)
    dsl.wait_cycles(half_cycles - 1)
    dsl.shift_tx(0, 0, 1, 1, shift=True)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "hdr0_loop")
    # Header byte 1 (6 bits: PHY[0], REG[4:0])
    dsl.load_tx(hdr_b1, lsb=False)
    dsl.set_count(0, 6)
    dsl.label("hdr1_loop")
    dsl.shift_tx(0, 0, 1, 0, shift=False)
    dsl.wait_cycles(half_cycles - 1)
    dsl.shift_tx(0, 0, 1, 1, shift=True)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "hdr1_loop")
    # Turnaround (2 MDC cycles, MDIO Hi-Z)
    dsl.oe(0x02)
    dsl.set_count(0, 2)
    dsl.label("ta_loop")
    dsl.out(0x00)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out(0x02)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "ta_loop")
    # Sample DATA[15:8] on rising edge of MDC
    dsl.set_count(0, 8)
    dsl.label("rx_hi")
    dsl.out(0x00)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out_sample(0x02, 0, shift=True)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "rx_hi")
    dsl.mark_sample()
    # Sample DATA[7:0] on rising edge of MDC
    dsl.set_count(0, 8)
    dsl.label("rx_lo")
    dsl.out(0x00)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out_sample(0x02, 0, shift=True)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "rx_lo")
    dsl.mark_sample()
    dsl.halt()
    return dsl.compile(verify=True)


def build_i2s_stereo_tx_program(
    left: int = 0x1234,
    right: int = 0xABCD,
    half_cycles: int = 4,
) -> ProtocolProgram:
    """Philips I2S stereo 16-bit transmitter (1-BCLK WS-to-MSB delay).

    Pin map: ``SD = uio[0]``, ``BCLK = uio[1]``, ``WS = uio[2]`` (0=Left, 1=Right).
    """
    if half_cycles < 3:
        raise ValueError("half_cycles must be >= 3")
    l16 = left & 0xFFFF
    r16 = right & 0xFFFF
    fifo = [(l16 >> 8) & 0xFF, l16 & 0xFF, (r16 >> 8) & 0xFF, r16 & 0xFF]

    dsl = ProtocolDSL(
        "i2s_stereo_tx",
        lane_cfg={"active_lane": 0, "lane0_mask": 0x07, "lane1_mask": 0x00, "loopback_mask": 0x00},
        metadata={
            "protocol": "Philips I2S 16-bit Stereo TX",
            "left": l16,
            "right": r16,
            "half_cycles": half_cycles,
            "bclk_hz_at_50mhz": round(50_000_000 / (2 * half_cycles), 1),
        },
    )
    dsl.fifo_push(fifo)
    dsl.out(0x00)  # WS=0 (Left), BCLK=0, SD=0
    dsl.oe(0x07)
    # 1-BCLK Philips I2S delay after WS=0 edge (dummy slot)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out(0x02)
    dsl.wait_cycles(half_cycles - 1)
    # Left channel: 2 bytes (16 bits MSB-first), preserving WS=0
    dsl.set_count(1, 2)
    dsl.label("left_byte")
    dsl.load_tx_fifo(lsb=False, open_drain=False)
    dsl.set_count(0, 8)
    dsl.label("left_bit")
    dsl.shift_tx(0, 0, 1, 0, shift=False)
    dsl.wait_cycles(half_cycles - 1)
    dsl.shift_tx(0, 0, 1, 1, shift=True)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "left_bit")
    dsl.loop(1, "left_byte")
    # WS=1 (Right) + 1-BCLK Philips I2S delay slot
    dsl.out(0x04)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out(0x06)
    dsl.wait_cycles(half_cycles - 1)
    # Right channel: 2 bytes (16 bits MSB-first), preserving WS=1
    dsl.set_count(1, 2)
    dsl.label("right_byte")
    dsl.load_tx_fifo(lsb=False, open_drain=False)
    dsl.set_count(0, 8)
    dsl.label("right_bit")
    dsl.shift_tx(0, 0, 1, 0, shift=False)
    dsl.wait_cycles(half_cycles - 1)
    dsl.shift_tx(0, 0, 1, 1, shift=True)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "right_bit")
    dsl.loop(1, "right_byte")
    dsl.out(0x00)
    dsl.mark(0x12)
    dsl.halt()
    return dsl.compile(verify=True)


def build_ws2812b_tx_program(
    grb_bytes: Sequence[int] = (0xA5, 0x3C, 0xF0),
) -> ProtocolProgram:
    """WS2812B 1-wire LED protocol (GRB MSB-first + 50 us reset pulse).

    Uses ``lane0_mask=0x81, loopback_mask=0x80`` so ``uio[7]`` acts as an
    internal 1-cycle scratch loopback for ``SHIFT_TX -> SAMPLE -> JZ`` while
    ``uio[0]`` outputs clean T0H=400ns / T0L=840ns / T1H=800ns / T1L=460ns pulses.
    """
    data = [b & 0xFF for b in grb_bytes]
    if not (1 <= len(data) <= 8):
        raise ValueError("WS2812B payload must be 1..8 bytes")

    dsl = ProtocolDSL(
        "ws2812b_tx",
        lane_cfg={"active_lane": 0, "lane0_mask": 0x81, "lane1_mask": 0x00, "loopback_mask": 0x80},
        metadata={
            "protocol": "WS2812B 1-Wire RGB LED (GRB)",
            "grb_bytes": data,
            "t0h_ns": 400,
            "t0l_ns": 840,
            "t1h_ns": 800,
            "t1l_ns": 460,
            "reset_us": 50.0,
        },
    )
    dsl.fifo_push(data)
    dsl.out(0x00)
    dsl.oe(0x81)
    dsl.set_count(1, len(data))
    dsl.label("byte_loop")
    dsl.load_tx_fifo(lsb=False, open_drain=False)
    dsl.set_count(0, 8)
    dsl.label("bit_loop")
    # Shift next MSB onto internal scratch loopback uio[7]
    dsl.shift_tx(7, 7, 7, 0, shift=True)
    dsl.sample(7, shift=False)
    dsl.jz("send_zero")
    # Bit '1': HIGH 40 cyc (800 ns), LOW 23 cyc (460 ns, +3 cyc at byte boundary)
    dsl.out(0x01)
    dsl.wait_cycles(39)
    dsl.out(0x00)
    dsl.wait_cycles(17)
    dsl.jmp("next_bit")
    # Bit '0': HIGH 20 cyc (400 ns), LOW 42 cyc (840 ns, +3 cyc at byte boundary)
    dsl.label("send_zero")
    dsl.out(0x01)
    dsl.wait_cycles(19)
    dsl.out(0x00)
    dsl.wait_cycles(37)
    dsl.label("next_bit")
    dsl.loop(0, "bit_loop")
    dsl.loop(1, "byte_loop")
    # >= 50 us reset / latch pulse (2500 cycles @ 50 MHz)
    dsl.wait_cycles(2500)
    dsl.mark(0x28)
    dsl.halt()
    return dsl.compile(verify=True)


def build_qspi_nibble_program(
    tx_byte: int = 0xA5,
    half_cycles: int = 2,
) -> ProtocolProgram:
    """Quad-SPI 4-bit-wide nibble TX (2 nibbles) + turnaround + nibble RX (2 nibbles).

    Pin map: ``IO[3:0] = uio[3:0]``, ``CS# = uio[4]``, ``SCLK = uio[5]``.
    """
    if half_cycles < 2:
        raise ValueError("half_cycles must be >= 2")
    hi = (tx_byte >> 4) & 0xF
    lo = tx_byte & 0xF

    dsl = ProtocolDSL(
        "qspi_nibble",
        lane_cfg={"active_lane": 0, "lane0_mask": 0x3F, "lane1_mask": 0x00, "loopback_mask": 0x00},
        metadata={
            "protocol": "Quad-SPI 4-Bit Nibble TX/RX",
            "tx_byte": tx_byte & 0xFF,
            "half_cycles": half_cycles,
            "sclk_hz_at_50mhz": round(50_000_000 / (2 * half_cycles), 1),
        },
    )
    dsl.out(0x10)  # CS#=1, SCLK=0
    dsl.oe(0x3F)   # Drive CS#, SCLK, IO[3:0]
    dsl.wait_cycles(half_cycles)
    # TX nibble 0 (MSB nibble)
    dsl.out(hi)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out(hi | 0x20)
    dsl.wait_cycles(half_cycles - 1)
    # TX nibble 1 (LSB nibble)
    dsl.out(lo)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out(lo | 0x20)
    dsl.wait_cycles(half_cycles - 1)
    # Turnaround: release IO[3:0], keep CS#=0 and SCLK=0
    dsl.oe(0x30)
    dsl.out(0x00)
    dsl.wait_cycles(half_cycles)
    dsl.out(0x20)
    dsl.wait_cycles(half_cycles - 1)
    # RX nibble 0: sample IO3..IO0 MSB-first while SCLK=1
    dsl.out(0x00)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out(0x20)
    dsl.sample(3, shift=True)
    dsl.sample(2, shift=True)
    dsl.sample(1, shift=True)
    dsl.sample(0, shift=True)
    # RX nibble 1: sample IO3..IO0 MSB-first while SCLK=1
    dsl.out(0x00)
    dsl.wait_cycles(half_cycles - 1)
    dsl.out(0x20)
    dsl.sample(3, shift=True)
    dsl.sample(2, shift=True)
    dsl.sample(1, shift=True)
    dsl.sample(0, shift=True)
    # Deassert CS# and publish captured byte
    dsl.out(0x10)
    dsl.mark_sample()
    dsl.halt()
    return dsl.compile(verify=True)


def build_crc16_ccitt_tx_program(
    payload: Sequence[int] = (0x31, 0x32, 0x33, 0x34),
    half_cycles: int = 2,
) -> ProtocolProgram:
    """SPI Mode 0 frame with hardware-appended CRC-16-CCITT (poly 0x1021, init 0xFFFF).

    After shifting ``payload`` from TX FIFO with ``cfg_crc_mode=2``, issuing
    ``CRC_TO_TX_HI`` twice emits ``CRC_HI`` then ``CRC_LO`` (as ``crc_reg_o``
    shifts ``{H, L} -> {L, 0} -> 0``), leaving hardware residue ``0x0000``.
    Pin map: ``MOSI = uio[0]``, ``SCLK = uio[1]``, ``CS# = uio[2]``.
    """
    if half_cycles < 3:
        raise ValueError("half_cycles must be >= 3")
    data = [b & 0xFF for b in payload]
    if not (1 <= len(data) <= 8):
        raise ValueError("CRC-16 payload must be 1..8 bytes")
    expected_crc = crc16_ccitt(data, poly=0x1021, init=0xFFFF)

    dsl = ProtocolDSL(
        "crc16_ccitt_tx",
        lane_cfg={"active_lane": 0, "lane0_mask": 0x07, "lane1_mask": 0x00, "loopback_mask": 0x00},
        crc_cfg={"rx_lsb": 0, "crc_mode": 2, "crc_on_rx": 0, "poly": 0x1021, "seed": 0xFFFF},
        metadata={
            "protocol": "SPI + HW CRC-16-CCITT",
            "payload": data,
            "crc16_ccitt": expected_crc,
            "half_cycles": half_cycles,
        },
    )
    dsl.fifo_push(data)
    dsl.out(0x04)  # CS#=1, SCLK=0, MOSI=0
    dsl.oe(0x07)
    dsl.wait_cycles(half_cycles)
    dsl.out(0x00)  # CS#=0
    # Payload bytes from TX FIFO
    dsl.set_count(1, len(data))
    dsl.label("pay_byte")
    dsl.load_tx_fifo(lsb=False, open_drain=False)
    dsl.set_count(0, 8)
    dsl.label("pay_bit")
    dsl.shift_tx(0, 0, 1, 0, shift=False)
    dsl.wait_cycles(half_cycles - 1)
    dsl.shift_tx(0, 0, 1, 1, shift=True)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "pay_bit")
    dsl.loop(1, "pay_byte")
    # First CRC_TO_TX_HI shifts CRC_HI out and rotates CRC_LO into crc_reg_o[15:8]
    dsl.set_count(1, 2)
    dsl.label("crc_byte")
    dsl.crc_to_tx_hi()
    dsl.set_count(0, 8)
    dsl.label("crc_bit")
    dsl.shift_tx(0, 0, 1, 0, shift=False)
    dsl.wait_cycles(half_cycles - 1)
    dsl.shift_tx(0, 0, 1, 1, shift=True)
    dsl.wait_cycles(half_cycles - 2)
    dsl.loop(0, "crc_bit")
    dsl.loop(1, "crc_byte")
    # Deassert CS#
    dsl.out(0x04)
    dsl.mark(0xC6)
    dsl.halt()
    return dsl.compile(verify=True)


def build_all_postfab_programs() -> Dict[str, Any]:
    """Compile and verify all 7 zero-RTL-change post-fab stretch protocols."""
    usb_l0, usb_l1 = build_usb_ls_dual_lane_programs()
    can = build_can20a_tx_program()
    mdio = build_mdio_read_program()
    i2s = build_i2s_stereo_tx_program()
    ws = build_ws2812b_tx_program()
    qspi = build_qspi_nibble_program()
    crc16 = build_crc16_ccitt_tx_program(half_cycles=3)
    return {
        "usb_ls_lane0_dp": usb_l0,
        "usb_ls_lane1_dm": usb_l1,
        "can20a_tx": can,
        "mdio_read": mdio,
        "i2s_stereo_tx": i2s,
        "ws2812b_tx": ws,
        "qspi_nibble": qspi,
        "crc16_ccitt_tx": crc16,
    }


def emit_postfab_hex(out_path: Path) -> Dict[str, Any]:
    """Emit deterministic ``$readmemh`` vector file for ``test/tb_postfab_protocols.v``."""
    progs = build_all_postfab_programs()
    mem = [0] * 640

    slot_order = [
        "usb_ls_lane0_dp",
        "usb_ls_lane1_dm",
        "can20a_tx",
        "mdio_read",
        "i2s_stereo_tx",
        "ws2812b_tx",
        "qspi_nibble",
        "crc16_ccitt_tx",
    ]
    for slot, key in enumerate(slot_order):
        words = progs[key].words
        if len(words) > PROG_DEPTH:
            raise ValueError(f"{key} exceeds {PROG_DEPTH} words")
        base = slot * 64
        for idx, w in enumerate(words):
            mem[base + idx] = w & 0xFFFF

    fifo_slots = [
        ("usb_ls_lane0_dp", 512),
        ("usb_ls_lane1_dm", 520),
        ("can20a_tx", 528),
        ("i2s_stereo_tx", 536),
        ("ws2812b_tx", 544),
        ("crc16_ccitt_tx", 552),
    ]
    for key, base in fifo_slots:
        for idx, b in enumerate(progs[key].tx_fifo):
            mem[base + idx] = b & 0xFF

    usb_meta = progs["usb_ls_lane0_dp"].metadata
    can_meta = progs["can20a_tx"].metadata
    mdio_meta = progs["mdio_read"].metadata
    i2s_meta = progs["i2s_stereo_tx"].metadata
    ws_meta = progs["ws2812b_tx"].metadata
    qspi_meta = progs["qspi_nibble"].metadata
    crc_meta = progs["crc16_ccitt_tx"].metadata

    mem[576] = progs["usb_ls_lane0_dp"].word_count
    mem[577] = progs["usb_ls_lane1_dm"].word_count
    mem[578] = len(progs["usb_ls_lane0_dp"].tx_fifo)
    mem[579] = usb_meta["stuffed_bit_count"]
    mem[580] = usb_meta["crc5"]
    for i in range(4):
        mem[581 + i] = usb_meta["raw_bytes"][i]

    mem[585] = progs["can20a_tx"].word_count
    mem[586] = len(progs["can20a_tx"].tx_fifo)
    mem[587] = can_meta["stuffed_bit_count"]
    mem[588] = can_meta["std_id"]
    mem[589] = can_meta["crc15"]
    mem[590] = can_meta["payload"][0]
    mem[591] = can_meta["payload"][1]

    mem[592] = progs["mdio_read"].word_count
    mem[593] = mdio_meta["header14"]

    mem[594] = progs["i2s_stereo_tx"].word_count
    mem[595] = len(progs["i2s_stereo_tx"].tx_fifo)
    mem[596] = i2s_meta["left"]
    mem[597] = i2s_meta["right"]

    mem[598] = progs["ws2812b_tx"].word_count
    mem[599] = len(progs["ws2812b_tx"].tx_fifo)
    mem[600] = ws_meta["grb_bytes"][0]
    mem[601] = ws_meta["grb_bytes"][1]
    mem[602] = ws_meta["grb_bytes"][2]

    mem[603] = progs["qspi_nibble"].word_count
    mem[604] = qspi_meta["tx_byte"]

    mem[605] = progs["crc16_ccitt_tx"].word_count
    mem[606] = len(progs["crc16_ccitt_tx"].tx_fifo)
    mem[607] = crc_meta["crc16_ccitt"]
    for i in range(4):
        mem[608 + i] = crc_meta["payload"][i]

    lines = [
        "// Auto-generated by tools/protocol_dsl.py --emit-hex. Do not edit by hand.",
    ]
    for slot, key in enumerate(slot_order):
        lines.append(f"// slot {slot} ({slot*64}..{slot*64+63}): {key} ({progs[key].word_count} words)")
        base = slot * 64
        for idx in range(64):
            lines.append(f"{mem[base + idx]:04x}")
    lines.append("// slot 8 (512..575): TX FIFO bytes")
    for idx in range(512, 576):
        lines.append(f"{mem[idx]:04x}")
    lines.append("// slot 9 (576..639): lengths and golden expectations")
    for idx in range(576, 640):
        lines.append(f"{mem[idx]:04x}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return progs


def render_summary_markdown(progs: Dict[str, ProtocolProgram]) -> str:
    rows = [
        "| Program | Words / 64 | TX FIFO (B) | Safety Verdict | Min / Max Cycles | Key Parameter |",
        "|---|---:|---:|---|---|---|",
    ]
    for key, p in progs.items():
        b = p.bounds
        m = p.metadata
        detail = m.get("protocol", "")
        if "baud_bps_at_50mhz" in m:
            detail += f" ({m['baud_bps_at_50mhz']:.0f} bps)"
        elif "mdc_hz_at_50mhz" in m:
            detail += f" ({m['mdc_hz_at_50mhz']/1e6:.2f} MHz MDC)"
        elif "bclk_hz_at_50mhz" in m:
            detail += f" ({m['bclk_hz_at_50mhz']/1e6:.2f} MHz BCLK)"
        elif "sclk_hz_at_50mhz" in m:
            detail += f" ({m['sclk_hz_at_50mhz']/1e6:.2f} MHz SCLK)"
        elif "crc16_ccitt" in m:
            detail += f" (CRC=0x{m['crc16_ccitt']:04x})"
        rows.append(
            f"| `{key}` | `{p.word_count}` | `{len(p.tx_fifo)}` | `{p.safety.get('verdict')}` "
            f"| `{b.get('min_cycles')} / {b.get('max_cycles')}` | {detail} |"
        )
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Declarative ProtocolDSL compiler")
    parser.add_argument("--list", action="store_true", help="List all 7 stretch programs as JSON")
    parser.add_argument("--summary-md", action="store_true", help="Print Markdown summary table")
    parser.add_argument("--emit-hex", type=Path, help="Emit $readmemh vector file for Verilog bench")
    args = parser.parse_args()

    if args.emit_hex:
        progs = emit_postfab_hex(args.emit_hex)
    else:
        progs = build_all_postfab_programs()

    if args.summary_md:
        print(render_summary_markdown(progs))
    elif args.list or not args.emit_hex:
        print(json.dumps({k: v.to_dict() for k, v in progs.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
