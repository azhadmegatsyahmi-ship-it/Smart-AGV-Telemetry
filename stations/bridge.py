"""
Smart AGV serial-to-MQTT bridge (contract 1, v1)
Group A MB, FSB32104 IoT and Data Analytics, Week 9

Reads one JSON line per second from the Arduino station (virtual COM port,
9600 baud), adds v, station_id and ts (UTC), checks the contract 1 rules and
publishes to uniklmfi/mb-a/<station_id>/data on the team's Mosquitto broker, QoS 0.

To save database space it does not publish every reading. It publishes only:
  - the first reading
  - when battery_soc crosses 20 % (dock request) or 15 % (KPI limit)
  - every reading while an obstacle is closer than 500 mm, and when it goes away
    (Node-RED needs these for its "more than 5 s" obstacle rule)
  - when battery_soc or obstacle_dist_mm moved far enough since the last message
  - every HEARTBEAT_S seconds if nothing else was sent
    (Node-RED ignores readings older than 10 s, so keep this at 5)
Change the numbers below to send more or less.

Install:  pip install pyserial paho-mqtt
Run:      python bridge.py --port COM2
Test without Proteus (stand-in):  python bridge.py --fake
"""
import argparse
import json
import random
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

BROKER = "192.168.0.100"
BROKER_PORT = 1883
GROUP = "uniklmfi/mb-a"

HEARTBEAT_S = 5           # longest time without a message, in seconds
SOC_STEP = 5              # publish when the battery moved this many %
DIST_STEP_MM = 500        # publish when the distance moved this many mm
SOC_LIMITS = (20, 15)     # always publish when the battery crosses these %
OBSTACLE_MM = 500         # publish every reading below this distance


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_client():
    try:  # paho-mqtt 2.x
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:  # paho-mqtt 1.x
        client = mqtt.Client()
    client.connect(BROKER, BROKER_PORT, keepalive=60)
    client.loop_start()
    return client


def check(reading):
    """Return an error text, or None if the reading follows contract 1."""
    for field in ("agv_id", "battery_soc", "obstacle_dist_mm"):
        if field not in reading:
            return f"missing {field}"
    if not isinstance(reading["battery_soc"], int) or not 0 <= reading["battery_soc"] <= 100:
        return "battery_soc must be an integer 0-100"
    if not isinstance(reading["obstacle_dist_mm"], int) or reading["obstacle_dist_mm"] < 0:
        return "obstacle_dist_mm must be an integer >= 0"
    return None


def why_publish(reading, last, seconds_since):
    """Return the reason to publish this reading, or None to skip it."""
    if last is None:
        return "first reading"
    soc, old_soc = reading["battery_soc"], last["battery_soc"]
    dist, old_dist = reading["obstacle_dist_mm"], last["obstacle_dist_mm"]
    if reading["agv_id"] != last["agv_id"]:
        return "new AGV"
    for limit in SOC_LIMITS:
        if (soc < limit) != (old_soc < limit):
            return f"battery crossed {limit}%"
    if dist < OBSTACLE_MM:
        return "obstacle"
    if old_dist < OBSTACLE_MM:
        return "obstacle ended"
    if abs(soc - old_soc) >= SOC_STEP:
        return "battery changed"
    if abs(dist - old_dist) >= DIST_STEP_MM:
        return "distance changed"
    if seconds_since >= HEARTBEAT_S:
        return "heartbeat"
    return None


def serial_lines(port, baud):
    import serial
    with serial.Serial(port, baud, timeout=2) as ser:
        print(f"Listening on {port} at {baud} baud")
        while True:
            line = ser.readline().decode("ascii", errors="ignore").strip()
            if line:
                yield line


def fake_lines(agv_id):
    """Stand-in station: fake readings, one per second (report section 2.6)."""
    second = 0
    while True:
        # Battery loses 1 % every 5 s; an obstacle stays 8 s in every 40 s.
        soc = 60 - second // 5 % 56
        near = second % 40 >= 32
        dist = random.randint(250, 350) if near else random.randint(1900, 2100)
        second += 1
        yield json.dumps({"agv_id": agv_id, "battery_soc": soc, "obstacle_dist_mm": dist})
        time.sleep(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM2", help="bridge end of the virtual COM pair")
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--station", default="arduino-agv-01")
    ap.add_argument("--fake", action="store_true", help="send fake readings, no serial port")
    args = ap.parse_args()

    topic = f"{GROUP}/{args.station}/data"
    client = make_client()
    print(f"Connected to {BROKER}:{BROKER_PORT}, publishing to {topic}")
    print(f"Publishing on changes and every {HEARTBEAT_S} s, other readings are skipped")

    lines = fake_lines("AGV-01") if args.fake else serial_lines(args.port, args.baud)
    last = None
    last_sent = 0.0
    skipped = 0
    try:
        for line in lines:
            try:
                reading = json.loads(line)
            except json.JSONDecodeError:
                print(f"Skipped (not JSON): {line}")
                continue
            error = check(reading)
            if error:
                print(f"Skipped ({error}): {line}")
                continue
            reason = why_publish(reading, last, time.monotonic() - last_sent)
            if reason is None:
                skipped += 1
                continue
            message = {
                "v": 1,
                "station_id": args.station,
                "agv_id": reading["agv_id"],
                "ts": utc_now(),
                "battery_soc": reading["battery_soc"],
                "obstacle_dist_mm": reading["obstacle_dist_mm"],
            }
            payload = json.dumps(message)
            if client.publish(topic, payload, qos=0).rc != mqtt.MQTT_ERR_SUCCESS:
                print("Not connected to the broker, trying again with the next reading")
                continue
            print(f"Published {message['ts']} {topic} {payload} ({reason}, {skipped} skipped)")
            last, last_sent, skipped = reading, time.monotonic(), 0
    except KeyboardInterrupt:
        print("Stopped")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
