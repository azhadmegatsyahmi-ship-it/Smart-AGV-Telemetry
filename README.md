# Smart-AGV-Telemetry

Smart AGV Telemetry and Predictive Charging System (UniKL IoT & Data Analytics, Group A MB).

A warehouse has 11 robots, called AGVs. This project watches their batteries and sends an AGV to a charging bay when its battery drops below 20%. The target is that no charge starts below 15%.

Everything is simulated. The stations send their readings to the team's Eclipse Mosquitto broker over MQTT. Node-RED will take them from there into PostgreSQL on Supabase, for Excel and Power BI. Node-RED is not built yet.

![Monitor window showing AGV-05, charging bay 05 and all 11 AGVs](stations/figures/station-monitor-view-list.png)

*The monitor window, here with the built-in stand-ins instead of Proteus and CX-Simulator, and with simulated bays (`run_all.py --fake --bays`).*

## How to run it

You need a Windows laptop. This is the short version. The [full guide](stations/README.md) explains every step, one full charge from start to finish, and what to do when something fails.

For both runs, connect to the same Wi-Fi as the broker laptop. The default broker is `192.168.0.100:1883` with anonymous access. If the IP changes, add `--broker NEW_IP` to the launcher command. For a separate Mosquitto instance on your own laptop, use `python run_all.py --fake --broker localhost`.

### Quick try, without Proteus or CX-Simulator

1. Install Python 3. Download this repo (Code → Download ZIP) and unzip it.
2. Open the `stations` folder in File Explorer, click the address bar, type `cmd` and press Enter.
3. Install the Python packages. You only do this once:
   ```
   python -m pip install -r requirements.txt
   ```
4. Start everything with one command:
   ```
   python run_all.py --fake
   ```

The monitor window opens. All 11 AGVs should show a battery, a task and a position. The Charging bay column says "No messages yet" for AGV-02 to AGV-11, because their bays are optional (add `--bays`). Use the **View** list in each panel to look at another AGV or bay. To stop everything, close the window.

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
   python run_all.py
   ```

`run_all.py` starts the monitor window, the other 10 AGVs (`fleet_sim.py`) and the dispatcher (`dispatcher.py`) together. The window connects to COM2 (Arduino) and COM7 (PLC) by itself. For other ports, use `--arduino-port` and `--plc-port`. You can also double-click `run_all.bat`. Python cannot start Proteus, CX-Simulator or the virtual COM pairs for you.

Until Node-RED exists, you send the dock request yourself with the **Request dock** button.

Only one person should run the stations at a time. The group shares the same topics, so two copies would mix their messages.

## What works and what does not yet

| Part | Status on 22 Dec 2026 |
|---|---|
| Proteus Arduino → `bridge.py` → MQTT | Works on Megat's laptop |
| CX-Simulator PLC ↔ Python bridge ↔ MQTT, one full charge | Works on Megat's laptop |
| `run_all.py`, `station_monitor.py`, `fleet_sim.py`, `dispatcher.py` | Tested on Linux with simulated stations and a local broker. A full Windows run with Proteus, CX-Simulator and the team's Mosquitto broker is pending. |
| Node-RED and live data in Supabase, Excel and Power BI | Not built yet |

The Proteus project and the CX-Programmer file are not in this repo. Build them from the guides, or ask Megat for copies.

## What is in this repo

| File or folder | What it is |
|---|---|
| [stations/README.md](stations/README.md) | The full guide, from start to finish |
| [stations/](stations) | The programs: launcher (`run_all.py`), monitor window, Arduino bridge, fleet simulator, dispatcher |
| [stations/agv_station/](stations/agv_station) | The Arduino program for AGV-01 |
| [stations/plc_station/](stations/plc_station) | The charging bay: PLC guide, PLC bridge, window version, manual dock request |
| [docs/data-flow.md](docs/data-flow.md) | How messages become database rows, in plain words |
| [docs/data-contracts-v1.md](docs/data-contracts-v1.md) | The formal message and database contracts. The two diagram pictures in it are older than the text |
