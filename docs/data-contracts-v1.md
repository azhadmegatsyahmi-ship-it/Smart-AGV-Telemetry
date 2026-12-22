# Smart AGV data contracts v1

Dec 15, 2026 @Megat Syahmi Azhad

## Purpose and owners

The group agrees on two contracts before building: the MQTT message the stations send (Contract 1), and how each message field lands in PostgreSQL (Contract 2). Field names follow the Week 4 data dictionary, so the Week 5 tables and queries need no change. Items marked **(guess)** are first proposals for the group to confirm.

| Role | Owns | Reads | Owner (from the Week 9 report) |
| --- | --- | --- | --- |
| Stations | Arduino AGV (Proteus), Python dispatcher and charging bay PLC payloads | Contract 1 | Megat Syahmi Azhad |
| Transfer | Node-RED flow: subscribe, merge, validate, INSERT | Contracts 1 and 2 | Ahmad Fauzan (Node-RED), Aqil Adib (MQTT broker) |
| Database | Supabase tables and constraints (Contract 2) | Contract 2 | Iman Haikal |
| Analytics | Excel and Power BI on the stored data | Contract 2 | All four members |

Data path: Arduino and dispatcher → MQTT (Mosquitto) → Node-RED → Supabase → Excel / Power BI. The Omron PLC also talks to Node-RED over MQTT, as in Week 3, so its messages are part of these contracts.

## Block diagram

<img width="1344" height="1094" alt="image" src="https://github.com/user-attachments/assets/ec502f33-9f35-4ccc-aa3e-f002e19a02da" />

*This picture predates the 22 Dec 2026 update, so it may still show the old `fsb3204/ima-a` topics and no MQTT link to the PLC. The text and tables in this file are current.*

The Arduino and the dispatcher publish over MQTT through Mosquitto to Node-RED. Node-RED exchanges door and relay states with the PLC, inserts rows into Supabase, and feeds the live dashboard. Excel and Power BI read from Supabase. The link between Node-RED and the PLC also runs over MQTT, through the broker.

## Deployment diagram

<img width="1344" height="1568" alt="image" src="https://github.com/user-attachments/assets/b668dc8f-b342-4696-95ed-54dcd58a3780" />

*This picture predates the 22 Dec 2026 update, so it may still show the old `fsb3204/ima-a` topics and no MQTT link to the PLC. The text and tables in this file are current.*

The Arduino simulation, dispatcher, broker, Node-RED, CX-Simulator and the dashboard browser run together on one laptop **(guess)**. Only the database is hosted, on Supabase. Analysts connect to it from their own PCs **(guess)**.

## Contract 1: the MQTT message (v1)

Every message goes to `uniklmfi/mb-a/<station_id>/data` as one JSON object with `v: 1`. The `uniklmfi/mb-a` prefix is the group code used in the Week 9 report. Topics use lowercase. Each AGV's Arduino is its own station, and one dispatcher publishes for all AGVs. The one exception is the command to a PLC, which Node-RED sends to `uniklmfi/mb-a/<station_id>/cmd`.

| Station | station\_id | Topic | Publishes when | QoS |
| --- | --- | --- | --- | --- |
| Arduino on AGV-01 | `arduino-agv-01` | `uniklmfi/mb-a/arduino-agv-01/data` | On change, and at least every 5 s | 0 |
| AGV-02 … AGV-11, simulated by fleet\_sim.py | `arduino-agv-02` … | same pattern | Same rule | 0 |
| Python dispatcher | `dispatcher-1` | `uniklmfi/mb-a/dispatcher-1/data` | Every 5 s, one message per AGV **(guess)** | 0 |
| Charging bay PLC (CX-Simulator) | `plc-bay-01` | `uniklmfi/mb-a/plc-bay-01/data` | On change, and at least every 60 s | 1 |
| Charging bays 02 … 11, simulated by fleet\_sim.py --bays | `plc-bay-02` … | same pattern | Same rule | 1 |

An AGV station reads its sensors every 1 s but publishes only when something matters: the first reading, the battery crossing 20% or 15%, the battery moving 5% or more, the distance moving 500 mm or more, every reading while an obstacle is under 500 mm, and the first reading after it clears. If nothing was sent for 5 s, it sends the current reading anyway (the heartbeat).

Both Node-RED rules still work with this:

