from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class DecodeEvent:
    protocol: str
    start_sample: int
    end_sample: int
    value: str
    details: str
    valid: bool = True


def decode_uart(
    samples: Sequence[int],
    sampling_rate_hz: int,
    channel: int = 0,
    baud_rate: int = 9_600,
    data_bits: int = 8,
    parity: str = "none",
    stop_bits: int = 1,
    idle_high: bool = True,
) -> list[DecodeEvent]:
    _validate_channel(channel)
    _validate_rate(sampling_rate_hz)
    _validate_rate(baud_rate, "Baud rate")
    if sampling_rate_hz / baud_rate < 2:
        raise ValueError("Sampling rate must be at least twice the UART baud rate")
    if not 5 <= data_bits <= 9:
        raise ValueError("UART data bits must be between 5 and 9")
    if parity not in ("none", "even", "odd"):
        raise ValueError("UART parity must be none, even, or odd")
    if stop_bits not in (1, 2):
        raise ValueError("UART stop bits must be 1 or 2")
    if not samples:
        return []

    bit_period = sampling_rate_hz / baud_rate
    idle_level = int(idle_high)
    start_level = 1 - idle_level
    previous_level = (samples[0] >> channel) & 1
    events = []
    index = 1

    while index < len(samples):
        level = (samples[index] >> channel) & 1
        if previous_level != idle_level or level != start_level:
            previous_level = level
            index += 1
            continue

        start = index

        def sample_bit(bit_offset: float) -> int | None:
            sample_index = start + round(bit_offset * bit_period)
            if sample_index >= len(samples):
                return None
            return (samples[sample_index] >> channel) & 1

        if sample_bit(0.5) != start_level:
            previous_level = level
            index += 1
            continue

        total_bits = 1 + data_bits + (parity != "none") + stop_bits
        end = min(
            len(samples) - 1,
            start + round(total_bits * bit_period),
        )
        value = 0
        data_ones = 0
        incomplete = False
        for bit_index in range(data_bits):
            bit = sample_bit(1.5 + bit_index)
            if bit is None:
                incomplete = True
                break
            value |= bit << bit_index
            data_ones += bit

        errors = []
        if not incomplete and parity != "none":
            parity_bit = sample_bit(1.5 + data_bits)
            if parity_bit is None:
                incomplete = True
            else:
                expected_parity = (
                    data_ones % 2
                    if parity == "even"
                    else 1 - data_ones % 2
                )
                if parity_bit != expected_parity:
                    errors.append("parity error")

        if not incomplete:
            stop_start = 1.5 + data_bits + (parity != "none")
            for stop_index in range(stop_bits):
                stop_bit = sample_bit(stop_start + stop_index)
                if stop_bit is None:
                    incomplete = True
                    break
                if stop_bit != idle_level:
                    errors.append("framing error")
                    break

        format_name = f"{data_bits}{parity[0].upper() if parity != 'none' else 'N'}{stop_bits}"
        if incomplete:
            details = f"{format_name}; incomplete frame"
            events.append(
                DecodeEvent("UART", start, end, f"0x{value:02X}", details, False)
            )
            break

        if errors:
            details = f"{format_name}; " + ", ".join(errors)
        else:
            character = (
                f"ASCII {chr(value)!r}"
                if 32 <= value <= 126
                else "non-printable"
            )
            details = f"{format_name}; {character}"
        events.append(
            DecodeEvent(
                "UART",
                start,
                end,
                f"0x{value:02X}",
                details,
                not errors,
            )
        )
        previous_level = idle_level
        index = max(index + 1, start + round(total_bits * bit_period))

    return events


def decode_i2c(
    samples: Sequence[int],
    scl_channel: int = 0,
    sda_channel: int = 1,
) -> list[DecodeEvent]:
    _validate_channel(scl_channel)
    _validate_channel(sda_channel)
    if scl_channel == sda_channel:
        raise ValueError("I2C SCL and SDA must use different channels")
    if not samples:
        return []

    events = []
    active = False
    first_byte = True
    bits = []
    byte_start = 0

    for index in range(1, len(samples)):
        previous = samples[index - 1]
        current = samples[index]
        previous_scl = (previous >> scl_channel) & 1
        current_scl = (current >> scl_channel) & 1
        previous_sda = (previous >> sda_channel) & 1
        current_sda = (current >> sda_channel) & 1

        if previous_scl and current_scl and previous_sda != current_sda:
            if previous_sda and not current_sda:
                events.append(
                    DecodeEvent(
                        "I2C",
                        index,
                        index,
                        "RESTART" if active else "START",
                        "Repeated START condition" if active else "START condition",
                    )
                )
                active = True
                first_byte = True
                bits.clear()
            else:
                if active:
                    events.append(
                        DecodeEvent("I2C", index, index, "STOP", "STOP condition")
                    )
                active = False
                bits.clear()
            continue

        if not active or previous_scl or not current_scl:
            continue

        if not bits:
            byte_start = index
        bits.append(current_sda)
        if len(bits) != 9:
            continue

        byte_value = 0
        for bit in bits[:8]:
            byte_value = (byte_value << 1) | bit
        acknowledged = bits[8] == 0
        ack_text = "ACK" if acknowledged else "NACK"
        if first_byte:
            address = byte_value >> 1
            direction = "read" if byte_value & 1 else "write"
            events.append(
                DecodeEvent(
                    "I2C",
                    byte_start,
                    index,
                    f"0x{address:02X} {direction[0].upper()}",
                    f"Address 0x{address:02X} ({direction}), {ack_text}",
                )
            )
            first_byte = False
        else:
            events.append(
                DecodeEvent(
                    "I2C",
                    byte_start,
                    index,
                    f"0x{byte_value:02X}",
                    ack_text,
                )
            )
        bits.clear()

    if active and bits:
        events.append(
            DecodeEvent(
                "I2C",
                byte_start,
                len(samples) - 1,
                "Partial byte",
                f"Incomplete I2C byte: {len(bits)}/9 clock bits",
                False,
            )
        )

    return events


