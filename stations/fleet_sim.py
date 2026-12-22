"""
Smart AGV fleet simulator: stations AGV-02 to AGV-11 (contract 1, v1)
Group A MB, FSB32104 IoT and Data Analytics

AGV-01 is the Arduino in Proteus (bridge.py). This program stands in for the
other 10 Arduino stations, so together they make the 11 AGVs in dim_agv.
Each AGV has its own topic, the same as the real station:
    uniklmfi/mb-a/arduino-agv-02/data ... uniklmfi/mb-a/arduino-agv-11/data
The message format and the rules for when to publish are imported from bridge.py.

Keep this file in the same folder as bridge.py.
Install:  pip install paho-mqtt
Run:      python fleet_sim.py
          The AGVs charge by themselves when the battery drops below 20 %.

With charging bays:  python fleet_sim.py --bays
          Also simulates bays plc-bay-02 to plc-bay-11. Bay NN serves AGV-NN, and
          plc-bay-01 stays the real CX-Simulator PLC. The AGVs then wait for
          {"v": 1, "dock_request": 1} on uniklmfi/mb-a/plc-bay-NN/cmd and leave
          on dock_request 0. Needs plc_station/plc_bridge.py.
"""
import argparse
import json
import queue
import random
import sys
import time
from pathlib import Path

import paho.mqtt.client as mqtt

try:
    from bridge import BROKER, BROKER_PORT, GROUP, OBSTACLE_MM, check, utc_now, why_publish
except ImportError as error:
    sys.exit(f"Put the newest bridge.py in the same folder as this file ({error})")

AGV_NUMBERS = range(2, 12)      # AGV-02 to AGV-11
# Seconds per 1 % of battery while driving. A bigger battery lasts longer.
# Much faster than a real AGV, so a demo shows charging within minutes.
DRAIN_S = {50: 10, 75: 15, 100: 20}
CHARGE_S = 2                    # seconds per 1 % while charging
DOCK_BELOW = 20                 # dock request level, %
CHARGE_TO = 95                  # leave the charger at this level, %
TRAVEL_S = 8                    # time to reach the charger (without --bays)
OBSTACLE_EVERY_S = 180          # average time between obstacles, per AGV
SUMMARY_S = 60                  # how often to print the fleet summary


class Agv:
    def __init__(self, number, bay=None):
        self.agv_id = f"AGV-{number:02d}"
        self.station = f"arduino-agv-{number:02d}"
        self.bay = bay
        self.drain_s = list(DRAIN_S.values())[number % 3]
        self.soc = float(random.randint(25, 95))
        self.usual_dist = random.randint(1500, 3000)
        self.obstacle_left = 0      # seconds until the obstacle goes away
        self.docking = 0            # seconds since the dock request, 0 = working
        self.last = None            # last published reading
        self.last_sent = 0.0

    def charging(self):
        if self.bay:
            return bool(self.bay.status() & 2)
        return self.docking > TRAVEL_S

    def step(self):
        """Move the AGV forward by one second and return its reading."""
        charging = self.charging()
        if charging:
            self.soc = min(100.0, self.soc + 1 / CHARGE_S)
        else:
            self.soc = max(0.0, self.soc - 1 / self.drain_s)

        if not self.bay:
            if self.docking:
                self.docking = 0 if self.soc >= CHARGE_TO else self.docking + 1
            elif int(self.soc) < DOCK_BELOW:
                self.docking = 1

        if charging:
            self.obstacle_left = 0
        elif self.obstacle_left:
            self.obstacle_left -= 1
        elif random.random() < 1 / OBSTACLE_EVERY_S:
            self.obstacle_left = random.randint(3, 15)
        if self.obstacle_left:
            dist = random.randint(200, OBSTACLE_MM - 1)
        else:
            dist = self.usual_dist + random.randint(-100, 100)
        return {"agv_id": self.agv_id, "battery_soc": int(self.soc), "obstacle_dist_mm": dist}


class Bay:
    """One simulated charging bay, using the stand-in PLC from plc_bridge.py."""

    def __init__(self, number, plc_bridge):
        self.pb = plc_bridge
        self.station = f"plc-bay-{number:02d}"
        self.plc = plc_bridge.FakePlc()
        self.last = None
        self.last_sent = 0.0

    def status(self):
        return self.plc.read_word(self.pb.STATUS_WORD)

    def request(self, value):
        self.pb.set_bit(self.plc, 0, value)

    def state(self):
        status = self.status()
        return (self.plc.read_word(self.pb.CMD_WORD) & 1, status & 1, status >> 1 & 1)


