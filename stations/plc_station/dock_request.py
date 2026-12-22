"""
Stand-in for Node-RED: sends one dock request to the PLC station.

  python dock_request.py 1     AGV needs charging (Node-RED will do this when SoC < 20 %)
  python dock_request.py 0     charging finished, AGV leaves
"""
import argparse
import json

import paho.mqtt.publish as publish

ap = argparse.ArgumentParser()
ap.add_argument("dock_request", type=int, choices=(0, 1))
ap.add_argument("--station", default="plc-bay-01")
ap.add_argument("--broker", default="broker.hivemq.com")
ap.add_argument("--broker-port", type=int, default=1883)
args = ap.parse_args()

topic = f"uniklmfi/mb-a/{args.station}/cmd"
payload = json.dumps({"v": 1, "dock_request": args.dock_request})
publish.single(topic, payload, qos=1, hostname=args.broker, port=args.broker_port)
print(f"Sent {topic} {payload}")
