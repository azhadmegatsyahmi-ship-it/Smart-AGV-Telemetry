# Smart AGV Telemetry: the whole flow, from start to finish

Group A MB, FSB32104 IoT and Data Analytics. Last updated 22 Dec 2026.

Read this first. It explains what the system does, how to run it on a Windows laptop, and what is still missing. The other guides have the details.

## 1. What the system is

A warehouse has 11 robots, called AGVs (automated guided vehicles). If an AGV's battery runs too low before it charges, the battery wears out faster. The system watches every battery and sends the AGV to a charging bay when it drops **below 20%**.

The group's target (KPI) is that **0%** of charges start with the battery below 15%.

There is no real robot or real PLC. Everything is simulated:

| Part of the warehouse | What plays that part |
|---|---|
| AGV-01 | An Arduino circuit in Proteus. You turn two knobs for the battery and the obstacle distance |
| AGV-02 to AGV-11 | A Python program, `fleet_sim.py` |
| Position and task of all 11 AGVs | A Python program, `dispatcher.py` |
| Charging bay 01 (door and charging relay) | An Omron PLC program in CX-Simulator |
| Charging bays 02 to 11 | `fleet_sim.py --bays` (optional) |

## 2. The flow in one picture

```
 STATIONS (built)
 Proteus Arduino ──COM1/COM2──► bridge.py ─────┐
 fleet_sim.py (AGV-02 to AGV-11) ──────────────┤
 dispatcher.py (position and task) ────────────┤
 CX-Simulator PLC ◄─COM5/COM7─► plc_bridge.py ─┤
                                               ▼
                                 Mosquitto (192.168.0.100:1883)
                                      │                 │
                                      ▼                 ▼
                          Node-RED (NOT BUILT YET)   station_monitor.py
                                      │              (a window to watch it all)
                                      ▼
                             Supabase database
                                      │
                                      ▼
                             Excel and Power BI
```

`station_monitor.py` can also do the work of `bridge.py` and `plc_bridge.py`. Section 5 uses it that way.

In words:

1. **Each station measures something**, such as "AGV-01 has 46% battery".
2. **It sends a small text message** to the MQTT broker. The broker is like a post office: stations send messages to it, and any program that asked for them gets a copy.
3. **Node-RED will read the messages**, check them and combine them. It will also decide when an AGV must charge, and send a **dock request** back through the broker to the charging bay.
4. **Node-RED will save rows** in the Supabase database.
5. **Excel and Power BI** use those rows for the charts and the KPI.

Steps 1 and 2 work today. Steps 3 and 4 wait for Node-RED. Until then, you send the dock request yourself with a button.

### The message addresses (topics)

Every topic starts with the group code `uniklmfi/mb-a`. Subscribe to `uniklmfi/mb-a/+/data` in Node-RED to receive AGV, dispatcher and bay readings.

| Topic | From | What is in it |
|---|---|---|
| `uniklmfi/mb-a/arduino-agv-01/data` (up to `-11`) | AGVs | `battery_soc`, `obstacle_dist_mm` |
| `uniklmfi/mb-a/dispatcher-1/data` | Dispatcher | `pos_x`, `pos_y`, `task_status` for each AGV |
| `uniklmfi/mb-a/plc-bay-01/data` (up to `-11`) | Charging bays | `dock_request`, `bay_door_open`, `charging_relay` |
| `uniklmfi/mb-a/plc-bay-01/cmd` (up to `-11`) | Node-RED later, you for now | `dock_request`: 1 = come and charge, 0 = finished |

One real message from AGV-01:

```json
{ "v": 1, "station_id": "arduino-agv-01", "agv_id": "AGV-01", "ts": "2026-12-18T10:14:01Z",
  "battery_soc": 46, "obstacle_dist_mm": 1681 }
```

`ts` is in UTC. Malaysian time is 8 hours ahead.

**Which field goes to which database column?** See [How the data flows](../docs/data-flow.md), which explains it with examples. The formal version is the group's [data contracts](../docs/data-contracts-v1.md). The main idea: one message is **not** one database row.

## 3. What is in this folder

```
stations\
├── README.md               this file
├── STATION-GUIDE.md        how to build the Arduino station, and more on the dispatcher
├── run_all.py              starts all the Python parts with one command
├── run_all.bat             the same, by double-click
├── requirements.txt        the Python packages to install
├── station_monitor.py      the window that shows everything
├── bridge.py               Arduino to MQTT. The other programs here also need it
├── fleet_sim.py            simulates AGV-02 to AGV-11
├── dispatcher.py           position and task of all 11 AGVs
├── figures\                screenshots of the Arduino station and the monitor window
├── agv_station\
│   └── agv_station.ino     the Arduino program
└── plc_station\
    ├── PLC-GUIDE.md        how to build the PLC station, with the ladder program
    ├── plc_bridge.py       PLC to MQTT and back
    ├── plc_ui.py           the same job, with a window for bay 01 only
    ├── dock_request.py     sends a dock request by hand
    └── figures\            screenshots of one full charge in CX-Simulator
```

