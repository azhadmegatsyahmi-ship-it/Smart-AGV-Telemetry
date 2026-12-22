# Smart-AGV-Telemetry

Smart AGV Telemetry and Predictive Charging System (UniKL IoT & Data Analytics, Group A MB).

Simulated AGV battery and obstacle telemetry flows over MQTT (Mosquitto) into Node-RED, which drives an Omron PLC simulator and stores data in PostgreSQL on Supabase for Excel and Power BI analysis.

- [Data contracts v1](docs/data-contracts-v1.md): the MQTT message contract, the message-to-database mapping and the change rule. Updated 22 Dec 2026; the two diagram pictures in it are from before that update.
- [How the data flows](docs/data-flow.md): the same contracts in plain words, with example messages and the rows they become.

## Stations

- **Arduino AGV station (Proteus):** [guide](stations/STATION-GUIDE.md), [sketch](stations/agv_station/agv_station.ino) and [serial-to-MQTT bridge](stations/bridge.py). The bridge publishes on changes and at least every 5 s.
- **PLC charging bay station (CX-Simulator):** [guide](stations/plc_station/PLC-GUIDE.md), [PLC-to-MQTT bridge](stations/plc_station/plc_bridge.py), [window version](stations/plc_station/plc_ui.py) and [manual dock request](stations/plc_station/dock_request.py). The bridge publishes on changes and at least every 60 s.
