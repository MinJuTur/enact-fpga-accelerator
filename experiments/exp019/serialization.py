"""Historical word layouts and EXP-019 F23 external state candidates."""
from .pe import flag, unsigned


def input_shift(fraction):
    if fraction not in (16, 18):
        raise ValueError("Historical input is defined for F16/F18")
    return 18 + fraction


def pack_input(fraction, count, q, bypass, last, addr):
    shift = input_shift(fraction)
    count, q, addr = unsigned(count, 16), unsigned(q, fraction), unsigned(addr, 64 - shift)
    if flag(bypass) and q:
        raise ValueError("Bypass requires zero q payload")
    return (count | (q << 16) | (int(bypass) << (shift - 2))
            | (int(flag(last)) << (shift - 1)) | (addr << shift))


def unpack_input(fraction, word):
    shift = input_shift(fraction)
    word = unsigned(word, 64)
    fields = (word & 65535, (word >> 16) & ((1 << fraction) - 1),
              bool(word & (1 << (shift - 2))), bool(word & (1 << (shift - 1))), word >> shift)
    if fields[2] and fields[1]:
        raise ValueError("Bypass requires zero q payload")
    return fields


def external_bits(fraction, width):
    if (fraction, width) not in ((16, 4), (18, 4), (23, 5), (23, 8)):
        raise ValueError("Unsupported external format")
    return fraction + 11


def pack_state(fraction, width, state):
    bits = external_bits(fraction, width)
    value, overflow = state
    word = unsigned(value, bits) | (int(flag(overflow)) << bits)
    return word.to_bytes(width, "little")


def unpack_state(fraction, width, payload):
    bits = external_bits(fraction, width)
    if not isinstance(payload, bytes) or len(payload) != width:
        raise ValueError("Incorrect external payload length or type")
    word = int.from_bytes(payload, "little")
    if word >> (bits + 1):
        raise ValueError("Nonzero reserved bits")
    return word & ((1 << bits) - 1), bool(word >> bits)


def pack_f16_output(state, addr):
    return int.from_bytes(pack_state(16, 4, state), "little") | (unsigned(addr, 30) << 34)


def unpack_f16_output(word):
    word = unsigned(word, 64)
    if (word >> 32) & 3:
        raise ValueError("Nonzero reserved bits")
    return unpack_state(16, 4, (word & 0xffffffff).to_bytes(4, "little")), word >> 34