Keep the file names and the `plc_station` folder as they are, because the programs look for each other by name.

The Proteus project and the CX-Programmer file are not in this folder. Build them from the two guides, or get Megat's copies.

## 4. Set up once

1. **Get the files:** on the GitHub page, press Code → Download ZIP and unzip it, or use `git clone`.
2. **Install the programs:** Arduino IDE, Proteus 8, CX-Programmer, CX-Simulator, Python 3, and com0com or VSPE (these make virtual COM cables).
3. **Install the Python packages.** In Command Prompt, in the `stations` folder:
   ```
   python -m pip install -r requirements.txt
   ```
4. **Make two virtual cables** in com0com or VSPE. What goes into one end comes out of the other:

   | Cable | Simulator end | Python end | Speed |
   |---|---|---|---|
   | Arduino | COM1 (COMPIM in Proteus) | COM2 | 9600 baud |
   | PLC | COM5 (CX-Simulator) | COM7 | 9600 baud |

   These are the ports on Megat's laptop. Other free numbers work too, if you use the same ones everywhere.
5. **Build the Arduino station:** steps 3 and 4 of [STATION-GUIDE.md](STATION-GUIDE.md).
6. **Build the PLC station:** steps 2 to 4 of [PLC-GUIDE.md](plc_station/PLC-GUIDE.md). That guide uses COM3 and COM4 as its example. Use COM5 where it says COM3, and COM7 where it says COM4.

## 5. Run it

Connect to the same Wi-Fi as the Mosquitto laptop. The stations use anonymous MQTT at `192.168.0.100:1883`, including in `--fake` mode. If the broker laptop gets a new IPv4 address, use `python run_all.py --broker NEW_IP` and set the same address in Node-RED.

Start things in this order.

**1. Arduino.** Open the Proteus project and press Play.

**2. PLC.** Start CX-Simulator **from the Windows Start menu**, not from CX-Programmer. Then connect CX-Programmer to it, transfer the program and choose PLC → Operating Mode → **Monitor**.

**3. All the Python parts.** Open the `stations` folder in File Explorer, click the address bar, type `cmd` and press Enter. Then run:

```
python run_all.py
```

This starts `fleet_sim.py`, `dispatcher.py` and the monitor window together. The window connects to the Arduino (COM2) and the PLC (COM7) by itself. If a panel shows a problem, fix it and press **Connect** in that panel. You can also double-click `run_all.bat` instead of typing the command.

All 11 rows of the "All 11 AGVs" table should now show a battery, a task and a position. The Charging bay column says "No messages yet" for AGV-02 to AGV-11 unless you use `--bays` (see below).

**To look at another AGV or bay,** choose it in the **View** list at the top of a panel. AGV-01 and bay 01 stay connected in the background. The COM port row always belongs to those two. Bays 02 to 11 only send data with `--bays`.

**To stop everything,** close the window or press Ctrl+C in the Command Prompt.

| Add this | What it does |
|---|---|
| `--fake` | Uses stand-ins, so you do not need Proteus or CX-Simulator |
| `--arduino-port COM4` | Uses another port for the Arduino |
| `--plc-port COM8` | Uses another port for the PLC |
| `--bays` | Also simulates bays 02 to 11 (see below) |
| `--no-connect` | Opens the window without connecting. You press Connect yourself |
| `--verbose` | Shows every message of the fleet and the dispatcher in the Command Prompt |

### Prefer to start each part yourself?

Run each of these in its own Command Prompt instead of `run_all.py`. Then press **Connect** in both panels.

```
python station_monitor.py
python fleet_sim.py
python dispatcher.py
```

### Rules to avoid trouble

- **One program per COM port.** While the monitor is connected, do not run `bridge.py`, `plc_bridge.py` or `plc_ui.py`.
- **One copy of each station.** If two people run `run_all.py`, `fleet_sim.py` or `dispatcher.py` at the same time, their messages mix, because the group shares the same topics.

### No Proteus or CX-Simulator?

Run `python run_all.py --fake`. The window then makes up the readings, so you can still see the flow. To replace only one of the two, use `--no-connect`, tick the **Stand-in** box in that panel and press Connect in both.

### Prefer Command Prompt to the window?

Run each of these in its own Command Prompt instead of `station_monitor.py`. Start `fleet_sim.py` and `dispatcher.py` as above:

```
python bridge.py --port COM2
python plc_station\plc_bridge.py --port COM7
```

### Bays for the other AGVs

`python fleet_sim.py` lets AGV-02 to AGV-11 charge by themselves. With `--bays` (on `run_all.py` or `fleet_sim.py`) they get their own charging bays, but then they **wait for a dock request** and do not charge without one. Until Node-RED exists, you send it yourself. In the monitor window, choose the bay in the **View** list and press **Request dock**, then **End charging** when the battery is full. The simulated AGV arrives and leaves by itself. Or use Command Prompt, for example for AGV-05:

