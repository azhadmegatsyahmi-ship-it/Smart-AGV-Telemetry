"""
Smart AGV dispatcher: position and task of all 11 AGVs (contract 1, v1)
Group A MB, FSB32104 IoT and Data Analytics

Simulates AGV-01 to AGV-11 on the 50 x 30 warehouse grid and publishes one
message per AGV to uniklmfi/mb-a/dispatcher-1/data, QoS 0:
    agv_id, ts (UTC), pos_x, pos_y, task_status
A working AGV repeats: Idle, Driving to a shelf, Lifting, Transport to the
packing side, Lifting, Idle.

It listens to the other stations, so that its data agrees with theirs:
  - battery below 20 %, or a dock request at the bay: the AGV drives to its bay
  - bay relay on (plc-bay-NN), or battery going up if that bay sends nothing:
    the AGV is Charging, at its bay
  - obstacle closer than 500 mm: the AGV stands still
  - no messages from an AGV: it stays where it is, Idle
Bay NN belongs to AGV-NN, as in fleet_sim.py. This program never sends a dock
request, that is the job of Node-RED.

It publishes when the task changes, and otherwise every HEARTBEAT_S seconds.

Keep this file in the same folder as bridge.py.
Install:  pip install paho-mqtt
Run:      python dispatcher.py      (with bridge.py and fleet_sim.py running)
Test without the other stations:  python dispatcher.py --fake
          Uses made-up batteries (needs fleet_sim.py) and ignores the real ones,
          so do not use it together with bridge.py or fleet_sim.py.
"""
import argparse
import json
import queue
import random
import sys
import time

import paho.mqtt.client as mqtt

try:
    from bridge import BROKER, BROKER_PORT, GROUP, OBSTACLE_MM, check, utc_now
except ImportError as error:
    sys.exit(f"Put the newest bridge.py in the same folder as this file ({error})")

STATION = "dispatcher-1"
JOB = ("Idle", "Driving", "Lifting", "Transport", "Lifting")   # one job, repeated
AGV_NUMBERS = range(1, 12)      # AGV-01 to AGV-11
HEARTBEAT_S = 5                 # longest time without a message, per AGV
                                # (contract 1; Node-RED ignores data older than 10 s)
SPEED = 1.5                     # grid units per second while working
LIFT_S = 5                      # time to pick up or put down a load
IDLE_S = (3, 15)                # shortest and longest wait between two jobs
SHELF_X, SHELF_Y = (4, 46), (8, 22)     # area with the shelves
PACKING_Y = 28                  # loads are delivered along this side

DOCK_BELOW = 20                 # drive to the bay below this battery level, %
CHARGE_TO = 95                  # charging is finished at this level, %
# Time to reach the bay from anywhere. Short, because the simulated bays start
# charging 5 s after the dock request and fleet_sim.py alone after 8 s.
DOCK_DRIVE_S = 5
RISE = 2                        # battery went up this many %: it is charging
NO_RISE_S = 4                   # battery stopped going up for this long: finished
AGV_STALE_S = 15                # AGV is silent (it sends at least every 5 s)
BAY_STALE_S = 130               # bay is silent (it sends at least every 60 s)
SUMMARY_S = 60                  # how often to print the fleet summary


def dock_position(number):
    """Bays 1 to 11 stand in a row along the y = 1 side."""
    return 4.0 * number, 1.0


