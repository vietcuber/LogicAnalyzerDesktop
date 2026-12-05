from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .decoder import DecodeEvent, decode_i2c, decode_pwm, decode_spi, decode_uart
from .waveform import format_time


MAX_VISIBLE_EVENTS = 10_000


class ProtocolDecoderDialog(QDialog):
    def __init__(
        self,
        samples: bytes | bytearray,
        sampling_rate_hz: int,
        parent=None,
    ):
        super().__init__(parent)
        self._samples = bytes(samples)
        self._sampling_rate_hz = sampling_rate_hz
        self.setWindowTitle("Protocol Decoder")
        self.resize(900, 600)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.protocol_combo = QComboBox()
        self.protocol_combo.addItems(("UART", "I2C", "SPI", "PWM"))
        form.addRow("Protocol", self.protocol_combo)
        layout.addLayout(form)

        self.options_stack = QStackedWidget()
        self._make_uart_options()
        self._make_i2c_options()
        self._make_spi_options()
        self._make_pwm_options()
        layout.addWidget(self.options_stack)

        actions = QHBoxLayout()
        self.decode_button = QPushButton("Decode capture")
        self.decode_button.setDefault(True)
        actions.addWidget(self.decode_button)
        actions.addStretch(1)
        self.status_label = QLabel("Configure the protocol, then decode.")
        self.status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        actions.addWidget(self.status_label, 1)
        layout.addLayout(actions)

        self.results_table = QTableWidget(0, 5)
        self.results_table.setHorizontalHeaderLabels(
            ("Protocol", "Start", "End", "Data", "Details")
        )
        self.results_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.results_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.results_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.results_table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        self.protocol_combo.currentIndexChanged.connect(
            self.options_stack.setCurrentIndex
        )
        self.decode_button.clicked.connect(self._decode)

    def _channel_combo(self, include_none: bool = False) -> QComboBox:
        combo = QComboBox()
        if include_none:
            combo.addItem("None", None)
        for channel in range(8):
            combo.addItem(f"CH{channel}", channel)
        return combo

    def _make_uart_options(self) -> None:
        page = QWidget()
        form = QFormLayout(page)
        self.uart_channel = self._channel_combo()
        self.uart_baud = QSpinBox()
        self.uart_baud.setRange(1, 2_000_000)
        self.uart_baud.setValue(9_600)
        self.uart_data_bits = QSpinBox()
        self.uart_data_bits.setRange(5, 9)
        self.uart_data_bits.setValue(8)
        self.uart_parity = QComboBox()
        self.uart_parity.addItem("None", "none")
        self.uart_parity.addItem("Even", "even")
        self.uart_parity.addItem("Odd", "odd")
        self.uart_stop_bits = QComboBox()
        self.uart_stop_bits.addItem("1", 1)
        self.uart_stop_bits.addItem("2", 2)
        self.uart_idle = QComboBox()
        self.uart_idle.addItem("High", True)
        self.uart_idle.addItem("Low (inverted)", False)
        form.addRow("RX channel", self.uart_channel)
        form.addRow("Baud rate", self.uart_baud)
        form.addRow("Data bits", self.uart_data_bits)
        form.addRow("Parity", self.uart_parity)
        form.addRow("Stop bits", self.uart_stop_bits)
        form.addRow("Idle level", self.uart_idle)
        self.options_stack.addWidget(page)

    def _make_i2c_options(self) -> None:
        page = QWidget()
        form = QFormLayout(page)
        self.i2c_scl = self._channel_combo()
        self.i2c_sda = self._channel_combo()
        self.i2c_sda.setCurrentIndex(1)
        form.addRow("SCL channel", self.i2c_scl)
        form.addRow("SDA channel", self.i2c_sda)
        self.options_stack.addWidget(page)

    def _make_spi_options(self) -> None:
        page = QWidget()
        form = QFormLayout(page)
        self.spi_clock = self._channel_combo()
        self.spi_data = self._channel_combo()
        self.spi_data.setCurrentIndex(1)
        self.spi_cs = self._channel_combo()
        self.spi_cs.setCurrentIndex(2)
        self.spi_mode = QComboBox()
        for mode in range(4):
            self.spi_mode.addItem(str(mode), mode)
        self.spi_word_size = QSpinBox()
        self.spi_word_size.setRange(4, 32)
        self.spi_word_size.setValue(8)
        self.spi_bit_order = QComboBox()
        self.spi_bit_order.addItem("MSB first", "msb")
        self.spi_bit_order.addItem("LSB first", "lsb")
        self.spi_cs_polarity = QComboBox()
        self.spi_cs_polarity.addItem("Active low", True)
        self.spi_cs_polarity.addItem("Active high", False)
        form.addRow("Clock channel", self.spi_clock)
        form.addRow("Data channel (MOSI or MISO)", self.spi_data)
        form.addRow("CS channel", self.spi_cs)
        form.addRow("SPI mode", self.spi_mode)
        form.addRow("Word size", self.spi_word_size)
        form.addRow("Bit order", self.spi_bit_order)
        form.addRow("CS polarity", self.spi_cs_polarity)
        self.options_stack.addWidget(page)

    def _make_pwm_options(self) -> None:
        page = QWidget()
        form = QFormLayout(page)
        self.pwm_channel = self._channel_combo()
        self.pwm_polarity = QComboBox()
        self.pwm_polarity.addItem("Active high", True)
        self.pwm_polarity.addItem("Active low", False)
        form.addRow("Signal channel", self.pwm_channel)
        form.addRow("Pulse polarity", self.pwm_polarity)
        self.options_stack.addWidget(page)

    def _decode(self) -> None:
        protocol = self.protocol_combo.currentText()
        try:
            events = self._decode_selected_protocol(protocol)
        except ValueError as exc:
            self.results_table.setRowCount(0)
            self.status_label.setText(f"Decode failed: {exc}")
            return

        self._show_events(events)

    def _decode_selected_protocol(self, protocol: str) -> list[DecodeEvent]:
        if protocol == "UART":
            return decode_uart(
                self._samples,
                self._sampling_rate_hz,
                channel=self.uart_channel.currentData(),
                baud_rate=self.uart_baud.value(),
                data_bits=self.uart_data_bits.value(),
                parity=self.uart_parity.currentData(),
                stop_bits=self.uart_stop_bits.currentData(),
                idle_high=self.uart_idle.currentData(),
            )
        if protocol == "I2C":
            return decode_i2c(
                self._samples,
                scl_channel=self.i2c_scl.currentData(),
                sda_channel=self.i2c_sda.currentData(),
            )
        if protocol == "SPI":
            mode = self.spi_mode.currentData()
            return decode_spi(
                self._samples,
                clock_channel=self.spi_clock.currentData(),
                data_channel=self.spi_data.currentData(),
                cs_channel=self.spi_cs.currentData(),
                cpol=mode // 2,
                cpha=mode % 2,
                word_size=self.spi_word_size.value(),
                bit_order=self.spi_bit_order.currentData(),
                cs_active_low=self.spi_cs_polarity.currentData(),
            )
        return decode_pwm(
            self._samples,
            self._sampling_rate_hz,
            channel=self.pwm_channel.currentData(),
            active_high=self.pwm_polarity.currentData(),
        )

    def _show_events(self, events: list[DecodeEvent]) -> None:
        shown_events = events[:MAX_VISIBLE_EVENTS]
        self.results_table.setRowCount(len(shown_events))
        for row, event in enumerate(shown_events):
            values = (
                event.protocol,
                self._format_position(event.start_sample),
                self._format_position(event.end_sample),
                event.value,
                event.details,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if not event.valid:
                    item.setForeground(Qt.GlobalColor.red)
                self.results_table.setItem(row, column, item)

        if not events:
            self.status_label.setText("No matching protocol events found.")
        elif len(events) > MAX_VISIBLE_EVENTS:
            self.status_label.setText(
                f"Decoded {len(events):,} events; showing the first "
                f"{MAX_VISIBLE_EVENTS:,}."
            )
        else:
            self.status_label.setText(f"Decoded {len(events):,} events.")

    def _format_position(self, sample_index: int) -> str:
        return (
            f"{sample_index:,} "
            f"({format_time(sample_index / self._sampling_rate_hz)})"
        )
