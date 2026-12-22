"""
Smart AGV station monitor (PyQt6): the Arduino and the PLC in one window
Group A MB, FSB32104 IoT and Data Analytics

Left:   one AGV. AGV-01 is the Arduino in Proteus (station arduino-agv-01)
Right:  one charging bay. Bay 01 is the PLC in CX-Simulator (station plc-bay-01)
        The View list in each panel switches to another AGV or bay
Below:  all 11 AGVs with their charging bays (fleet_sim.py), task and position
        (dispatcher.py), and a message log

The window listens to uniklmfi/mb-a/+/data, so it shows every station that is
publishing, also when bridge.py or plc_ui.py runs somewhere else.
Press Connect in a panel to let this window do the bridge's job as well:
  Arduino panel  replaces bridge.py               (COM2)
  PLC panel      replaces plc_ui.py/plc_bridge.py (COM7)
A COM port can be open in one program only, so close the old one first.
The COM port row always belongs to AGV-01 and bay 01. That connection keeps
running while you view another AGV or bay.

Needs bridge.py in the same folder, and plc_ui.py and plc_bridge.py in the
plc_station folder (or in the same folder).

Install:  python -m pip install PyQt6 pyserial paho-mqtt
Run:      python station_monitor.py
"""
import argparse
import json
import sys
import time
from pathlib import Path

import paho.mqtt.client as mqtt
from PyQt6.QtCore import QObject, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QGridLayout,
                             QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit,
                             QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
                             QTabWidget, QVBoxLayout, QWidget)

sys.path.append(str(Path(__file__).resolve().parent / "plc_station"))
try:
    from bridge import (BROKER, BROKER_PORT, GROUP, OBSTACLE_MM, SOC_LIMITS, check, fake_lines,
                        utc_now, why_publish)
    from plc_ui import Bridge as PlcWorker, Lamp
except ImportError as error:
    sys.exit(f"Copy the newest bridge.py, plc_ui.py and plc_bridge.py next to this file ({error})")

ARDUINO, PLC, DISPATCHER = "arduino-agv-01", "plc-bay-01", "dispatcher-1"
TASKS = ("Idle", "Driving", "Transport", "Lifting", "Charging")
AGV_COUNT = 11
# A station is stale after this many seconds without a message. The stations
# send at least every 5 s (AGV) and every 60 s (bay).
AGV_STALE_S = 15
BAY_STALE_S = 130
DOCK_SOC, KPI_SOC = SOC_LIMITS       # 20 % dock request, 15 % KPI limit

GREEN, AMBER, RED, GREY = "#1f8a4c", "#b36200", "#c62828", "#6b7280"

STYLE = """
QWidget { background: #f4f5f7; color: #1f2933; font-size: 13px; }
QGroupBox { background: white; border: 1px solid #d5d9e0; border-radius: 8px;
            margin-top: 22px; padding: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 4px; font-weight: bold; }
QGroupBox QLabel, QGroupBox QCheckBox { background: white; }
QLineEdit, QPlainTextEdit, QTableWidget { background: white; border: 1px solid #c5cad3; }
QLineEdit { padding: 4px; border-radius: 4px; }
QPushButton { background: #e4e7ec; border: 1px solid #c5cad3; border-radius: 5px; padding: 6px 10px; }
QPushButton:hover { background: #d8dce3; }
QPushButton:disabled, QLineEdit:disabled, QCheckBox:disabled { color: #9aa1ac; }
QHeaderView::section { background: #e4e7ec; border: none; padding: 5px; font-weight: bold; }
"""


def check_bay(message):
    """Return an error text, or None if the message is a valid bay message."""
    for field in ("dock_request", "bay_door_open", "charging_relay"):
        value = message.get(field)
        if type(value) is not int or value not in (0, 1):
            return f"{field} must be 0 or 1"
    return None


def check_task(message):
    """Return an error text, or None if the message is a valid dispatcher message."""
    if message.get("agv_id") not in [f"AGV-{n + 1:02d}" for n in range(AGV_COUNT)]:
        return "unknown agv_id"
    if message.get("task_status") not in TASKS:
        return "unknown task_status"
    for field, highest in (("pos_x", 50), ("pos_y", 30)):
        value = message.get(field)
        if type(value) not in (int, float) or not 0 <= value <= highest:
            return f"{field} must be 0 to {highest}"
    return None