def load_plc_bridge():
    sys.path.append(str(Path(__file__).resolve().parent / "plc_station"))
    try:
        import plc_bridge
    except ImportError as error:
        sys.exit(f"--bays needs plc_bridge.py in the plc_station folder ({error})")
    return plc_bridge


def make_client(args, bays, plc_bridge, commands):
    try:  # paho-mqtt 2.x
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:  # paho-mqtt 1.x
        client = mqtt.Client()

    def on_connect(client, userdata, flags, reason, properties=None):
        print(f"Connected to {args.broker}:{args.broker_port}")
        for station in bays:
            client.subscribe(f"{GROUP}/{station}/cmd", qos=1)

    def on_message(client, userdata, msg):
        try:
            commands.put((msg.topic.split("/")[-2], plc_bridge.parse_command(msg.payload)))
        except ValueError as error:
            print(f"Skipped command ({error}): {msg.topic} {msg.payload!r}")

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, args.broker_port, keepalive=60)
    client.loop_start()
    return client


def send(client, station, fields, qos):
    message = {"v": 1, "station_id": station, **fields}
    info = client.publish(f"{GROUP}/{station}/data", json.dumps(message), qos=qos)
    return info.rc == mqtt.MQTT_ERR_SUCCESS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bays", action="store_true", help="also simulate plc-bay-02 to plc-bay-11")
    ap.add_argument("--broker", default=BROKER)
    ap.add_argument("--broker-port", type=int, default=BROKER_PORT)
    args = ap.parse_args()

    plc_bridge = load_plc_bridge() if args.bays else None
    bays = {}
    if args.bays:
        for number in AGV_NUMBERS:
            bay = Bay(number, plc_bridge)
            bays[bay.station] = bay
    agvs = [Agv(n, bays.get(f"plc-bay-{n:02d}")) for n in AGV_NUMBERS]
    commands = queue.Queue()
    client = make_client(args, bays, plc_bridge, commands)
    print(f"Simulating {agvs[0].agv_id} to {agvs[-1].agv_id}"
          + (" with their charging bays" if bays else "") + ", Ctrl+C to stop")

    sent = 0
    next_tick = next_summary = time.monotonic()
    next_summary += SUMMARY_S
    try:
        while True:
            while not commands.empty():
                station, value = commands.get()
                if station in bays:
                    bays[station].request(value)
                    print(f"{utc_now()} {station} dock_request={value}")
            now = time.monotonic()
            for agv in agvs:
                reading = agv.step()
                reason = why_publish(reading, agv.last, now - agv.last_sent)
                if reason is None or check(reading):
                    continue
                fields = {"agv_id": agv.agv_id, "ts": utc_now(),
                          "battery_soc": reading["battery_soc"],
                          "obstacle_dist_mm": reading["obstacle_dist_mm"]}
                if not send(client, agv.station, fields, qos=0):
                    continue  # not connected, try again with the next reading
                sent += 1
                if reason != "heartbeat" and not (reason == "obstacle" and
                                                  agv.last["obstacle_dist_mm"] < OBSTACLE_MM):
                    print(f"{fields['ts']} {agv.agv_id} SoC {fields['battery_soc']}% "
                          f"distance {fields['obstacle_dist_mm']} mm ({reason})")
                agv.last, agv.last_sent = reading, now
            for bay in bays.values():
                state = bay.state()
                if state == bay.last and now - bay.last_sent < plc_bridge.HEARTBEAT_S:
                    continue
                fields = {"ts": utc_now(), "dock_request": state[0],
                          "bay_door_open": state[1], "charging_relay": state[2]}
                if not send(client, bay.station, fields, qos=1):
                    continue
                sent += 1
                if state != bay.last:
                    print(f"{fields['ts']} {bay.station} request={state[0]} "
                          f"door={state[1]} relay={state[2]}")
                bay.last, bay.last_sent = state, now
            if now >= next_summary:
                levels = ", ".join(f"{a.agv_id[4:]}:{int(a.soc)}%{'*' if a.charging() else ''}"
                                   for a in agvs)
                print(f"--- {sent} messages in the last {SUMMARY_S} s. "
                      f"Battery (* = charging): {levels}")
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
