"""
Smart AGV charging bay window (PyQt6) for station plc-bay-01
Group A MB, FSB32104 IoT and Data Analytics

Does the same job as plc_bridge.py (PLC <-> MQTT) and shows the bay live.
Keep plc_bridge.py in the same folder. Do not run both at once.

Install:  pip install PyQt6 pyserial paho-mqtt
Run:      python plc_ui.py
"""
import json
import queue
import sys
import time

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QCheckBox, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout,
                             QWidget)

from plc_bridge import (BROKER, BROKER_PORT, CMD_WORD, GROUP, HEARTBEAT_S, POLL_S,
                        STATUS_WORD, FakePlc, HostLinkPlc, make_client, set_bit, utc_now)

STATION = "plc-bay-01"
DATA_TOPIC = f"{GROUP}/{STATION}/data"
CMD_TOPIC = f"{GROUP}/{STATION}/cmd"


class Args:
    def __init__(self, broker, broker_port):
        self.broker = broker
        self.broker_port = broker_port


class Bridge(QThread):
    """Talks to the PLC and the broker without freezing the window."""
    state = pyqtSignal(int, int, int, int)  # request, arrived, door, relay
    log = pyqtSignal(str)
    problem = pyqtSignal(str)

    def __init__(self, port, broker, broker_port, fake):
        super().__init__()
        self.port, self.fake = port, fake
        self.args = Args(broker, broker_port)
        self.commands = queue.Queue()
        self.arrivals = queue.Queue()  # from the AGV button, not sent over MQTT
        self.client = None
        self.running = True

    def request(self, value):
        """Publish a dock request, the same way Node-RED will."""
        if self.client is None or not self.client.is_connected():
            self.log.emit("Not connected to the broker yet, request not sent")
            return
        self.client.publish(CMD_TOPIC, json.dumps({"v": 1, "dock_request": value}), qos=1)
        self.log.emit(f"Sent dock_request={value} to {CMD_TOPIC}")

    def arrive(self, value):
        """Simulated bay sensor: written straight to the PLC."""
        self.arrivals.put(value)

    def stop(self):
        self.running = False
        self.wait()

    def run(self):
        plc = None
        try:
            plc = FakePlc(auto=False) if self.fake else HostLinkPlc(self.port, 9600)
            self.client = make_client(self.args, CMD_TOPIC, self.commands)
            self.loop(plc)
        except Exception as error:  # wrong COM port, broker unreachable
            self.problem.emit(str(error))
        finally:
            if self.client is not None:
                self.client.loop_stop()
                self.client.disconnect()
            if plc is not None and not self.fake:
                plc.ser.close()

    def loop(self, plc):
        pending, arrival, shown = None, None, None
        last, last_sent, last_error = None, 0.0, None
        while self.running:
            while not self.commands.empty():
                pending = self.commands.get()
            while not self.arrivals.empty():
                arrival = self.arrivals.get()
            try:
                if pending is not None:
                    set_bit(plc, 0, pending)
                    self.log.emit(f"Wrote dock_request={pending} to CIO {CMD_WORD}")
                    pending = None
                if arrival is not None:
                    set_bit(plc, 1, arrival)
                    self.log.emit(f"Wrote agv_arrived={arrival} to bit {CMD_WORD}.01")
                    arrival = None
                command = plc.read_word(CMD_WORD)
                status = plc.read_word(STATUS_WORD)
            except Exception as error:
                if str(error) != last_error:
                    last_error = str(error)
                    self.problem.emit(last_error)
                last = shown = None
                time.sleep(1)
                continue
            last_error = None
            arrived = command >> 1 & 1
            now = (command & 1, status & 1, status >> 1 & 1)
            if (now, arrived) != shown:
                self.state.emit(now[0], arrived, now[1], now[2])
                shown = (now, arrived)
            if now != last or time.monotonic() - last_sent >= HEARTBEAT_S:
                payload = json.dumps({"v": 1, "station_id": STATION, "ts": utc_now(),
                                      "dock_request": now[0], "bay_door_open": now[1],
                                      "charging_relay": now[2]})
                self.client.publish(DATA_TOPIC, payload, qos=1)
                self.log.emit(f"Published {payload}")
                last, last_sent = now, time.monotonic()
            time.sleep(POLL_S)