def age_text(seconds):
    if seconds < 1:
        return "just now"
    return f"{int(seconds)} s ago" if seconds < 120 else f"{int(seconds // 60)} min ago"


def agv_status(reading):
    """Return the status text and colour for one AGV reading."""
    if reading["obstacle_dist_mm"] < OBSTACLE_MM:
        return "Obstacle", RED
    if reading["battery_soc"] < KPI_SOC:
        return f"Battery below {KPI_SOC}%", RED
    if reading["battery_soc"] < DOCK_SOC:
        return "Needs charging", AMBER
    return "OK", GREEN


def bay_status(bay):
    door = "door open" if bay["bay_door_open"] else "door closed"
    if bay["charging_relay"]:
        return f"Charging, {door}", GREEN
    if bay["dock_request"]:
        return f"Dock requested, {door}", AMBER
    return door.capitalize(), GREY


class Mqtt(QObject):
    """Listens to every station and sends messages. Reconnects by itself."""
    connected = pyqtSignal(bool)
    message = pyqtSignal(str, dict)     # station, message

    def __init__(self, broker, port):
        super().__init__()
        try:  # paho-mqtt 2.x
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        except AttributeError:  # paho-mqtt 1.x
            self.client = mqtt.Client()
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = lambda *args: self.connected.emit(False)
        self.client.on_message = self.on_message
        self.client.reconnect_delay_set(1, 10)
        self.client.connect_async(broker, port, keepalive=60)

    def on_connect(self, client, userdata, flags, reason, properties=None):
        if reason == 0:
            client.subscribe(f"{GROUP}/+/data", qos=1)
            self.connected.emit(True)

    def on_message(self, client, userdata, msg):
        # Check the contract version and station ID before displaying a reading.
        station = msg.topic.split("/")[-2]
        try:
            message = json.loads(msg.payload)
        except ValueError:
            return
        if (isinstance(message, dict) and message.get("v") == 1
                and message.get("station_id") == station):
            self.message.emit(station, message)

    def publish(self, topic, message, qos):
        return self.client.publish(topic, json.dumps(message), qos=qos).rc == mqtt.MQTT_ERR_SUCCESS

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()


class ArduinoWorker(QThread):
    """Does the job of bridge.py: reads the COM port and publishes contract 1."""
    reading = pyqtSignal(dict)
    log = pyqtSignal(str)
    problem = pyqtSignal(str)

    def __init__(self, port, fake, link):
        super().__init__()
        self.port, self.fake, self.link = port, fake, link
        self.running = True

    def stop(self):
        self.running = False
        self.wait()

    def lines(self):
        if self.fake:
            yield from fake_lines("AGV-01")
        import serial
        with serial.Serial(self.port, 9600, timeout=0.5) as ser:
            self.log.emit(f"Listening on {self.port} at 9600 baud")
            text = b""
            while self.running:
                text += ser.readline()      # may stop in the middle of a line
                if text.endswith(b"\n"):
                    yield text.decode("ascii", errors="ignore").strip()
                    text = b""

    def run(self):
        try:
            self.loop()
        except Exception as error:  # wrong COM port, port closed
            self.problem.emit(str(error))

    def loop(self):
        last, last_sent, offline = None, 0.0, False
        for line in self.lines():
            if not self.running:
                return
            if not line:
                continue
            try:
                reading = json.loads(line)
                error = check(reading) if isinstance(reading, dict) else "not a JSON object"
            except ValueError:
                error = "not JSON"
            if error:
                self.log.emit(f"Skipped ({error}): {line}")
                continue
            self.reading.emit(reading)
            reason = why_publish(reading, last, time.monotonic() - last_sent)
            if reason is None:
                continue
            message = {"v": 1, "station_id": ARDUINO, "agv_id": reading["agv_id"],
                       "ts": utc_now(), "battery_soc": reading["battery_soc"],
                       "obstacle_dist_mm": reading["obstacle_dist_mm"]}
            if self.link.publish(f"{GROUP}/{ARDUINO}/data", message, qos=0):
                self.log.emit(f"Published {json.dumps(message)} ({reason})")
                last, last_sent, offline = reading, time.monotonic(), False
            elif not offline:
                self.log.emit("Not connected to the broker, readings are not published")
                offline = True


