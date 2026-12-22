# Smart-AGV-Telemetry

Smart AGV Telemetry and Predictive Charging System (UniKL IoT & Data Analytics, Group A MB).

This project simulates 11 automated guided vehicles (AGVs) in a warehouse. The dispatcher routes an AGV toward its charging bay when its battery drops below **20%**. The goal is to start every charge at **15% or higher**.

The Python stations publish battery, obstacle, position, task and charging-bay data over MQTT through Eclipse Mosquitto. The [Node-RED dashboard](Smart_AGV_Node_RED_GitHub_Package/node-red/README.md) combines these readings into a fleet view. Node-RED requests a dock below 20% and ends charging at 95% or higher. Each AGV uses its matching numbered bay.

![Monitor window showing AGV-05, charging bay 05 and all 11 AGVs](stations/figures/station-monitor-view-list.png)

*The monitor window, here with the built-in stand-ins instead of Proteus and CX-Simulator, and with simulated bays (`run_all.py --fake --bays`).*

## Open the Node-RED dashboard

Download or clone this repository on the Node-RED laptop. **Demo** previews the interface with sample data. **Live** shows messages received from the stations.

1. In Node-RED, open **Manage palette** and check that `@flowfuse/node-red-dashboard` and `node-red-contrib-postgresql` are installed.
2. Disable any older copy of the fleet receiver to avoid duplicate subscriptions and page paths.
3. Use **Import → select a file to import** and choose [flows.json](Smart_AGV_Node_RED_GitHub_Package/node-red/flows.json).
4. Check that **MQTT In (Aqil Broker)** points to the Mosquitto laptop at `192.168.0.100:1883` and subscribes to `uniklmfi/mb-a/+/data` at QoS 0.
5. Click **Deploy**.
6. Open [MB-A Fleet](http://127.0.0.1:1880/dashboard/mb-a-fleet) on the Node-RED laptop.

Select an AGV to see its latest 16 battery samples. The charging bay monitor shows the dock request, door and relay signals. The activity log records low battery, charging transitions and obstacles closer than 500 mm for more than 5 seconds.

## Run the stations on Windows

The [station guide](stations/README.md) covers the virtual COM ports, one full charge and troubleshooting.

Connect the station and Node-RED laptops to the same Wi-Fi as the broker laptop. The default broker is `192.168.0.100:1883` with anonymous access. If the IP changes, update the MQTT broker in Node-RED and add `--broker NEW_IP` to the launcher command.

### Quick try, without Proteus or CX-Simulator

1. Install Python 3. Download this repo (Code → Download ZIP) and unzip it.
2. Open the `stations` folder in File Explorer, click the address bar, type `cmd` and press Enter.
3. Install the Python packages. You only do this once:
   ```
   python -m pip install -r requirements.txt
   ```
4. Start the stations with simulated AGVs and charging bays.
   ```
   python run_all.py --fake --bays
   ```

In **Live** mode, the dashboard should show 11 AGVs with battery, task and position data. Check the charging bay monitor for 11 bays. Omit `--bays` to simulate only bay 01. Close the Python monitor to stop the stations.

### Full run

Set up once:

1. Install the Python packages, as above.
2. Make two virtual COM pairs with com0com or VSPE: **COM1 ↔ COM2** for the Arduino, and **COM5 ↔ COM7** for the PLC. Other free numbers also work.
3. Build the Arduino station in Proteus: [station guide](stations/STATION-GUIDE.md).
4. Build the PLC station in CX-Programmer: [PLC guide](stations/plc_station/PLC-GUIDE.md).

Then start things in this order:

1. **Proteus:** open the project and press Play.
2. **CX-Simulator:** start it from the Windows Start menu. Connect CX-Programmer to it, transfer the program and choose **Monitor** mode.
3. **All the Python parts:** in the `stations` folder, run
   ```
   python run_all.py --bays
   ```

`run_all.py` starts the monitor window, the other 10 AGVs (`fleet_sim.py`) and the dispatcher (`dispatcher.py`) together. The window connects to COM2 (Arduino) and COM7 (PLC) by itself. For other ports, use `--arduino-port` and `--plc-port`. You can also double-click `run_all.bat`. Python cannot start Proteus, CX-Simulator or the virtual COM pairs for you.

For bay 01, press **AGV arrived** after the door opens, then raise the Proteus battery reading to 95%. Press **AGV left** once the relay turns off. Bays 02?11 simulate arrival, charging and departure automatically.

Only one person should run the stations at a time. The group shares the same topics, so two copies would mix their messages.

### If Live shows no readings

- **Broker timeout** — Check the broker laptop's current Wi-Fi IPv4 address. From Windows PowerShell on the station laptop, run `Test-NetConnection 192.168.0.100 -Port 1883` using that address. Look for `TcpTestSucceeded : True`.
- **Invalid source timestamp** — Synchronise both laptop clocks. The receiver expects ISO 8601 UTC timestamps and rejects unparseable values or readings more than 5 seconds ahead of its clock.
- **Missing task or position** — Check that the dispatcher is publishing to `uniklmfi/mb-a/dispatcher-1/data`. The dashboard's manual simulator only feeds the AGV input. Use the Python launcher to test the full data path.

## Integration status

| Part | Status on 22 Dec 2026 |
|---|---|
| Proteus Arduino → `bridge.py` → MQTT | Works on Megat's laptop |
| CX-Simulator PLC ↔ Python bridge ↔ MQTT, one full charge | Works on Megat's laptop |
| `run_all.py`, `station_monitor.py`, `fleet_sim.py`, `dispatcher.py` | Tested on Linux with simulated stations and a local broker. A full Windows run with Proteus, CX-Simulator and the team's Mosquitto broker is pending. |
| Node-RED and FlowFuse Dashboard 2.0 | Receiver and dashboard included. The team confirmed automatic docking over MQTT. |
| Dock commands and charging events | Auto Dock sends requests and releases through MQTT. [Optional charging logger](Smart_AGV_Node_RED_GitHub_Package/node-red/README.md#record-a-charging-session) records completed sessions for fixed AGV-to-bay assignments. Requires the proposed SQL update. |
| Supabase, Excel and Power BI | The flow includes optional telemetry and obstacle inserts. Writes default to off (`ENABLE_DATABASE = false`). See the [database setup](Smart_AGV_Node_RED_GitHub_Package/node-red/README.md#database) before enabling them. Live reporting is pending. |

The Proteus project and the CX-Programmer file are not in this repo. Build them from the guides, or ask Megat for copies.

## What is in this repo

| File or folder | What it is |
|---|---|
| [Node-RED package](Smart_AGV_Node_RED_GitHub_Package/node-red/) | Import `flows.json`. The separate `dashboard.html` contains the editable UI template embedded in the flow. |
| [stations/README.md](stations/README.md) | Station setup and charging walkthrough |
| [stations/](stations) | The programs: launcher (`run_all.py`), monitor window, Arduino bridge, fleet simulator, dispatcher |
| [stations/agv_station/](stations/agv_station) | The Arduino program for AGV-01 |
| [stations/plc_station/](stations/plc_station) | The charging bay: PLC guide, PLC bridge, window version, manual dock request |
| [docs/data-flow.md](docs/data-flow.md) | How messages become database rows, in plain words |
| [docs/data-contracts-v1.md](docs/data-contracts-v1.md) | The formal message and database contracts. The two diagram pictures in it are older than the text |
