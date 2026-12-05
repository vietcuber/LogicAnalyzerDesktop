import unittest

from app.decoder import decode_i2c, decode_pwm, decode_spi, decode_uart


def _uart_samples(value, *, data_bits=8, parity="none", stop_bits=1, oversample=16):
    bits = [1, 0]
    data = [(value >> bit) & 1 for bit in range(data_bits)]
    bits.extend(data)
    if parity == "even":
        bits.append(sum(data) % 2)
    elif parity == "odd":
        bits.append(1 - sum(data) % 2)
    bits.extend([1] * stop_bits)
    samples = [1] * oversample
    for bit in bits:
        samples.extend([bit] * oversample)
    return bytearray(samples)


def _i2c_samples():
    samples = []

    def levels(scl, sda, count=2):
        samples.extend([scl | (sda << 1)] * count)

    levels(1, 1)
    levels(1, 0)
    for byte in (0xA0, 0x5A):
        for bit in range(7, -1, -1):
            levels(0, (byte >> bit) & 1)
            levels(1, (byte >> bit) & 1)
        levels(0, 0)
        levels(1, 0)
    levels(0, 0)
    levels(1, 0)
    levels(1, 1)
    return bytearray(samples)


def _spi_samples(value):
    samples = [0b100]

    def append(clock, data, selected):
        samples.append(clock | (data << 1) | (int(not selected) << 2))

    append(0, 0, True)
    for bit in range(7, -1, -1):
        data = (value >> bit) & 1
        append(0, data, True)
        append(1, data, True)
    append(0, 0, True)
    append(0, 0, False)
    return bytearray(samples)


class ProtocolDecoderTests(unittest.TestCase):
    def test_decodes_uart_data_and_parity(self):
        samples = _uart_samples(ord("A"), parity="even")
        event, = decode_uart(
            samples,
            sampling_rate_hz=16_000,
            channel=0,
            baud_rate=1_000,
            parity="even",
        )

        self.assertEqual(event.value, "0x41")
        self.assertEqual(event.start_sample, 32)
        self.assertIn("ASCII 'A'", event.details)
        self.assertTrue(event.valid)

        invalid = bytearray(samples)
        parity_sample = 32 + round(9.5 * 16)
        invalid[parity_sample] ^= 1
        event, = decode_uart(
            invalid,
            sampling_rate_hz=16_000,
            channel=0,
            baud_rate=1_000,
            parity="even",
        )
        self.assertFalse(event.valid)
        self.assertIn("parity error", event.details)

    def test_uart_rejects_undersampled_capture(self):
        with self.assertRaisesRegex(ValueError, "twice"):
            decode_uart([0, 1], sampling_rate_hz=1_000, baud_rate=600)

    def test_decodes_i2c_address_data_ack_and_stop(self):
        events = decode_i2c(_i2c_samples(), scl_channel=0, sda_channel=1)

        self.assertEqual(
            [event.value for event in events],
            ["START", "0x50 W", "0x5A", "STOP"],
        )
        self.assertIn("ACK", events[1].details)
        self.assertIn("ACK", events[2].details)
        self.assertTrue(all(event.valid for event in events))

    def test_i2c_rejects_duplicate_signal_channels(self):
        with self.assertRaisesRegex(ValueError, "different channels"):
            decode_i2c([0, 1], scl_channel=2, sda_channel=2)

    def test_decodes_spi_mode_zero_word(self):
        event, = decode_spi(
            _spi_samples(0xA5),
            clock_channel=0,
            data_channel=1,
            cs_channel=2,
            cpol=0,
            cpha=0,
        )

        self.assertEqual(event.value, "0xA5")
        self.assertIn("mode 0", event.details)
        self.assertTrue(event.valid)

    def test_reports_incomplete_spi_word(self):
        samples = _spi_samples(0xA5)[:-3]
        events = decode_spi(samples)

        self.assertEqual(len(events), 1)
        self.assertFalse(events[0].valid)
        self.assertIn("Incomplete word", events[0].details)

    def test_measures_pwm_frequency_period_and_duty_cycle(self):
        samples = bytearray(30)
        for start, end in ((2, 5), (12, 15), (22, 25)):
            samples[start:end] = b"\x01" * (end - start)

        events = decode_pwm(
            samples,
            sampling_rate_hz=1_000,
            channel=0,
        )

        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].value, "100 Hz")
        self.assertIn("Period 10 samples", events[0].details)
        self.assertIn("active duty 30%", events[0].details)
        self.assertEqual((events[0].start_sample, events[0].end_sample), (2, 12))

    def test_empty_capture_returns_no_events(self):
        self.assertEqual(
            decode_uart([], 16_000, baud_rate=1_000),
            [],
        )
        self.assertEqual(decode_i2c([]), [])
        self.assertEqual(decode_spi([]), [])
        self.assertEqual(decode_pwm([], 1_000), [])


if __name__ == "__main__":
    unittest.main()
