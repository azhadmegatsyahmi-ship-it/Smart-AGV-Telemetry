# How the data flows, from station to database

This explains the group's [data contracts](data-contracts-v1.md) in plain words. It matches the 22 Dec 2026 update of the contracts. Items marked **(guess)** still need the group to agree. Node-RED is not built yet, so its parts describe what the contracts ask for.

## The short version

```
Station  →  MQTT message  →  Node-RED checks and merges  →  database table
```

1. A **station** (an AGV, the dispatcher or a charging bay) measures something.
2. It sends a small text **message** to the MQTT broker.
3. **Node-RED** receives it, checks it, and combines it with other messages.
4. Node-RED writes **rows** into the database.

There are two contracts because there are two hand-overs:

- **Contract 1** says what a message looks like (steps 1 and 2).
- **Contract 2** says which database column each field goes to (steps 3 and 4).

The main thing to remember: **one message is not one row.** Node-RED decides when to write a row.

## Step 1: The stations

Every topic starts with the group code `uniklmfi/mb-a`.

| Station | Program | Sends to | What it knows | When it sends |
|---|---|---|---|---|
| AGV-01 (Arduino in Proteus) | `bridge.py` | `.../arduino-agv-01/data` | Battery, obstacle distance | On change, and at least every 5 s |
| AGV-02 to AGV-11 (simulated) | `fleet_sim.py` | `.../arduino-agv-02/data` to `-11` | Same | Same |
| Dispatcher | `dispatcher.py` | `.../dispatcher-1/data` | Position and task of every AGV | Every 5 s per AGV **(guess)**, and at once when the task changes |
| Charging bay 01 (PLC in CX-Simulator) | `plc_bridge.py` or `plc_ui.py` | `.../plc-bay-01/data` | Dock request, door, charging relay | On change, and at least every 60 s |
| Charging bays 02 to 11 (simulated) | `fleet_sim.py --bays` | `.../plc-bay-02/data` to `-11` | Same | Same |

"On change" for an AGV means the battery crossed 20% or 15%, the battery moved 5% or more, the distance moved 500 mm or more, or an obstacle is closer than 500 mm. While an obstacle is that close, every reading is sent. The regular "nothing changed" message is called the **heartbeat**.

## Step 2: The messages

**AGV message** (real, 18 Dec 2026):

```json
{ "v": 1, "station_id": "arduino-agv-01", "agv_id": "AGV-01", "ts": "2026-12-18T10:14:01Z",
  "battery_soc": 46, "obstacle_dist_mm": 1681 }
```

**Dispatcher message** (made-up example):

```json
{ "v": 1, "station_id": "dispatcher-1", "agv_id": "AGV-01", "ts": "2026-12-18T10:14:00Z",
  "pos_x": 12.0, "pos_y": 8.0, "task_status": "Transport" }
```

**PLC message** (real, 22 Dec 2026, the moment charging started):

```json
{ "v": 1, "station_id": "plc-bay-01", "ts": "2026-12-22T01:52:29Z",
  "dock_request": 1, "bay_door_open": 1, "charging_relay": 1 }
```

The times end in `Z`, which means UTC. Malaysian time is 8 hours ahead, so this PLC message was sent at 09:52:29.

## Step 3: Node-RED checks and merges

**Check.** Node-RED drops a message if `v` is not 1, a field is missing, or a value is out of range (for example, battery 120%).

**Merge.** The AGV knows its battery but not its position. The dispatcher knows the position but not the battery. Node-RED keeps the latest message from each and joins them using `agv_id`:

```
AGV message         battery 46, distance 1681   ┐
                                                ├→  one fact_telemetry row for AGV-01
Dispatcher message  x 12, y 8, Transport        ┘
```

Node-RED does this once every 60 s per AGV **(guess)**, no matter how many messages came in. That gives 11 rows a minute for 11 AGVs, plus one extra row for each obstacle event. If either message is older than 10 s, it skips that row **(guess)**. The 5 s heartbeat is there so that the AGV message is fresh enough.

PLC messages are **not** part of this merge. They only matter for charging, explained below.

## Step 4: Which field goes where

### Table `fact_telemetry` (the regular rows)

| Message field | Sent by | Column | What happens |
|---|---|---|---|
| none | database | `log_id` | The database numbers the row |
| none | Node-RED | `recorded_at` | The time Node-RED merged the messages |
| `agv_id` | AGV and dispatcher | `agv_id` | Used to join the two messages. Must exist in `dim_agv` |
| `battery_soc` | AGV | `battery_soc` | Copied, 0 to 100 |
| `obstacle_dist_mm` | AGV | `obstacle_dist_mm` | Copied, 0 or more |
| `pos_x`, `pos_y` | Dispatcher | `pos_x`, `pos_y` | Copied |
| `task_status` | Dispatcher | `task_status` | Copied: Idle, Driving, Transport, Lifting or Charging |
| `ts` | all stations | not stored here | Used to skip old readings |
| `v`, `station_id` | all stations | not stored | Checked, then dropped |

