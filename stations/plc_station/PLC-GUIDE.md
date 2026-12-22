# PLC station guide: charging bay in CX-Simulator + Python MQTT bridge

Goal: the Omron PLC runs the charging bay (door and charging relay) in CX-Simulator, takes `dock_request` from MQTT, and publishes its door and relay states, as designed in the Week 3 report.

Files in this folder:

- `plc_bridge.py`: links the PLC to the MQTT broker
- `plc_ui.py`: the same job as `plc_bridge.py`, with a window
- `dock_request.py`: sends a dock request by hand, until Node-RED does it

**COM ports:** this guide uses COM3 (simulator) and COM4 (Python) as its example. Use your own pair everywhere instead. On Megat's laptop it is COM5 (simulator) and COM7 (Python), and those are the numbers in [the main stations guide](../README.md).

Data path: CX-Simulator (COM3) ↔ virtual cable ↔ COM4 ↔ `plc_bridge.py` ↔ Mosquitto at `192.168.0.100:1883`

| Topic | Direction | Example |
|---|---|---|
| `uniklmfi/mb-a/plc-bay-01/cmd` | Node-RED → PLC | `{"v": 1, "dock_request": 1}` |
| `uniklmfi/mb-a/plc-bay-01/data` | PLC → Node-RED | `{"v": 1, "station_id": "plc-bay-01", "ts": "...", "dock_request": 1, "bay_door_open": 1, "charging_relay": 0}` |

These two topics are a proposal. They are new, so the group must agree to them under the contract change rule. Ahmad Fauzan's flow must also tell PLC messages from Arduino messages, because `uniklmfi/mb-a/+/data` receives both.

## Step 1: Make a second virtual COM pair

COM1 and COM2 belong to the Arduino station. In com0com or VSPE, make another pair: **COM3 and COM4**. Check that both appear in Device Manager → Ports. If those numbers are taken, use any two free ones and change them below.

## Step 2: Write the ladder program in CX-Programmer

1. File → New. Device Type **CJ1M**, then Settings → CPU Type **CPU11**.
2. Add these symbols:

| Name | Type | Address | Meaning |
|---|---|---|---|
| dock_request | BOOL | 1200.00 | From MQTT, written by the bridge |
| agv_arrived | BOOL | 1200.01 | Simulated proximity sensor: the button in plc_ui.py, or switch it by hand |
| bay_door_open | BOOL | 1201.00 | Door output |
| charging_relay | BOOL | 1201.01 | Charging contactor output |

3. Draw these four rungs in Section1. Leave the END section as it is.

```
Rung 0: open the door on a request, keep it open until the close timer ends
 bay_door_open    T0001
 --| |------------|/|----+--------------------( bay_door_open )
 dock_request            |
 --| |-------------------+

Rung 1: door travel time, 3 s
 bay_door_open
 --| |----------------------------------------[ TIM 0000 #30 ]

Rung 2: charge only when requested, door fully open and AGV in the bay
 dock_request   T0000   agv_arrived
 --| |----------| |------| |------------------( charging_relay )

Rung 3: close the door 3 s after charging ends and the AGV has left
 bay_door_open  dock_request  agv_arrived
 --| |-----------|/|----------|/|-------------[ TIM 0001 #30 ]
```

The same program as mnemonics, to check against View → Mnemonics:

```
LD      1201.00
ANDNOT  T0001
OR      1200.00
OUT     1201.00
LD      1201.00
TIM     0000 #30
LD      1200.00
AND     T0000
AND     1200.01
OUT     1201.01
LD      1201.00
ANDNOT  1200.00
ANDNOT  1200.01
TIM     0001 #30
```

4. In the project tree, open **Settings** (PLC Setup) → **Host Link Port**. It should be the standard setting: Host Link, 9600 baud, 7 data bits, 2 stop bits, even parity, unit number 0.
5. Program → Compile. Fix any errors, then save.

## Step 3: Start CX-Simulator with the COM port

Start CX-Simulator **from the Windows Start menu**, before you go online in CX-Programmer. If CX-Programmer starts the simulator itself, serial communications do not work (Omron manual W366, sections 3-1 and 5-1).