class BatteryBar(QProgressBar):
    def __init__(self):
        super().__init__()
        self.setRange(0, 100)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.show_soc(None)

    def show_soc(self, soc, stale=False):
        self.setValue(soc or 0)
        self.setFormat("-" if soc is None else f"{soc}%")
        if soc is None or stale:
            colour = "#c5cad3"
        elif soc < KPI_SOC:
            colour = "#ef9a9a"
        elif soc < DOCK_SOC:
            colour = "#ffcc80"
        else:
            colour = "#a5d6a7"
        self.setStyleSheet("QProgressBar { background: #eceef2; border: 1px solid #c5cad3;"
                           "border-radius: 4px; margin: 3px; color: #1f2933; }"
                           f"QProgressBar::chunk {{ background: {colour}; border-radius: 3px; }}")


class Panel(QGroupBox):
    """The parts both stations share: View list, COM port, stand-in box, Connect, status line."""

    def __init__(self, title, names, program, port, stand_in):
        super().__init__(title)
        self.box = QVBoxLayout(self)
        # Only the first station has a COM port. The others come in over MQTT.
        self.view = QComboBox()
        self.view.addItem(f"{names[0]} ({program})")
        self.view.addItems([f"{name} (simulated)" for name in names[1:]])
        self.view.setMaxVisibleItems(len(names))
        row = QHBoxLayout()
        row.addWidget(QLabel("View"))
        row.addWidget(self.view, 1)
        self.box.addLayout(row)
        self.port = QLineEdit(port)
        self.port.setMaximumWidth(90)
        self.fake = QCheckBox(stand_in)
        self.button = QPushButton("Connect")
        row = QHBoxLayout()
        row.addWidget(QLabel(f"{names[0]} COM port"))
        row.addWidget(self.port)
        row.addWidget(self.fake)
        row.addStretch(1)
        row.addWidget(self.button)
        self.box.addLayout(row)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)

    def number(self):
        """The number of the AGV or bay on view, from 1."""
        return self.view.currentIndex() + 1

    def show_status(self, text, colour=GREY):
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {colour}; font-weight: bold;")

    def set_connected(self, connected):
        self.button.setText("Disconnect" if connected else "Connect")
        self.button.setEnabled(True)
        self.port.setEnabled(not connected)
        self.fake.setEnabled(not connected)