class Lamp(QFrame):
    def __init__(self, title, on_text, off_text, colour):
        super().__init__()
        self.on_text, self.off_text, self.colour = on_text, off_text, colour
        box = QVBoxLayout(self)
        self.title = QLabel(title)
        self.value = QLabel()
        for label in (self.title, self.value):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(label)
        self.show_value(None)

    def show_value(self, on):
        text = "unknown" if on is None else (self.on_text if on else self.off_text)
        back = self.colour if on else "#3a3f47"
        self.value.setText(text)
        self.setStyleSheet(f"QFrame {{ background: {back}; border-radius: 10px; }}"
                           "QLabel { background: transparent; color: white; }")
        self.title.setStyleSheet("font-size: 13px;")
        self.value.setStyleSheet("font-size: 24px; font-weight: bold;")


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.bridge = None
        self.setWindowTitle("Smart AGV charging bay - plc-bay-01")
        self.resize(760, 560)
        layout = QVBoxLayout(self)

        top = QGridLayout()
        self.port = QLineEdit("COM7")
        self.broker = QLineEdit(BROKER)
        self.fake = QCheckBox("Stand-in PLC (no CX-Simulator)")
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self.toggle)
        top.addWidget(QLabel("COM port"), 0, 0)
        top.addWidget(self.port, 0, 1)
        top.addWidget(QLabel("Broker"), 0, 2)
        top.addWidget(self.broker, 0, 3)
        top.addWidget(self.fake, 1, 0, 1, 3)
        top.addWidget(self.connect_button, 1, 3)
        layout.addLayout(top)

        lamps = QHBoxLayout()
        self.lamps = [Lamp("Dock request", "REQUESTED", "none", "#1d6fd8"),
                      Lamp("AGV in bay", "ARRIVED", "empty", "#7048b6"),
                      Lamp("Bay door", "OPEN", "CLOSED", "#c77700"),
                      Lamp("Charging relay", "CHARGING", "OFF", "#1f8a4c")]
        for lamp in self.lamps:
            lamps.addWidget(lamp)
        layout.addLayout(lamps)

        buttons = QHBoxLayout()
        self.request_button = QPushButton("Request dock")
        self.release_button = QPushButton("End charging")
        self.request_button.clicked.connect(lambda: self.bridge.request(1))
        self.release_button.clicked.connect(lambda: self.bridge.request(0))
        buttons.addWidget(self.request_button)
        buttons.addWidget(self.release_button)
        self.arrive_button = QPushButton("AGV arrived")
        self.leave_button = QPushButton("AGV left")
        self.arrive_button.clicked.connect(lambda: self.bridge.arrive(1))
        self.leave_button.clicked.connect(lambda: self.bridge.arrive(0))
        for button in (self.arrive_button, self.leave_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)

        self.status = QLabel("Not connected")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.messages = QPlainTextEdit()
        self.messages.setReadOnly(True)
        self.messages.setMaximumBlockCount(500)
        layout.addWidget(self.messages, 1)
        self.set_connected(False)

    def set_connected(self, connected):
        self.connect_button.setText("Disconnect" if connected else "Connect")
        for widget in (self.port, self.broker, self.fake):
            widget.setEnabled(not connected)
        for button in (self.request_button, self.release_button,
                       self.arrive_button, self.leave_button):
            button.setEnabled(connected)

    def toggle(self):
        if self.bridge is not None:
            self.bridge.stop()
            return
        self.bridge = Bridge(self.port.text().strip(), self.broker.text().strip(), BROKER_PORT,
                             self.fake.isChecked())
        self.bridge.state.connect(self.on_state)
        self.bridge.log.connect(self.on_log)
        self.bridge.problem.connect(self.on_problem)
        self.bridge.finished.connect(self.on_finished)
        self.set_connected(True)
        self.status.setText("Connecting...")
        self.bridge.start()

    def on_state(self, *values):
        for lamp, value in zip(self.lamps, values):
            lamp.show_value(value)
        self.status.setText("Fake PLC running" if self.bridge.fake else f"PLC answering on {self.bridge.port}")

    def on_log(self, text):
        self.messages.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    def on_problem(self, text):
        for lamp in self.lamps:
            lamp.show_value(None)
        self.status.setText(f"Problem: {text}")
        self.on_log(f"Problem: {text}")

    def on_finished(self):
        self.bridge = None
        self.set_connected(False)
        for lamp in self.lamps:
            lamp.show_value(None)
        if not self.status.text().startswith("Problem"):
            self.status.setText("Not connected")

    def closeEvent(self, event):
        if self.bridge is not None:
            self.bridge.stop()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    sys.exit(app.exec())
