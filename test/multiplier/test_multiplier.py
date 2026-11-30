"""Arithmetic tests for Lathica's PR #32.

The current RTL is combinational. Handshake, latency and reset behavior
are not verified here. Halfway values round away from zero in this RTL;
the separate team Python model uses a different negative halfway rule.
"""

import random

import cocotb
from cocotb.triggers import Timer


def expected_result(a, b, fmt):
    """Inputs are signed integers; return the expected 16-bit bit pattern."""
    product = a * b
    scale = 128 if fmt == 0 else 16384
    whole, remainder = divmod(abs(product), scale)
    if 2 * remainder >= scale:
        whole += 1
    rounded = -whole if product < 0 else whole
    return max(-32768, min(32767, rounded)) & 0xFFFF


async def initialize(dut):
    dut.clk.value = 0
    dut.rst_n.value = 1
    dut.op1.value = 0
    dut.op2.value = 0
    dut.fmt.value = 0
    await Timer(10, units="ns")


async def check_product(dut, a, b, fmt):
    dut.op1.value = a & 0xFFFF
    dut.op2.value = b & 0xFFFF
    dut.fmt.value = fmt
    await Timer(10, units="ns")
    actual = int(dut.result.value)
    expected = expected_result(a, b, fmt)
    assert actual == expected, (
        f"a={a}, b={b}, fmt={fmt}: "
        f"expected 0x{expected:04x}, got 0x{actual:04x}"
    )


@cocotb.test()
async def directed_products(dut):
    await initialize(dut)
    values = [-32768, -32767, -16384, -129, -128, -1,
              0, 1, 127, 128, 129, 16384, 32766, 32767]
    for fmt in (0, 1):
        for a in values:
            for b in values:
                await check_product(dut, a, b, fmt)


@cocotb.test()
async def rounding_and_saturation(dut):
    await initialize(dut)
    for fmt, scale in ((0, 128), (1, 16384)):
        # Just below, at, and above half, including negative products.
        for b in (scale // 2 - 1, scale // 2, scale // 2 + 1,
                  scale + scale // 2 - 1, scale + scale // 2,
                  scale + scale // 2 + 1):
            for sign_a in (-1, 1):
                for sign_b in (-1, 1):
                    await check_product(dut, sign_a, sign_b * b, fmt)
        # Results near the signed limits, then well beyond them.
        for a in (32766, 32767, -32767, -32768):
            for b in (scale - 1, scale, scale + 1, 32767, -32768):
                await check_product(dut, a, b, fmt)


@cocotb.test()
async def random_products(dut):
    await initialize(dut)
    rng = random.Random(0xA51C)
    for fmt in (0, 1):
        for _ in range(5000):
            a = rng.randint(-32768, 32767)
            b = rng.randint(-32768, 32767)
            await check_product(dut, a, b, fmt)