def decode_spi(
    samples: Sequence[int],
    clock_channel: int = 0,
    data_channel: int = 1,
    cs_channel: int = 2,
    cpol: int = 0,
    cpha: int = 0,
    word_size: int = 8,
    bit_order: str = "msb",
    cs_active_low: bool = True,
) -> list[DecodeEvent]:
    for channel in (clock_channel, data_channel, cs_channel):
        _validate_channel(channel)
    if len({clock_channel, data_channel, cs_channel}) != 3:
        raise ValueError("SPI clock, data, and CS must use different channels")
    if cpol not in (0, 1) or cpha not in (0, 1):
        raise ValueError("SPI CPOL and CPHA must each be 0 or 1")
    if not 4 <= word_size <= 32:
        raise ValueError("SPI word size must be between 4 and 32 bits")
    if bit_order not in ("msb", "lsb"):
        raise ValueError("SPI bit order must be msb or lsb")
    if not samples:
        return []

    cs_active = 0 if cs_active_low else 1
    events = []
    active = ((samples[0] >> cs_channel) & 1) == cs_active
    word = 0
    bit_count = 0
    word_start = None
    frame_start = 0

    def finish_partial(end_sample: int) -> None:
        if bit_count:
            events.append(
                DecodeEvent(
                    "SPI",
                    word_start if word_start is not None else frame_start,
                    end_sample,
                    f"0x{word:0{(bit_count + 3) // 4}X}",
                    f"Incomplete word: {bit_count}/{word_size} bits",
                    False,
                )
            )

    for index in range(1, len(samples)):
        previous = samples[index - 1]
        current = samples[index]
        was_active = active
        active = ((current >> cs_channel) & 1) == cs_active
        if active and not was_active:
            frame_start = index
            word = 0
            bit_count = 0
            word_start = None
        elif was_active and not active:
            finish_partial(index)
            word = 0
            bit_count = 0
            word_start = None
            continue

        if not active:
            continue

        previous_clock = (previous >> clock_channel) & 1
        current_clock = (current >> clock_channel) & 1
        if previous_clock == current_clock:
            continue

        leading_edge = current_clock != cpol
        sampling_edge = (
            leading_edge and cpha == 0
        ) or (
            not leading_edge and cpha == 1
        )
        if not sampling_edge:
            continue

        if word_start is None:
            word_start = index
        data_bit = (current >> data_channel) & 1
        if bit_order == "msb":
            word = (word << 1) | data_bit
        else:
            word |= data_bit << bit_count
        bit_count += 1
        if bit_count == word_size:
            events.append(
                DecodeEvent(
                    "SPI",
                    word_start,
                    index,
                    f"0x{word:0{(word_size + 3) // 4}X}",
                    f"{word_size}-bit {bit_order.upper()}-first, mode {cpol * 2 + cpha}",
                )
            )
            word = 0
            bit_count = 0
            word_start = None

    if active:
        finish_partial(len(samples) - 1)

    return events


def decode_pwm(
    samples: Sequence[int],
    sampling_rate_hz: int,
    channel: int = 0,
    active_high: bool = True,
) -> list[DecodeEvent]:
    _validate_channel(channel)
    _validate_rate(sampling_rate_hz)
    if not samples:
        return []

    active_level = int(active_high)
    previous_level = (samples[0] >> channel) & 1
    previous_rising = None
    falling = None
    events = []

    for index in range(1, len(samples)):
        current_level = (samples[index] >> channel) & 1
        if current_level == previous_level:
            continue

        if current_level == active_level:
            if previous_rising is not None and falling is not None:
                period_samples = index - previous_rising
                pulse_samples = falling - previous_rising
                if period_samples > 0 and 0 < pulse_samples < period_samples:
                    frequency = sampling_rate_hz / period_samples
                    duty_cycle = pulse_samples / period_samples * 100
                    details = (
                        f"Period {period_samples} samples "
                        f"({period_samples / sampling_rate_hz:.6g} s); "
                        f"active pulse {pulse_samples} samples "
                        f"({pulse_samples / sampling_rate_hz:.6g} s); "
                        f"active duty {duty_cycle:.4g}%"
                    )
                    events.append(
                        DecodeEvent(
                            "PWM",
                            previous_rising,
                            index,
                            f"{frequency:.6g} Hz",
                            details,
                        )
                    )
            previous_rising = index
            falling = None
        elif previous_rising is not None:
            falling = index
        previous_level = current_level

    return events


def _validate_channel(channel: int) -> None:
    if (
        not isinstance(channel, int)
        or isinstance(channel, bool)
        or not 0 <= channel < 8
    ):
        raise ValueError("Channel index must be between 0 and 7")


def _validate_rate(rate_hz: int, name: str = "Sampling rate") -> None:
    if (
        not isinstance(rate_hz, int)
        or isinstance(rate_hz, bool)
        or rate_hz <= 0
    ):
        raise ValueError(f"{name} must be a positive integer")