class Agv:
    def __init__(self, number):
        self.number = number
        self.agv_id = f"AGV-{number:02d}"
        self.dock = dock_position(number)
        self.x, self.y = self.dock      # every AGV starts parked at its bay
        self.task = "Idle"
        self.stage = None               # place in JOB, None = not working
        self.wait = 0                   # seconds left of Idle or Lifting
        self.target = self.dock         # where a working AGV is going
        self.dock_time = None           # seconds left to reach the bay
        # From the AGV station
        self.soc = self.dist = None
        self.heard = 0.0
        self.rising = False             # battery is going up
        self.low = self.high = self.rose = 0
        # From the bay station
        self.bay = None
        self.bay_heard = 0.0
        # Last published message
        self.last_task = None
        self.last_sent = 0.0

    # ---- what the other stations say ----

    def on_reading(self, reading, now):
        soc = reading["battery_soc"]
        if not self.online(now):        # first message, or back after a silence
            self.low, self.rising = soc, False
        self.soc, self.dist, self.heard = soc, reading["obstacle_dist_mm"], now
        if self.rising:
            if soc > self.high:
                self.high, self.rose = soc, now
            if soc >= CHARGE_TO or soc < self.high or now - self.rose >= NO_RISE_S:
                self.rising, self.low = False, soc
        else:
            self.low = min(self.low, soc)
            if soc - self.low >= RISE and soc < CHARGE_TO:
                self.rising, self.high, self.rose = True, soc, now

    def on_bay(self, message, now):
        self.bay, self.bay_heard = message, now

    def online(self, now):
        return self.soc is not None and now - self.heard < AGV_STALE_S

    def bay_online(self, now):
        return self.bay is not None and now - self.bay_heard < BAY_STALE_S

    def charging(self, now):
        if self.bay_online(now):
            return self.bay["charging_relay"] == 1
        return self.online(now) and self.rising

    def needs_dock(self, now):
        return ((self.online(now) and self.soc < DOCK_BELOW)
                or (self.bay_online(now) and self.bay["dock_request"] == 1))

    # ---- movement ----

    def step(self, now):
        """Move the AGV forward by one second."""
        blocked = self.online(now) and self.dist < OBSTACLE_MM
        if self.charging(now):
            self.x, self.y = self.dock
            self.task = "Charging"
            self.drop_job()
        elif self.needs_dock(now):
            self.drop_job()
            self.drive_to_dock(blocked)
        else:
            self.dock_time = None
            if self.online(now):
                self.work(blocked)
            else:
                self.task = "Idle"
                self.drop_job()

    def drop_job(self):
        self.stage = None

    def drive_to_dock(self, blocked):
        if (self.x, self.y) == self.dock:
            self.task = "Idle"          # waiting for the charger
            return
        self.task = "Driving"
        if self.dock_time is None:
            self.dock_time = DOCK_DRIVE_S
        if not blocked:
            left = abs(self.dock[0] - self.x) + abs(self.dock[1] - self.y)
            self.move(self.dock, max(SPEED, left / max(1, self.dock_time)))
            self.dock_time -= 1

    def work(self, blocked):
        if self.stage is None:
            self.start_stage(0)
        elif self.task in ("Idle", "Lifting"):
            self.wait -= 1
            if self.wait <= 0:
                self.start_stage(self.stage + 1)
        elif (self.x, self.y) == self.target:
            self.start_stage(self.stage + 1)
        elif not blocked:
            self.move(self.target, SPEED)

    def start_stage(self, stage):
        self.stage = stage % len(JOB)
        self.task = JOB[self.stage]
        if self.task == "Idle":
            self.wait = random.randint(*IDLE_S)
        elif self.task == "Lifting":
            self.wait = LIFT_S
        elif self.task == "Driving":
            self.target = float(random.randint(*SHELF_X)), float(random.randint(*SHELF_Y))
        else:
            self.target = float(random.randint(*SHELF_X)), float(PACKING_Y)

    def move(self, target, distance):
        """Drive along the aisles: first in x, then in y."""
        gap = target[0] - self.x
        if abs(gap) > distance:
            self.x += distance if gap > 0 else -distance
            return
        self.x = target[0]
        distance -= abs(gap)
        gap = target[1] - self.y
        if abs(gap) > distance:
            self.y += distance if gap > 0 else -distance
        else:
            self.y = target[1]


def parse(topic, payload):
    """Return (AGV number, kind, message), or raise ValueError.

    The broker is public, so anything that breaks contract 1 is skipped.
    """
    station = topic.split("/")[-2]
    message = json.loads(payload)
    if (not isinstance(message, dict) or message.get("v") != 1
            or message.get("station_id") != station):
        raise ValueError("wrong v or station_id")
    kind, _, number = station.rpartition("-")
    if not number.isdigit() or int(number) not in AGV_NUMBERS:
        raise ValueError("unknown station")
    if kind == "arduino-agv":
        error = check(message)
        if error is None and message["agv_id"] != f"AGV-{number}":
            error = "agv_id does not match the station"
        if error:
            raise ValueError(error)
    elif kind != "plc-bay":
        raise ValueError("unknown station")
    elif any(message.get(field) not in (0, 1) for field in ("dock_request", "charging_relay")):
        raise ValueError("dock_request and charging_relay must be 0 or 1")
    return int(number), kind, message


