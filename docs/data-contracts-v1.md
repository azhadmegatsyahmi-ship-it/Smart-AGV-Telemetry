# Smart AGV data contracts v1

Dec 15, 2026 @Megat Syahmi Azhad

## Purpose and owners

The group agrees on two contracts before building: the MQTT message the stations send (Contract 1), and how each message field lands in PostgreSQL (Contract 2). Field names follow the Week 4 data dictionary, so the Week 5 tables and queries need no change. Items marked **(guess)** are first proposals for the group to confirm.

| Role | Owns | Reads | Suggested owner (guess, from the Week 5 log) |
| --- | --- | --- | --- |
| Stations | Arduino AGV (Proteus) and Python dispatcher payloads | Contract 1 | To agree |
| Transfer | Node-RED flow: subscribe, merge, validate, INSERT | Contracts 1 and 2 | To agree |
| Database | Supabase tables and constraints (Contract 2) | Contract 2 | Iman Haikal (did the ERD and schema) |
| Analytics | Excel and Power BI on the stored data | Contract 2 | Ahmad Fauzan and Aqil Adib |

Data path: Arduino and dispatcher → MQTT (Mosquitto) → Node-RED → Supabase → Excel / Power BI. Node-RED talks to the Omron PLC directly, as in Week 3, so the PLC is outside these two contracts.

## Block diagram

<img width="1344" height="1094" alt="image" src="https://github.com/user-attachments/assets/ec502f33-9f35-4ccc-aa3e-f002e19a02da" />


The Arduino and the dispatcher publish over MQTT through Mosquitto to Node-RED. Node-RED exchanges door and relay states with the PLC, inserts rows into Supabase, and feeds the live dashboard. Excel and Power BI read from Supabase. The reports do not define how Node-RED talks to the PLC.

## Deployment diagram

<img width="1344" height="1568" alt="image" src="https://github.com/user-attachments/assets/b668dc8f-b342-4696-95ed-54dcd58a3780" />


The Arduino simulation, dispatcher, broker, Node-RED, CX-Simulator and the dashboard browser run together on one laptop **(guess)**. Only the database is hosted, on Supabase. Analysts connect to it from their own PCs **(guess)**.

## Contract 1: the MQTT message (v1)

Every message goes to `fsb3204/ima-a/<station_id>/data` as one JSON object with `v: 1`. The `fsb3204/ima-a` prefix is copied from the lecture slide **(guess: confirm your group code)**. Topics use lowercase. Each AGV's Arduino is its own station, and one dispatcher publishes for all AGVs.

| Station | station\_id | Topic | Publishes every (guess) | QoS |
| --- | --- | --- | --- | --- |
| Arduino on AGV-01 | `arduino-agv-01` | `fsb3204/ima-a/arduino-agv-01/data` | 1 s | 0 |
| Arduino on AGV-02 … AGV-11 | `arduino-agv-02` … | same pattern | 1 s | 0 |
| Python dispatcher | `dispatcher-1` | `fsb3204/ima-a/dispatcher-1/data` | 5 s, one message per AGV | 0 |

The Arduino sends every 1 s because the obstacle rule (under 500 mm for more than 5 s) cannot be detected from slower readings. This matches Week 3.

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

### Field rules

| Field | JSON type | Rule | Sent by |
| --- | --- | --- | --- |
| `v` | integer | Contract version, `1` for now | Both |
| `station_id` | string | Must match the topic segment | Both |
| `agv_id` | string | `AGV-NN`, must exist in `dim_agv` | Both |
| `ts` | string | ISO 8601 in UTC with `Z`, time the reading was taken | Both |
| `battery_soc` | integer | 0 to 100, in % | Arduino |
| `obstacle_dist_mm` | integer | 0 or more, in mm | Arduino |
| `pos_x` | number | 0 to 50, warehouse grid | Dispatcher |
| `pos_y` | number | 0 to 30, warehouse grid | Dispatcher |
| `task_status` | string | One of `Idle`, `Driving`, `Transport`, `Lifting`, `Charging` | Dispatcher |

All fields are required. Node-RED drops a message with a different `v`, a missing field or a value outside its range, and shows it in the debug log instead of inserting it.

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
| `ts` | not stored | (none) | Node-RED skips a merge if either message is older than 10 s **(guess)** |
| `v`, `station_id` | not stored | (none) | Checked by Node-RED, then dropped |

### Rows Node-RED creates from events

These two tables are not filled from one message. Node-RED writes them when its rules fire.

| Table | When Node-RED writes | Where each column comes from |
| --- | --- | --- |
| `fact_obstacle_events` | Arduino `obstacle_dist_mm` stays under 500 for more than 5 s | At 5 s, Node-RED inserts a telemetry row at once and keeps its `log_id` as `telemetry_log_id`. When the distance rises above 500 it inserts the event: `agv_id`, `event_time` = start of the obstacle, `duration_seconds` = total time below 500 mm **(guess)** |
| `fact_charging_events` | Arduino `battery_soc` drops below 20% | INSERT at the dock request: `agv_id`, `dock_id` (the bay Node-RED assigns), `dock_request_time` = now, `soc_at_dock_request` = `battery_soc`. UPDATE when the PLC engages the contactor (`charge_start_time`) and when charging ends (`charge_end_time`, `soc_at_charge_end`) |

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

## Open questions for the group

- [ ] Is `fsb3204/ima-a` the right course and group prefix? It is copied from the lecture slide.
- [ ] Are 1 s (Arduino), 5 s (dispatcher) and 60 s (database) the agreed rates? Week 3 used 5 s, 1 s and 10 s. Week 5 used 60 s.
- [ ] Is `ts` in UTC (`Z`) fine? The Week 5 CSVs use +08:00. PostgreSQL stores both the same way.
- [ ] Should the source `ts` be stored too, as well as the Node-RED `recorded_at`? Doing that means adding a column in v2.
- [ ] Who owns each role?
- [ ] Does the PLC need its own MQTT topic, or does Node-RED keep talking to it directly?