class Window(QWidget):
    def __init__(self, broker, broker_port):
        super().__init__()
        self.broker, self.broker_port = broker, broker_port
        self.arduino = self.plc = None      # workers, while connected to a COM port
        self.arduino_problem = self.plc_problem = None
        self.plc_live = False               # the PLC is answering on the COM port
        self.online = False
        self.seen = {}                      # station -> (time received, message)
        self.last_status = {}
        self.setWindowTitle("Smart AGV station monitor")
        self.resize(1240, 780)

        layout = QVBoxLayout(self)
        self.broker_label = QLabel()
        layout.addWidget(self.broker_label)
        panels = QHBoxLayout()
        panels.addWidget(self.make_arduino_panel(), 1)
        panels.addWidget(self.make_plc_panel(), 1)
        layout.addLayout(panels)
        tabs = QTabWidget()
        tabs.addTab(self.make_fleet_table(), f"All {AGV_COUNT} AGVs")
        self.messages = QPlainTextEdit()
        self.messages.setReadOnly(True)
        self.messages.setMaximumBlockCount(500)
        tabs.addTab(self.messages, "Messages")
        self.tabs = tabs
        layout.addWidget(tabs, 1)

        self.link = Mqtt(broker, broker_port)
        self.link.connected.connect(self.on_broker)
        self.link.message.connect(self.on_message)
        self.on_broker(False)
        self.link.client.loop_start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)

    # ---- building the window ----

    def make_arduino_panel(self):
        panel = self.arduino_panel = Panel(
            "Arduino: AGV", [f"AGV-{n + 1:02d}" for n in range(AGV_COUNT)], "Proteus",
            "COM2", "Stand-in (no Proteus)")
        panel.view.currentIndexChanged.connect(lambda: self.refresh())
        panel.button.clicked.connect(self.toggle_arduino)
        grid = QGridLayout()
        self.soc_value, self.dist_value = QLabel("-"), QLabel("-")
        for column, (title, value) in enumerate((("Battery", self.soc_value),
                                                 ("Obstacle distance", self.dist_value))):
            value.setStyleSheet("font-size: 30px; font-weight: bold;")
            grid.addWidget(QLabel(title), 0, column)
            grid.addWidget(value, 1, column)
            grid.setColumnStretch(column, 1)
        self.soc_bar = BatteryBar()
        self.soc_bar.setTextVisible(False)
        self.soc_bar.setFixedHeight(20)
        grid.addWidget(self.soc_bar, 2, 0, 1, 2)
        # The Arduino does not send its LEDs. These use the same limits as the sketch.
        self.soc_led = Lamp("Low battery LED (D13)", "ON", "OFF", RED)
        self.dist_led = Lamp("Obstacle LED (D12)", "ON", "OFF", "#c77700")
        grid.addWidget(self.soc_led, 3, 0)
        grid.addWidget(self.dist_led, 3, 1)
        panel.box.addLayout(grid)
        panel.box.addStretch(1)
        panel.box.addWidget(panel.status)
        return panel

    def make_plc_panel(self):
        panel = self.plc_panel = Panel(
            "PLC: charging bay", [f"Bay {n + 1:02d}" for n in range(AGV_COUNT)], "CX-Simulator",
            "COM7", "Stand-in (no CX-Simulator)")
        panel.view.currentIndexChanged.connect(lambda: self.refresh())
        panel.button.clicked.connect(self.toggle_plc)
        self.lamps = [Lamp("Dock request", "REQUESTED", "none", "#1d6fd8"),
                      Lamp("AGV in bay", "ARRIVED", "empty", "#7048b6"),
                      Lamp("Bay door", "OPEN", "CLOSED", "#c77700"),
                      Lamp("Charging relay", "CHARGING", "OFF", GREEN)]
        self.lamps[1].setToolTip("Only known for bay 01 while this window is connected to the PLC, "
                                 "because it is not sent over MQTT")
        grid = QGridLayout()
        for i, lamp in enumerate(self.lamps):
            grid.addWidget(lamp, i // 2, i % 2)
        panel.box.addLayout(grid)
        row = QHBoxLayout()
        self.dock_buttons, self.bay_buttons = [], []
        for text, group, action in (
                ("Request dock", self.dock_buttons, lambda: self.request(1)),
                ("End charging", self.dock_buttons, lambda: self.request(0)),
                ("AGV arrived", self.bay_buttons, lambda: self.arrive(1)),
                ("AGV left", self.bay_buttons, lambda: self.arrive(0))):
            button = QPushButton(text)
            button.clicked.connect(action)
            group.append(button)
            row.addWidget(button)
        panel.box.addLayout(row)
        panel.box.addStretch(1)
        panel.box.addWidget(panel.status)
        return panel

    def make_fleet_table(self):
        columns = ("AGV", "Battery", "Obstacle distance", "Status", "Last seen",
                   "Task", "Position (x, y)", "Charging bay", "Bay last seen")
        table = self.table = QTableWidget(AGV_COUNT, len(columns))
        table.setHorizontalHeaderLabels(columns)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(27)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.bars = []
        for row in range(AGV_COUNT):
            for column in range(len(columns)):
                table.setItem(row, column, QTableWidgetItem())
            table.item(row, 0).setText(f"AGV-{row + 1:02d}")
            self.bars.append(BatteryBar())
            table.setCellWidget(row, 1, self.bars[row])
        return table

    # ---- buttons ----

    def request(self, value):
        """Publish a dock request for the bay on view, the same way Node-RED will."""
        topic = f"{GROUP}/plc-bay-{self.plc_panel.number():02d}/cmd"
        if self.link.publish(topic, {"v": 1, "dock_request": value}, qos=1):
            self.log(f"PLC: sent dock_request={value} to {topic}")
        else:
            self.log("PLC: not connected to the broker, request not sent")

    def arrive(self, value):
        if self.plc is not None:
            self.plc.arrive(value)

    def toggle_arduino(self):
        panel = self.arduino_panel
        if self.arduino is not None:
            panel.button.setEnabled(False)
            self.arduino.running = False    # on_arduino_finished does the rest
            return
        self.arduino_problem = None
        self.seen.pop(ARDUINO, None)
        self.arduino = ArduinoWorker(panel.port.text().strip(), panel.fake.isChecked(), self.link)
        self.arduino.reading.connect(lambda reading: self.store(ARDUINO, reading))
        self.arduino.log.connect(lambda text: self.log(f"Arduino: {text}"))
        self.arduino.problem.connect(self.on_arduino_problem)
        self.arduino.finished.connect(self.on_arduino_finished)
        panel.set_connected(True)
        self.arduino.start()
        self.refresh()

    def on_arduino_problem(self, text):
        self.arduino_problem = text
        self.log(f"Arduino: problem: {text}")

    def on_arduino_finished(self):
        self.arduino = None
        self.seen.pop(ARDUINO, None)
        self.arduino_panel.set_connected(False)
        self.refresh()

    def toggle_plc(self):
        panel = self.plc_panel
        if self.plc is not None:
            panel.button.setEnabled(False)
            self.plc.running = False        # on_plc_finished does the rest
            return
        self.plc_problem, self.plc_live = None, False
        self.seen.pop(PLC, None)
        self.plc = PlcWorker(panel.port.text().strip(), self.broker, self.broker_port,
                             panel.fake.isChecked())
        self.plc.state.connect(self.on_plc_state)
        self.plc.log.connect(lambda text: self.log(f"PLC: {text}"))
        self.plc.problem.connect(self.on_plc_problem)
        self.plc.finished.connect(self.on_plc_finished)
        panel.set_connected(True)
        self.plc.start()
        self.refresh()

    def on_plc_state(self, request, arrived, door, relay):
        self.plc_live, self.plc_problem = True, None
        self.store(PLC, {"dock_request": request, "agv_arrived": arrived,
                         "bay_door_open": door, "charging_relay": relay})

    def on_plc_problem(self, text):
        self.plc_live, self.plc_problem = False, text
        self.seen.pop(PLC, None)
        self.log(f"PLC: problem: {text}")
        self.refresh()

    def on_plc_finished(self):
        self.plc, self.plc_live = None, False
        self.seen.pop(PLC, None)
        self.plc_panel.set_connected(False)
        self.refresh()

    # ---- incoming data ----

    def on_broker(self, online):
        if online != self.online:
            self.log(f"{'Connected to' if online else 'Lost connection to'} {self.broker}")
        self.online = online
        colour = GREEN if online else AMBER
        state = "Connected to" if online else "Connecting to"
        self.broker_label.setText(f"{state} MQTT broker {self.broker}:{self.broker_port}")
        self.broker_label.setStyleSheet(f"color: {colour}; font-weight: bold;")
        self.refresh()

    def on_message(self, station, message):
        # While connected to a COM port, that station is shown straight from it.
        if (station == ARDUINO and self.arduino) or (station == PLC and self.plc):
            return
        if station == DISPATCHER:       # one station, one message per AGV
            if check_task(message) is None:
                self.store(f"{DISPATCHER}/{message['agv_id']}", message)
            return
        error = check_bay(message) if station.startswith("plc-bay-") else check(message)
        if error is None:
            self.store(station, message)

    def store(self, station, message):
        self.seen[station] = (time.monotonic(), message)
        if station.startswith("arduino-agv-"):
            status = agv_status(message)[0]
            old = self.last_status.get(station)
            if status != old and (old or status != "OK"):
                self.log(f"AGV-{station[-2:]}: {status}, battery {message['battery_soc']}%, "
                         f"distance {message['obstacle_dist_mm']} mm")
            self.last_status[station] = status
        elif station.startswith("plc-bay-"):
            status = bay_status(message)[0]
            if status != self.last_status.get(station):
                self.log(f"Bay {station[-2:]}: {status}")
            self.last_status[station] = status
        self.refresh()

    def log(self, text):
        self.messages.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    # ---- drawing ----

    def latest(self, station, limit):
        """Return (message or None, age in seconds, stale)."""
        if station not in self.seen:
            return None, 0.0, False
        received, message = self.seen[station]
        age = time.monotonic() - received
        if station == PLC and self.plc_live:
            age = 0.0       # polled twice a second, but only changes are reported
        return message, age, age > limit

    def refresh(self):
        self.refresh_arduino()
        self.refresh_plc()
        for row in range(AGV_COUNT):
            self.refresh_row(row)
        for button in self.dock_buttons:
            button.setEnabled(self.online)
        for button in self.bay_buttons:
            button.setEnabled(self.plc_live and self.plc_panel.number() == 1)

    def refresh_arduino(self):
        number = self.arduino_panel.number()
        message, age, stale = self.latest(f"arduino-agv-{number:02d}", AGV_STALE_S)
        soc = message["battery_soc"] if message else None
        dist = message["obstacle_dist_mm"] if message else None
        self.soc_value.setText("-" if soc is None else f"{soc}%")
        self.dist_value.setText("-" if dist is None else f"{dist} mm")
        self.soc_bar.show_soc(soc, stale)
        self.soc_led.show_value(None if soc is None or stale else soc < DOCK_SOC)
        self.dist_led.show_value(None if dist is None or stale else dist < OBSTACLE_MM)
        problem = self.arduino_problem if number == 1 else None
        if number > 1:
            source, waiting = "MQTT", "No messages yet. Is fleet_sim.py running?"
        elif self.arduino:
            source = "the stand-in" if self.arduino.fake else self.arduino.port
            waiting = f"Waiting for readings on {source}. Is Proteus playing?"
        else:
            source, waiting = "MQTT", "No messages yet. Press Connect, or start bridge.py"
        self.show_panel_status(self.arduino_panel, problem, message, age, stale,
                               source, waiting)

    def refresh_plc(self):
        number = self.plc_panel.number()
        message, age, stale = self.latest(f"plc-bay-{number:02d}", BAY_STALE_S)
        fields = ("dock_request", "agv_arrived", "bay_door_open", "charging_relay")
        for lamp, field in zip(self.lamps, fields):
            lamp.show_value(message.get(field) if message and not stale else None)
        problem = self.plc_problem if number == 1 else None
        if number > 1:
            source = "MQTT"
            waiting = ("No messages yet. Bays 02 to 11 need the --bays option "
                       "(run_all.py or fleet_sim.py)")
        elif self.plc:
            source = "the stand-in" if self.plc.fake else self.plc.port
            waiting = f"Connecting to {source}..."
        else:
            source = "MQTT"
            waiting = ("No messages yet. Press Connect. If plc_ui.py is already running, "
                       "wait up to 60 s")
        self.show_panel_status(self.plc_panel, problem, message, age, stale,
                               source, waiting)

    def show_panel_status(self, panel, problem, message, age, stale, source, waiting):
        if stale:
            panel.show_status(f"Stale: last message {age_text(age)} from {source}", AMBER)
        elif message:
            panel.show_status(f"Live from {source}, {age_text(age)}", GREEN)
        elif problem:
            panel.show_status(f"Problem: {problem}", RED)
        else:
            panel.show_status(waiting)

    def refresh_row(self, row):
        def put(column, text, colour="#1f2933"):
            self.table.item(row, column).setText(text)
            self.table.item(row, column).setForeground(QColor(colour))

        message, age, stale = self.latest(f"arduino-agv-{row + 1:02d}", AGV_STALE_S)
        self.bars[row].show_soc(message["battery_soc"] if message else None, stale)
        if message:
            put(2, f"{message['obstacle_dist_mm']} mm", GREY if stale else "#1f2933")
            put(3, *(("Stale", AMBER) if stale else agv_status(message)))
            put(4, age_text(age), AMBER if stale else GREY)
        else:
            put(2, "-", GREY)
            put(3, "No messages yet", GREY)
            put(4, "-", GREY)
        task, age, stale = self.latest(f"{DISPATCHER}/AGV-{row + 1:02d}", AGV_STALE_S)
        if task:
            colour = GREEN if task["task_status"] == "Charging" else "#1f2933"
            put(5, *(("Stale", AMBER) if stale else (task["task_status"], colour)))
            put(6, f"{task['pos_x']}, {task['pos_y']}", GREY if stale else "#1f2933")
        else:
            put(5, "No messages yet", GREY)
            put(6, "-", GREY)
        bay, age, stale = self.latest(f"plc-bay-{row + 1:02d}", BAY_STALE_S)
        if bay:
            put(7, *(("Stale", AMBER) if stale else bay_status(bay)))
            put(8, age_text(age), AMBER if stale else GREY)
        else:
            put(7, "No messages yet", GREY)
            put(8, "-", GREY)

    def closeEvent(self, event):
        self.timer.stop()
        for worker in (self.arduino, self.plc):
            if worker is not None:
                worker.stop()
        self.link.close()
        event.accept()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker", default=BROKER)
    ap.add_argument("--broker-port", type=int, default=BROKER_PORT)
    args = ap.parse_args()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")      # looks the same in Windows light and dark mode
    app.setStyleSheet(STYLE)
    window = Window(args.broker, args.broker_port)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