- **Obstacle rule** (under 500 mm for more than 5 s): every reading under 500 mm is sent, so Node-RED can still time the whole obstacle.
- **10 s merge rule**: the heartbeat keeps the latest reading only about 5 s old. If a message is lost (QoS 0), one merge may be skipped.

### Arduino payload

```json
{ "v": 1, "station_id": "arduino-agv-01", "agv_id": "AGV-01",
  "ts": "2026-12-14T08:15:02Z",
  "battery_soc": 45, "obstacle_dist_mm": 1200 }
```

### Dispatcher payload

```json
{ "v": 1, "station_id": "dispatcher-1", "agv_id": "AGV-01",
  "ts": "2026-12-14T08:15:00Z",
  "pos_x": 12.0, "pos_y": 8.0, "task_status": "Transport" }
```

### PLC payload

```json
{ "v": 1, "station_id": "plc-bay-01",
  "ts": "2026-12-22T01:52:29Z",
  "dock_request": 1, "bay_door_open": 1, "charging_relay": 1 }
```

This is a real message from 22 Dec 2026, sent when charging started. It has no `agv_id`, because the PLC does not know which AGV is in the bay. Node-RED knows, because it assigned the bay. PLC messages use QoS 1, because a lost relay change would be a lost charging time.

### Command to the PLC

```json
{ "v": 1, "dock_request": 1 }
```

Node-RED sends this to `uniklmfi/mb-a/plc-bay-01/cmd` with QoS 1: `1` when an AGV needs the bay, `0` when charging is finished. It needs no `station_id` or `ts`. The PLC bridge skips a command with a different `v` or a value other than 0 or 1.

### Field rules

| Field | JSON type | Rule | Sent by |
| --- | --- | --- | --- |
| `v` | integer | Contract version, `1` for now | All |
| `station_id` | string | Must match the topic segment | All stations |
| `agv_id` | string | `AGV-NN`, must exist in `dim_agv` | Arduino, dispatcher |
| `ts` | string | ISO 8601 in UTC with `Z`, time the reading was taken | All stations |
| `battery_soc` | integer | 0 to 100, in % | Arduino |
| `obstacle_dist_mm` | integer | 0 or more, in mm | Arduino |
| `pos_x` | number | 0 to 50, warehouse grid | Dispatcher |
| `pos_y` | number | 0 to 30, warehouse grid | Dispatcher |
| `task_status` | string | One of `Idle`, `Driving`, `Transport`, `Lifting`, `Charging` | Dispatcher |
| `dock_request` | integer | 0 or 1, 1 = bay requested | PLC, and Node-RED in the command |
| `bay_door_open` | integer | 0 or 1, 1 = open | PLC |
| `charging_relay` | integer | 0 or 1, 1 = charging | PLC |

A message must carry every field listed for its sender. A PLC message is therefore complete without agv\_id, battery\_soc or a position. Node-RED drops a message with a different `v`, a missing field or a value outside its range, and shows it in the debug log instead of inserting it.

## Contract 2: message fields to database columns (v1)

Node-RED merges the latest Arduino and dispatcher message for each AGV into one `fact_telemetry` row, as Week 4 designed. It inserts one row per AGV every 60 s, the same rate as the Week 5 data **(guess)**. The tables and types are the Week 5 Supabase schema, unchanged.

### fact\_telemetry

| Message field | Column | Type | Note |
| --- | --- | --- | --- |
| (none) | `log_id` | bigint identity | Made by the database |
| (Node-RED merge time) | `recorded_at` | timestamptz | Shared timestamp stamped by Node-RED (Week 4) |
| `agv_id` | `agv_id` | text, FK → `dim_agv` | Both messages must carry the same value |
| `battery_soc` | `battery_soc` | smallint, 0–100 | From the Arduino |
| `obstacle_dist_mm` | `obstacle_dist_mm` | integer, ≥ 0 | From the Arduino |
| `pos_x` | `pos_x` | numeric(8,2) | From the dispatcher |
| `pos_y` | `pos_y` | numeric(8,2) | From the dispatcher |
| `task_status` | `task_status` | text, 5 allowed values | From the dispatcher |
| `ts` | not stored | (none) | Node-RED skips a merge if either message is older than 10 s **(guess)**. The 5 s heartbeat keeps Arduino readings inside this limit |
| `v`, `station_id` | not stored | (none) | Checked by Node-RED, then dropped |