def make_client(args, messages):
    try:  # paho-mqtt 2.x
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:  # paho-mqtt 1.x
        client = mqtt.Client()

    def on_connect(client, userdata, flags, reason, properties=None):
        print(f"Connected to {args.broker}:{args.broker_port}, "
              f"publishing to {GROUP}/{STATION}/data")
        if not args.fake:
            for number in AGV_NUMBERS:
                client.subscribe(f"{GROUP}/arduino-agv-{number:02d}/data", qos=0)
                client.subscribe(f"{GROUP}/plc-bay-{number:02d}/data", qos=1)

    def on_message(client, userdata, msg):
        try:
            messages.put(parse(msg.topic, msg.payload))
        except ValueError as error:
            print(f"Skipped message ({error}): {msg.topic} {msg.payload!r}")

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, args.broker_port, keepalive=60)
    client.loop_start()
    return client


def fake_batteries():
    """Made-up batteries for --fake, using the AGV model from fleet_sim.py."""
    try:
        from fleet_sim import Agv as FakeAgv
    except ImportError as error:
        sys.exit(f"--fake needs fleet_sim.py in the same folder ({error})")
    return {number: FakeAgv(number) for number in AGV_NUMBERS}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true", help="made-up batteries, no other stations")
    ap.add_argument("--broker", default=BROKER)
    ap.add_argument("--broker-port", type=int, default=BROKER_PORT)
    args = ap.parse_args()

    agvs = {number: Agv(number) for number in AGV_NUMBERS}
    fakes = fake_batteries() if args.fake else {}
    messages = queue.Queue()
    client = make_client(args, messages)
    print(f"Dispatching {len(agvs)} AGVs, publishing on task changes and every "
          f"{HEARTBEAT_S} s, Ctrl+C to stop")

    sent = 0
    next_tick = time.monotonic()
    next_summary = next_tick + SUMMARY_S
    try:
        while True:
            now = time.monotonic()
            while not messages.empty():
                number, kind, message = messages.get()
                if kind == "plc-bay":
                    agvs[number].on_bay(message, now)
                else:
                    agvs[number].on_reading(message, now)
            for number, fake in fakes.items():
                agvs[number].on_reading(fake.step(), now)
            for agv in agvs.values():
                agv.step(now)
                # Half a second early, so that a slow tick does not make it 6 s
                if agv.task == agv.last_task and now - agv.last_sent < HEARTBEAT_S - 0.5:
                    continue
                message = {"v": 1, "station_id": STATION, "agv_id": agv.agv_id, "ts": utc_now(),
                           "pos_x": round(agv.x, 1), "pos_y": round(agv.y, 1),
                           "task_status": agv.task}
                info = client.publish(f"{GROUP}/{STATION}/data", json.dumps(message), qos=0)
                if info.rc != mqtt.MQTT_ERR_SUCCESS:
                    continue  # not connected, try again in a second
                sent += 1
                if agv.task != agv.last_task:
                    print(f"{message['ts']} {agv.agv_id} {agv.task} "
                          f"at x {message['pos_x']}, y {message['pos_y']}")
                agv.last_task, agv.last_sent = agv.task, now
            if now >= next_summary:
                tasks = ", ".join(f"{a.agv_id[4:]}:{a.task}" for a in agvs.values())
                print(f"--- {sent} messages in the last {SUMMARY_S} s. {tasks}")
                silent = [a.agv_id for a in agvs.values() if not a.online(now)]
                if silent:
                    print(f"--- No battery data from {', '.join(silent)}. "
                          "Is bridge.py / fleet_sim.py running?")
                sent, next_summary = 0, now + SUMMARY_S
            next_tick = max(next_tick + 1, time.monotonic())
            time.sleep(max(0.0, next_tick - time.monotonic()))
    except KeyboardInterrupt:
        print("Stopped")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