1. In **Select PLC**, choose **Create a new PLC** and pick an empty folder.
2. CPU type: **CJ1M-CPU11**, the same as in CX-Programmer.
3. Units: add nothing. Network settings: leave the defaults (network 1, node 10).
4. Serial settings: select the CPU's **RS-232C port** and press Edit. Set Communications Settings to **Actual communications** and the COM port name to **COM3**. No extra serial unit is needed.
5. Finish. The Work CX-Simulator, Debug Console and Status windows open.

To change the port later: System Status window → Settings → Serial comms. settings, then double-click the port at unit address 00H (the CPU's RS-232C port).

## Step 4: Load the program

1. With CX-Simulator already running, choose Simulation → **Simulator Online Connection** in CX-Programmer (called **Work Online Simulator** in some versions). It joins the simulator you started. Transfer the program and settings. If it opens a second simulator instead, close that one: click **Connect** in the Work CX-Simulator window, set CX-Programmer's network type and address as it shows, then use PLC → Work Online and transfer the program.
2. Set the PLC to **MONITOR** mode: PLC → Operating Mode → Monitor. In RUN mode the bridge cannot write the dock request.

**Test the ladder first, without the bridge.** Right-click a contact → Set → On/Off:

| Do this | You should see |
|---|---|
| dock_request On | bay_door_open turns on, T0000 counts 3 s |
| agv_arrived On | charging_relay turns on after the 3 s |
| dock_request Off | charging_relay turns off, the door stays open |
| agv_arrived Off | The door closes after 3 s |

## Step 5: Run the bridge

In Command Prompt, in this folder (`pyserial` and `paho-mqtt` are already installed from the Arduino station):

```
python plc_bridge.py --port COM4
```

In a second Command Prompt:

```
python dock_request.py 1
```

The door contact turns on in CX-Programmer. Switch agv_arrived On and the relay follows. Then run `python dock_request.py 0` and switch agv_arrived Off. The bridge prints a "Published" line for every change, and every 60 s if nothing changes (`HEARTBEAT_S` in `plc_bridge.py`, which `plc_ui.py` also uses).

Without CX-Simulator, `python plc_bridge.py --fake` behaves like the PLC, so Node-RED can be tested at any time.

**Window version (optional):** `pip install PyQt6`, then `python plc_ui.py` in this folder. Type the Python end of your COM pair (COM4 in this guide, COM7 on Megat's laptop) and press Connect. It does the bridge's job and shows the request, door and relay, so close `plc_bridge.py` first.

## Step 6: Screenshots for the report

- **PLC program**: CX-Programmer online in MONITOR mode, with the door and relay rungs energised.
  Caption: *Charging bay PLC program running in CX-Simulator: dock_request opens the bay door, and the charging relay engages after the AGV arrives.*
- **PLC bridge**: Command Prompt showing "Wrote" and "Published" lines with timestamps, with CX-Programmer beside it if it fits.
  Caption: *PLC bridge writing dock_request to the PLC over Host Link and publishing bay_door_open and charging_relay to uniklmfi/mb-a/plc-bay-01/data.*

## Troubleshooting

| Problem | Fix |
|---|---|
| "no answer from the PLC" | Check the simulator uses COM3 with Actual Communications, the bridge uses COM4, and CX-Simulator was started from the Start menu. Check the Host Link settings in step 2. |
| "end code 01" | The PLC is in RUN mode. Switch to MONITOR. |
| "could not open port" | Another program has COM4 open, or the pair does not exist. |
| Relay does not turn on | agv_arrived (1200.01) is Off, or the door timer has not finished. |
| Door does not close | agv_arrived is still On. |
| dock_request.py prints "Client is not connected" before "Sent" | Some paho-mqtt versions print this. Ignore it if the bridge shows "Wrote". |
| Cannot connect to broker | Check that both laptops share the same Wi-Fi. If the broker address changes, pass `--broker NEW_IP` to both `plc_bridge.py` and `dock_request.py`. |

The team's Mosquitto broker accepts anonymous clients. Anyone who can reach it can send a dock request to the simulated bay.