### Rows Node-RED creates from events

These two tables are not filled from one message. Node-RED writes them when its rules fire.

| Table | When Node-RED writes | Where each column comes from |
| --- | --- | --- |
| `fact_obstacle_events` | Arduino `obstacle_dist_mm` stays under 500 for more than 5 s | At 5 s, Node-RED inserts a telemetry row at once and keeps its `log_id` as `telemetry_log_id`. When a reading is 500 or more again it inserts the event: `agv_id`, `event_time` = time of the first reading under 500, `duration_seconds` = total time below 500 mm **(guess)** |
| `fact_charging_events` | Arduino `battery_soc` drops below 20% | INSERT at the dock request: `agv_id`, `dock_id` (the bay Node-RED assigns), `dock_request_time` = now, `soc_at_dock_request` = `battery_soc`. UPDATE when the PLC's `charging_relay` turns 1 (`charge_start_time`) and when it turns back to 0 (`charge_end_time`, `soc_at_charge_end`) |

### PLC message to fact\_charging\_events

The PLC message is not part of the `fact_telemetry` merge, so the 10 s limit does not apply to it. Only a change in a value matters. A repeated message, such as the 60 s heartbeat, writes nothing.

| PLC message | Column | Note |
| --- | --- | --- |
| `station_id` | `dock_id` | `plc-bay-01` is `DOCK-01`, and so on **(guess)** |
| `dock_request` turns 1 | not stored | Confirms the PLC got the request. `dock_request_time` is when Node-RED sent it |
| `charging_relay` turns 1 | `charge_start_time` | The `ts` of that message **(guess)** |
| `charging_relay` turns 0 | `charge_end_time` | The `ts` of that message **(guess)**. `soc_at_charge_end` is the AGV’s latest `battery_soc` |
| `bay_door_open` | not stored | Shown on the dashboard only, as in Week 4 |

The row to update is the one for that `dock_id` that has no `charge_end_time` yet **(guess)**.

## Change rule

Nobody changes a contract alone. To change one:

1. Write the change on the wiki: what changes, why, and which roles it affects.
2. The group agrees, including the owner of each affected role.
3. Raise the version number: `v` in the payload for Contract 1, and the contract title (v1 → v2) for both.
4. Everyone updates the same day: Stations, the Node-RED flow, the Supabase schema change log and the analytics queries.

A new version is needed for any added, renamed or removed field, a type or unit change, a new topic, or a new allowed `task_status` value.

| Date | Contract | Version | Change | Agreed by |
| --- | --- | --- | --- | --- |
| 2026-12-15 | 1 and 2 | v1 | First version, drafted from the Week 3 to 5 reports | To agree |
| 2026-12-22 | 1 and 2 | v1 **(guess)** | Draft corrected before sign-off: topic prefix is now uniklmfi/mb-a, AGV stations publish on change with a 5 s heartbeat, PLC data and command topics added and mapped to fact\_charging\_events. No table or column changed. | To agree |

## Open questions for the group

- [ ] Are on change with a 5 s heartbeat (AGV stations), 5 s (dispatcher) and 60 s (database) the agreed rates? Week 3 used 5 s, 1 s and 10 s. Week 5 used 60 s.
- [ ] Is `ts` in UTC (`Z`) fine? The Week 5 CSVs use +08:00. PostgreSQL stores both the same way.
- [ ] Should the source `ts` be stored too, as well as the Node-RED `recorded_at`? Doing that means adding a column in v2.
- [ ] Can the PLC topics stay in v1? v1 is not signed off in the table above, and all the station scripts send `v: 1`. If the group already counts v1 as agreed, the change rule makes this v2, and the stations and Node-RED must change `v` on the same day.
- [ ] Is `plc-bay-NN` always `DOCK-NN`, and does AGV-NN always use bay NN? `fleet_sim.py` assumes the second one.
- [ ] At what `battery_soc` does Node-RED send `dock_request` 0 to end charging? 95% is a guess, from the Week 4 example.
- [ ] Is Node-RED fine with receiving the PLC on `uniklmfi/mb-a/plc-bay-01/data` and sending dock requests to `uniklmfi/mb-a/plc-bay-01/cmd`?
