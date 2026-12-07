import unittest

from .serialization import (pack_f16_output, pack_input, pack_state,
                            unpack_f16_output, unpack_input, unpack_state)


class SerializationTests(unittest.TestCase):
    def test_input_layouts_with_literal_words(self):
        for f, shift, literal in [(16, 34, 0x0000000e1234ffff), (18, 36, 0x000000381234ffff)]:
            self.assertEqual(pack_input(f, 65535, 0x1234, False, True, 3), literal)
            self.assertEqual(unpack_input(f, literal), (65535, 0x1234, False, True, 3))
            for fields in [(0, 0, False, False, 0), (65535, 2**f - 1, False, True, 2**(64-shift)-1),
                           (65535, 0, True, True, 2**(64-shift)-1)]:
                self.assertEqual(unpack_input(f, pack_input(f, *fields)), fields)
        # Untagged words require the caller to retain the format identity.
        with self.assertRaisesRegex(ValueError, "Bypass"):
            unpack_input(18, pack_input(16, 1, 2, False, True, 3))
        self.assertNotEqual(unpack_input(18, pack_input(16, 1, 2, False, True, 0)),
                            (1, 2, False, True, 0))

    def test_f16_output_and_reserved_bits(self):
        state = (0x7654321, True)
        self.assertEqual(pack_f16_output(state, 3), 0x0000000c0f654321)
        self.assertEqual(unpack_f16_output(pack_f16_output(state, 2**30 - 1)), (state, 2**30 - 1))
        self.assertEqual(unpack_f16_output(0), ((0, False), 0))
        for bit in range(28, 34):
            with self.assertRaises(ValueError):
                unpack_f16_output(1 << bit)

    def test_external_candidates(self):
        for f, width in [(16, 4), (18, 4), (23, 5), (23, 8)]:
            cap = 2**(f + 11) - 1
            for state in [(0, False), (cap, False), (cap, True)]:
                raw = pack_state(f, width, state)
                self.assertEqual(len(raw), width)
                self.assertEqual(unpack_state(f, width, raw), state)
            with self.assertRaises(ValueError):
                unpack_state(f, width, (2**(f + 12)).to_bytes(width, "little"))
            with self.assertRaises(ValueError):
                pack_state(f, width, (cap + 1, False))
        self.assertEqual(pack_state(23, 5, (1, True)), bytes.fromhex("0100000004"))
        self.assertEqual(pack_state(18, 4, (1, True)), bytes.fromhex("01000020"))
        with self.assertRaises(ValueError):
            unpack_state(16, 4, pack_state(18, 4, (0, True)))
        with self.assertRaises(ValueError):
            unpack_state(23, 8, pack_state(23, 5, (0, True)))

    def test_bad_input_fields(self):
        for fields in [(65536, 0, False, False, 0), (1, 2**18, False, False, 0),
                       (1, 1, True, False, 0), (1, 0, False, True, 2**28),
                       (1, 0, False, 1, 0)]:
            with self.assertRaises(ValueError):
                pack_input(18, *fields)
        for fraction, word in [(23, 0), (18, 2**64), (16, (1 << 32) | (1 << 16))]:
            with self.assertRaises(ValueError):
                unpack_input(fraction, word)