With the two messages above, the row is:

| log_id | recorded_at | agv_id | battery_soc | obstacle_dist_mm | pos_x | pos_y | task_status |
|---|---|---|---|---|---|---|---|
| 501 (example) | 2026-12-18 10:14:02 UTC (example) | AGV-01 | 46 | 1681 | 12.00 | 8.00 | Transport |

### PLC fields

| PLC field | Where it goes |
|---|---|
| `station_id` | Tells which bay: `plc-bay-01` is `DOCK-01` **(guess)** |
| `dock_request` | Not stored. It confirms the PLC got the request |
| `bay_door_open` | Not stored. Shown on the dashboard only |
| `charging_relay` | Not stored as 0 or 1. The moment it changes gives the charging start or end time |

## The two tables filled from events

These are never copied from a single message. Node-RED watches the messages and writes a row when something **happens**.

### `fact_obstacle_events`: something blocked the AGV

Rule: the distance stays under 500 mm for **more than 5 s**.

Made-up example:

| Time | Distance | What Node-RED does |
|---|---|---|
| 10:20:00 | 1700 mm | Nothing |
| 10:20:01 | 320 mm | Starts timing |
| 10:20:02 to 10:20:06 | about 300 mm | Keeps timing. When 5 s is reached, saves an extra `fact_telemetry` row and remembers its `log_id` |
| 10:20:07, 10:20:08 | about 300 mm | Still timing |
| 10:20:09 | 1650 mm | The obstacle is gone after 8 s, so it writes the event row |

| Column | Value | Where it comes from |
|---|---|---|
| `event_id` | 1 | Database |
| `telemetry_log_id` | 502 | The extra telemetry row. It gives the position for the heatmap |
| `agv_id` | AGV-01 | AGV message |
| `event_time` | 10:20:01 | First reading under 500 mm **(guess)** |
| `duration_seconds` | 8 | Total time under 500 mm **(guess)** |

An obstacle that clears after 3 s gives no row. This is why the station sends every reading while something is close: with only 5 s heartbeats, Node-RED could not time it properly.

### `fact_charging_events`: one full charge

One charge is **one row**, written once and then updated twice. The times below are from the real PLC run on 22 Dec 2026. The AGV and battery values are made up, because that test was started by hand and not by a low battery.

| Time (UTC) | What happens | What Node-RED does to the row |
|---|---|---|
| 01:51:54 | Battery drops below 20%. Node-RED sends `{"v": 1, "dock_request": 1}` to `.../plc-bay-01/cmd` | **Creates** the row: `agv_id`, `dock_id`, `dock_request_time`, `soc_at_dock_request` |
| 01:51:57 | PLC message: `dock_request` 1, `bay_door_open` 1 | Nothing. The door is open and the AGV is on its way |
| 01:52:29 | PLC message: `charging_relay` goes 0 → 1 | **Updates** `charge_start_time` |
| 01:53:12 | Battery is full enough (95%, **guess**). Node-RED sends `dock_request` 0 | Nothing yet |
| 01:53:15 | PLC message: `charging_relay` goes 1 → 0 | **Updates** `charge_end_time` and `soc_at_charge_end` |
| 01:53:44 | PLC message: `bay_door_open` 0 | Nothing. The AGV has left and the door is closed |

The finished row:

| charge_id | agv_id | dock_id | dock_request_time | charge_start_time | charge_end_time | soc_at_dock_request | soc_at_charge_end |
|---|---|---|---|---|---|---|---|
| 1 | AGV-01 | DOCK-01 | 01:51:54 | 01:52:29 | 01:53:15 | 19 | 95 |

So the real PLC message in step 2 becomes just one value here: `charge_start_time` = 01:52:29.

Two details:

- **The PLC message has no `agv_id`.** The PLC does not know which AGV is in the bay. Node-RED knows because it chose the bay, so it updates the row for that bay that has no end time yet **(guess)**.
- **Only changes count.** The PLC repeats `charging_relay: 1` every 60 s while charging. Node-RED ignores the repeats, or the start time would keep moving.

This table gives the group's KPI: the percentage of charges where `soc_at_dock_request` is below 15% (target 0%).

## Quick answers

- **Why are there more messages than rows?** Messages keep Node-RED up to date. Rows are only what is worth keeping.
- **Why is the PLC not in `fact_telemetry`?** That table describes an AGV. The bay's story is in `fact_charging_events`.
- **What are `dim_agv` and `dim_dock`?** Fixed lists of the 11 AGVs and 11 bays. No message fills them.