```
python plc_station\dock_request.py 1 --station plc-bay-05
python plc_station\dock_request.py 0 --station plc-bay-05
```

## 6. Follow one charge from start to finish

This shows the whole idea with AGV-01 and bay 01. You do the jobs marked *(you)*. Node-RED will take over the two dock request jobs later.

| Step | What you do | What happens |
|---|---|---|
| 1 | Turn the battery knob in Proteus below 20% *(you)* | The red LED turns on. The dispatcher drives AGV-01 to its bay |
| 2 | Press **Request dock** *(you, later Node-RED)* | The PLC opens the bay door |
| 3 | Wait 3 seconds, then press **AGV arrived** *(you)* | The charging relay turns on. The dispatcher shows Charging |
| 4 | Turn the battery knob up to about 95% *(you)* | The battery is "full". The knob does not move by itself |
| 5 | Press **End charging** *(you, later Node-RED)* | The charging relay turns off |
| 6 | Press **AGV left** *(you)* | The door closes after 3 seconds. AGV-01 goes back to work |

When Node-RED is built, this whole charge becomes **one row** in the table `fact_charging_events`.

## 7. How often messages are sent

Stations send when something changes. If nothing changes, they still send a regular "I'm still here" message, called the **heartbeat**.

| Station | Sends at once when | Heartbeat |
|---|---|---|
| AGVs | Battery crosses 20% or 15%, battery moves 5% or more, distance moves 500 mm or more, or an obstacle is closer than 500 mm (every reading, until it is gone) | 5 s |
| Dispatcher | An AGV's task changes | 5 s per AGV |
| Charging bays | The request, door or relay changes | 60 s |

Keep the 5 s values. The contracts say Node-RED should skip data older than 10 s.

Many messages do not mean many rows. The plan is for Node-RED to save one row per AGV every 60 s, plus a few extra rows for obstacles and charges.

## 8. What works and what does not yet

| Part | Status on 22 Dec 2026 |
|---|---|
| Proteus Arduino → `bridge.py` → MQTT | **Works** on Megat's laptop (18 Dec) |
| CX-Simulator PLC ↔ Python bridge ↔ MQTT, one full charge | **Works** on Megat's laptop (22 Dec) |
| `run_all.py`, `station_monitor.py`, `fleet_sim.py`, `dispatcher.py` | **Built.** Tested on Linux with simulated stations and a local broker. A full Windows run with Proteus, CX-Simulator and the team's Mosquitto broker is pending. |
| Node-RED: checks, dock requests, saving to the database, dashboard | **Not built yet** (Ahmad Fauzan) |
| Database tables in Supabase | **Designed and filled with made-up data** in Week 5 (Iman Haikal). No live station data goes in yet |
| Excel and Power BI on live data | **Planned** (whole group) |
| The group's own Mosquitto broker | **Configured.** The stations default to `192.168.0.100:1883` on the team Wi-Fi. |

Still to be agreed by the group: the charging bay topics, bay NN belongs to AGV-NN, charging stops at 95%, and the sending rates.

## 9. If something does not work

| Problem | Try this |
|---|---|
| "could not open port" | Another program is using that COM port. Close it. Or the virtual cable does not exist |
| Arduino panel shows no readings | Check that Proteus is playing and COMPIM is on COM1. If it is still empty, swap TXD and RXD on the COMPIM |
| "no answer from the PLC" | Start CX-Simulator from the Start menu and check that it uses COM5 |
| "end code 01" | The PLC is in Run mode. Change it to Monitor |
| Dock request shows REQUESTED but the door stays closed | The ladder program is probably not running. Transfer it again and choose Monitor mode |
| The relay does not turn on | Press **AGV arrived**, and wait for the 3 second door timer |
| The dispatcher shows an AGV as Idle all the time | It gets no battery data. Start the monitor (AGV-01) or `fleet_sim.py` (the others) |
| "Missing Python packages" | Run the `pip install` command that it shows, then try again |
| Cannot connect to the broker | Verify the broker laptop's Wi-Fi IPv4 address with `ipconfig`. In Windows PowerShell on the station laptop, run `Test-NetConnection 192.168.0.100 -Port 1883` with the current address and check for `TcpTestSucceeded : True`. |

More fixes are at the end of [STATION-GUIDE.md](STATION-GUIDE.md) and [PLC-GUIDE.md](plc_station/PLC-GUIDE.md).

## 10. If two documents disagree

Older files, reports and pictures still have older values. This includes the two diagrams in the data contracts. Use the values in this README:

| Topic | Old value | Use this |
|---|---|---|
| Topic prefix | `fsb3204/ima-a` | `uniklmfi/mb-a` |
| Broker | Public HiveMQ | Eclipse Mosquitto at `192.168.0.100:1883` |
| AGV sending rate | Every 1 s | On change, and at least every 5 s |
| PLC link | Node-RED talks to the PLC directly | Through MQTT and the Python bridge |
| PLC COM ports | COM3 and COM4 | COM5 and COM7 on Megat's laptop |
