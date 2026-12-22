"""
Smart AGV PLC-to-MQTT bridge (charging bay station plc-bay-01)
Group A MB, FSB32104 IoT and Data Analytics

Omron PLC in CX-Simulator  <- Host Link, COM3/COM4 ->  this program  <- MQTT ->  broker

  MQTT to PLC:  uniklmfi/mb-a/plc-bay-01/cmd   {"v": 1, "dock_request": 1}
                -> written to CIO 1200 (bit 1200.00 = dock_request;
                bit 1200.01 = agv_arrived, set by the button in plc_ui.py)
  PLC to MQTT:  CIO 1201 is read twice a second (bit 1201.00 = bay_door_open,
                bit 1201.01 = charging_relay)
                -> uniklmfi/mb-a/plc-bay-01/data, on every change and every 60 s
                (HEARTBEAT_S below, also used by plc_ui.py)

Install:  pip install pyserial paho-mqtt
Run:      python plc_bridge.py --port COM4
Test without CX-Simulator (stand-in):  python plc_bridge.py --fake
"""
import argparse
import json
import queue
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

BROKER = "192.168.0.100"
BROKER_PORT = 1883
GROUP = "uniklmfi/mb-a"
CMD_WORD = 1200
STATUS_WORD = 1201
POLL_S = 0.5
HEARTBEAT_S = 60  # longest time without a message; raise it to store less

END_CODES = {
    "01": "PLC is in RUN mode, switch it to MONITOR mode",
    "13": "checksum (FCS) error",
    "14": "format error",
    "15": "wrong word address",
    "18": "frame length error",
}


class PlcError(Exception):
    pass


def fcs(text):
    """Host Link checksum: XOR of all characters, as two hex digits."""
    result = 0
    for char in text:
        result ^= ord(char)
    return f"{result:02X}"


class HostLinkPlc:
    """Omron Host Link C-mode, unit number 0. RR reads CIO words, WR writes them."""

    def __init__(self, port, baud):
        import serial
        self.ser = serial.Serial(port, baud, bytesize=serial.SEVENBITS,
                                 parity=serial.PARITY_EVEN,
                                 stopbits=serial.STOPBITS_TWO, timeout=2)

    def command(self, header, text):
        body = f"@00{header}{text}"
        self.ser.reset_input_buffer()
        self.ser.write(f"{body}{fcs(body)}*\r".encode("ascii"))
        reply = self.ser.read_until(b"\r").decode("ascii", errors="replace")
        if not reply:
            raise PlcError("no answer from the PLC")
        if len(reply) < 11 or not reply.startswith(f"@00{header}") or not reply.endswith("*\r"):
            raise PlcError(f"unexpected answer {reply!r}")
        if fcs(reply[:-4]) != reply[-4:-2]:
            raise PlcError("answer has a wrong checksum")
        end_code = reply[5:7]
        if end_code != "00":
            raise PlcError(f"end code {end_code}: {END_CODES.get(end_code, 'see the Host Link manual')}")
        return reply[7:-4]

    def read_word(self, word):
        return int(self.command("RR", f"{word:04d}0001"), 16)

    def write_word(self, word, value):
        self.command("WR", f"{word:04d}{value:04X}")


class FakePlc:
    """Stand-in for the ladder program (3 s timers).

    With auto=True the AGV also arrives by itself 5 s after a dock request.
    """

    def __init__(self, auto=True):
        self.auto = auto
        self.word = 0
        self.door = False
        self.since = self.empty_since = time.monotonic()

    def write_word(self, word, value):
        if (value ^ self.word) & 1:
            self.since = time.monotonic()
        self.word = value

    def read_word(self, word):
        if word == CMD_WORD:
            return self.word
        now = time.monotonic()
        request = bool(self.word & 1)
        arrived = bool(self.word >> 1 & 1) or (self.auto and request and now - self.since >= 5)
        if request and not self.door:
            self.door, self.opened = True, now
        if request or arrived:
            self.empty_since = now
        elif now - self.empty_since >= 3:
            self.door = False
        relay = request and arrived and now - self.opened >= 3
        return int(self.door) | int(relay) << 1


def set_bit(plc, bit, value):
    """Change one bit of the command word and leave the other bits alone."""
    old = plc.read_word(CMD_WORD)
    plc.write_word(CMD_WORD, old & ~(1 << bit) | value << bit)


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_command(payload):
    """Return 0 or 1, or raise ValueError if the message breaks the contract."""
    message = json.loads(payload)
    if not isinstance(message, dict) or message.get("v") != 1:
        raise ValueError("v must be 1")
    request = message.get("dock_request")
    if type(request) is not int or request not in (0, 1):
        raise ValueError("dock_request must be 0 or 1")
    return request


def make_client(args, cmd_topic, commands):
    try:  # paho-mqtt 2.x
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:  # paho-mqtt 1.x
        client = mqtt.Client()

    def on_connect(client, userdata, flags, reason, properties=None):
        print(f"Connected to {args.broker}:{args.broker_port}, listening on {cmd_topic}")
        client.subscribe(cmd_topic, qos=1)

    def on_message(client, userdata, msg):
        try:
            commands.put(parse_command(msg.payload))
        except ValueError as error:
            print(f"Skipped command ({error}): {msg.payload!r}")

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, args.broker_port, keepalive=60)
    client.loop_start()
    return client


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM4", help="bridge end of the PLC's virtual COM pair")
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--station", default="plc-bay-01")
    ap.add_argument("--broker", default=BROKER)
    ap.add_argument("--broker-port", type=int, default=BROKER_PORT)
    ap.add_argument("--fake", action="store_true", help="no CX-Simulator, use a stand-in PLC")
    args = ap.parse_args()

    data_topic = f"{GROUP}/{args.station}/data"
    commands = queue.Queue()
    plc = FakePlc() if args.fake else HostLinkPlc(args.port, args.baud)
    print("Using the stand-in PLC" if args.fake else f"PLC on {args.port}, {args.baud} baud, 7 data bits, even, 2 stop bits")
    client = make_client(args, f"{GROUP}/{args.station}/cmd", commands)

    pending = None
    last_status = None
    last_sent = 0.0
    try:
        while True:
            while not commands.empty():
                pending = commands.get()
            try:
                if pending is not None:
                    set_bit(plc, 0, pending)
                    print(f"Wrote {utc_now()} dock_request={pending} to CIO {CMD_WORD}")
                    pending = None
                request = plc.read_word(CMD_WORD) & 1
                status = plc.read_word(STATUS_WORD)
            except PlcError as error:
                print(f"PLC problem: {error}")
                time.sleep(2)
                continue
            state = (int(request), status & 1, status >> 1 & 1)
            if state != last_status or time.monotonic() - last_sent >= HEARTBEAT_S:
                payload = json.dumps({
                    "v": 1,
                    "station_id": args.station,
                    "ts": utc_now(),
                    "dock_request": state[0],
                    "bay_door_open": state[1],
                    "charging_relay": state[2],
                })
                client.publish(data_topic, payload, qos=1)
                print(f"Published {data_topic} {payload}")
                last_status = state
                last_sent = time.monotonic()
            time.sleep(POLL_S)
    except KeyboardInterrupt:
        print("Stopped")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
