# Stations guide: Arduino AGV station in Proteus + Python MQTT bridge

Goal for the Week 9 report (section 3.1): the Arduino station runs in Proteus and sends JSON over a virtual serial port, and the Python bridge publishes it to the team's Mosquitto broker. Files in this folder:

- `agv_station/agv_station.ino`: Arduino sketch (AGV-01)
- `bridge.py`: serial-to-MQTT bridge (adds v, station_id, ts; contract 1)

Data path: Arduino in Proteus → COMPIM (COM1) → virtual cable → COM2 → bridge.py → 192.168.0.100:1883 → topic `uniklmfi/mb-a/arduino-agv-01/data`

## Step 1: Install what you need (Windows laptop)

1. Arduino IDE (to compile the sketch to a .hex file).
2. Proteus 8 Professional (you already use it).
3. A virtual COM pair: **com0com** (free) or **VSPE** (Virtual Serial Port Emulator, free 32/64-bit).
4. Python 3, then in Command Prompt: `pip install pyserial paho-mqtt`

## Step 2: Make the virtual COM pair

- **com0com**: open "Setup for com0com", it makes a pair such as CNCA0 ↔ CNCB0. Rename them to **COM1** and **COM2** (or any two free numbers), tick "use Ports class", click Apply.
- **VSPE**: Device → Create → choose **Pair**, set COM1 and COM2, Finish. Keep VSPE open while you work.

Check Device Manager → Ports: both COM1 and COM2 should be listed. Proteus will use COM1, the bridge COM2. Whatever goes into one comes out of the other.

## Step 3: Compile the sketch to a .hex

1. Open `agv_station.ino` in the Arduino IDE. Board: **Arduino Uno**.
2. Sketch → **Export Compiled Binary**. It writes `agv_station.ino.hex` (and a `...with_bootloader.hex`) in the sketch folder. Use the one **without** bootloader.

## Step 4: Build the circuit in Proteus

Pick these parts (press P in the schematic):

| Part | Search for | Connect |
|---|---|---|
| Arduino Uno | `ARDUINO UNO` (if your Proteus has no Arduino library, use `ATMEGA328P` with clock 16 MHz) | – |
| Potentiometer 1 (SoC) | `POT-HG` | ends to +5V and GND, wiper to **A0** |
| Potentiometer 2 (obstacle distance) | `POT-HG` | ends to +5V and GND, wiper to **A1** |
| Red LED (low battery) + 220 Ω resistor | `LED-RED`, `RES` | **D13** → resistor → LED → GND |
| Yellow LED (obstacle) + 220 Ω resistor | `LED-YELLOW`, `RES` | **D12** → resistor → LED → GND |
| COMPIM | `COMPIM` | Arduino **TX (D1) → COMPIM TXD**, Arduino **RX (D0) → COMPIM RXD** |
| Virtual Terminal (optional, to see the JSON) | Instruments → `VIRTUAL TERMINAL` | its **RXD** to Arduino **TX (D1)** |

Note: the COMPIM wiring looks backwards (TX to TXD) but that is how COMPIM is labelled in Proteus. If no data arrives, swap TXD and RXD.

Set properties (double-click each part):

- Arduino: **Program File** = the .hex from step 3. Clock 16 MHz.
- COMPIM: Physical Port **COM1**, Physical Baud Rate **9600**, Virtual Baud Rate **9600**, Data bits 8, Parity NONE, Stop bits 1.
- Virtual Terminal: Baud 9600.

Click Play. Every second the Virtual Terminal shows a line like:
`{"agv_id":"AGV-01","battery_soc":45,"obstacle_dist_mm":1200}`
Turn POT 1 down below 20% and the red LED lights; turn POT 2 below 500 mm and the yellow LED lights.

## Step 5: Run the bridge

With Proteus still running, open Command Prompt in this folder:

```
python bridge.py --port COM2
```

You should see:

```
Connected to 192.168.0.100:1883, publishing to uniklmfi/mb-a/arduino-agv-01/data
Listening on COM2 at 9600 baud
Published 2026-12-18T09:39:03Z uniklmfi/mb-a/arduino-agv-01/data {"v": 1, "station_id": "arduino-agv-01", "agv_id": "AGV-01", "ts": "...", "battery_soc": 45, "obstacle_dist_mm": 1200} (first reading, 0 skipped)
```

The Arduino still sends a line every second, but the bridge publishes only when something matters, so the database does not fill up:

| Published when | Setting at the top of `bridge.py` |
|---|---|
| Battery crosses 20% or 15% | `SOC_LIMITS` |
| Obstacle is closer than 500 mm (every reading), and when it goes away | `OBSTACLE_MM` |
| Battery moved 5% or more since the last message | `SOC_STEP` |
| Distance moved 500 mm or more since the last message | `DIST_STEP_MM` |
| Nothing was sent for 5 s (keep it at 5: Node-RED ignores readings older than 10 s) | `HEARTBEAT_S` |

Stop with Ctrl+C. If you get "could not open port", another program has COM2 open, or the pair is not made yet.

To check delivery, run this in Windows PowerShell from the Mosquitto installation folder on the broker laptop. Look for AGV-01 readings at least every 5 seconds.

```powershell
.\mosquitto_sub.exe -h 192.168.0.100 -p 1883 -t "uniklmfi/mb-a/arduino-agv-01/data" -v
```

Testing without Proteus (stand-in from report 2.6): `python bridge.py --fake` sends fake AGV-01 readings to the same topic, so Ahmad Fauzan can test Node-RED any time.

## Step 6: Screenshots for the report

- **Figure 2**: the whole Proteus window while the simulation is running: the Arduino, both pots, LEDs, COMPIM and the Virtual Terminal showing JSON lines. Ideally with the SoC pot low so the red LED is on.
  Caption: *Figure 2: AGV-01 Arduino station running in Proteus, sending JSON lines over COMPIM (COM1, 9600 baud).*
- **Figure 3**: the Command Prompt running `bridge.py`, showing several "Published" lines with timestamps. Put the Proteus window beside it if you can, so both are in one shot.
  Caption: *Figure 3: Python bridge reading COM2 and publishing contract 1 messages to uniklmfi/mb-a/arduino-agv-01/data on Mosquitto, with UTC timestamps.*
- Optional Figure 3b: `mosquitto_sub` receiving the AGV-01 messages.

## The dispatcher station (dispatcher.py)

The dispatcher is the station that knows where each AGV is and what it is doing. It is only a Python program, with no Proteus or PLC. It simulates all 11 AGVs on the 50 x 30 warehouse grid and sends one message per AGV to `uniklmfi/mb-a/dispatcher-1/data`.

Keep `dispatcher.py` in the same folder as `bridge.py`. Open one Command Prompt for each program:

```
python bridge.py --port COM2        (AGV-01 from Proteus)
python fleet_sim.py                 (AGV-02 to AGV-11, add --bays for their charging bays)
python dispatcher.py                (position and task of all 11)
```

You should see one line for each task change, for example:

```
2026-12-22T05:23:21Z AGV-02 Charging at x 8.0, y 1.0
2026-12-22T05:25:15Z AGV-02 Lifting at x 19.0, y 19.0
```

A working AGV repeats Idle, Driving, Lifting, Transport, Lifting. The dispatcher also listens to the other stations, so that its data agrees with theirs:

| What the other stations say | What the dispatcher does |
|---|---|
| Battery below 20%, or a dock request at the bay | AGV drives to its bay, then waits there as Idle |
| Bay relay is on. If that bay sends nothing: the battery is going up | AGV is Charging, at its bay |
| Obstacle closer than 500 mm | AGV stands still |
| No messages from the AGV for 15 s | AGV stays where it is, Idle |

- It sends when a task changes, and otherwise every 5 s per AGV (`HEARTBEAT_S`). Do not raise it: contract 1 says 5 s, and Node-RED skips data older than 10 s. This does not add database rows, because Node-RED merges it with the AGV data.
- Bay NN belongs to AGV-NN and stands at x = 4 x NN, y = 1. The bay, shelf and packing positions are made up. Change them at the top of the file.
- It does not send dock requests. That is the job of Node-RED.
- AGVs can pass through each other. The dispatcher does not plan around collisions.
- To test it alone: `python dispatcher.py --fake`. This uses made-up batteries, so stop `bridge.py` and `fleet_sim.py` first.

`station_monitor.py` shows the task and position of every AGV in the "All 11 AGVs" table.

## Troubleshooting

| Problem | Fix |
|---|---|
| Virtual Terminal is blank | Program File not set, or wrong .hex (use the one without bootloader). Check clock 16 MHz. |
| Terminal shows garbage | Baud rates differ. Set all to 9600. |
| Bridge shows nothing | Swap COMPIM TXD/RXD; check COMPIM is COM1 and bridge is COM2; Proteus must be playing. |
| Bridge is quiet for a few seconds | Normal: nothing changed. Turn a pot to see a message. |
| "Skipped (not JSON)" once at start | Normal: the first line can be cut off. |
| Dispatcher shows an AGV as Idle all the time | It gets no battery data for that AGV. Start `bridge.py` (AGV-01) or `fleet_sim.py` (the others). |
| Cannot connect to broker | Check that both laptops share the same Wi-Fi and that `BROKER` in `bridge.py` matches the Mosquitto laptop's Wi-Fi IPv4 address. |
