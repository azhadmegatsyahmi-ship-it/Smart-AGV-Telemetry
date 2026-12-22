# Smart AGV Telemetry — Node-RED receiver and fleet dashboard

Group A MB / Contract 1 + Contract 2. This module receives station telemetry and visualises the AGV fleet. The imported flow also controls the simulated charging bays over MQTT.

## Requirements
- Node-RED
- FlowFuse Dashboard 2.0 (`@flowfuse/node-red-dashboard` 1.41.0 was used in the exported configuration)
- `node-red-contrib-postgresql` (0.16.2 was used in the exported configuration)

## Setup
1. Back up your existing Node-RED flow. Disable any older copy of this receiver before testing the imported version. Do not create duplicate Dashboard page paths.
2. Import `flows.json` using the Node-RED import menu.
3. Confirm the MQTT broker configuration. The group LAN broker is `192.168.0.100:1883`, QoS 0. Subscribe to `uniklmfi/mb-a/+/data`. Update the broker host if the group changes networks.
4. Use the existing Dashboard 2.0 UI Base (normally `/dashboard`) and the page path `/mb-a-fleet`. Deploy.
5. Open `http://127.0.0.1:1880/dashboard/mb-a-fleet`. If a working UI Base already has a different path, use that path instead. The UI must refer to a deployed UI Base.
6. Use Live to monitor actual MQTT messages. Demo is a local, labelled preview. The manual simulator is for isolated tests only; do not click it during live monitoring. Enable the Fleet Data debug node when needed.

## Automatic docking

Run one copy of this flow. The full export already includes **Auto Dock 01-11** and **Dock commands**. Parse JSON feeds the controller directly. The manual simulator bypasses it.

Start the Python stations with `run_all.bat` or `python run_all.py --bays`. Allow up to 60 seconds for the first PLC heartbeat. On fresh MQTT battery readings, Node-RED requests the matching idle bay below 20% and releases it at 95% or higher with the relay on. Commands use `uniklmfi/mb-a/plc-bay-NN/cmd` at QoS 1 with retain off. Database logging is independent of Auto Dock.

## Data handling
- AGV/Arduino, Dispatcher and PLC bay messages are validated and cached by station/AGV ID. The fleet grows as new valid AGV IDs are received. The dashboard supports search, status filtering, sorting, pagination, selected-AGV battery history and PLC bay monitoring.
- The chart displays the latest 16 available readings for the selected AGV; it is a short telemetry cache, not a historical database query.
- The current contract uses a five-second AGV heartbeat and suggested 60-second telemetry storage. The optional database write path is event-driven, using the first fresh, merged message at or after the per-AGV interval; it is not a separate background timer. Obstacle events are separate from ordinary telemetry.
- Synchronise the station laptop and Node-RED laptop clocks. Timestamp strings must be UTC ISO 8601. The receiver rejects messages more than five seconds ahead of its clock; the specified freshness window is ten seconds. A 12–13 second clock offset was observed during testing and must be resolved at the publisher/receiver clocks.

## Database
Database writes are **disabled** by default (`ENABLE_DATABASE = false`). The PostgreSQL configuration contains a placeholder host, not credentials. Configure Supabase separately and use a trusted CA certificate with TLS verification enabled. Do not commit passwords, keys or private credential files. Confirm the schema, lookup IDs and proposed logging interval before enabling inserts.

The receiver writes telemetry and confirmed obstacles through output 2. The optional charging logger uses the same PostgreSQL node. Keep the node's Query field empty so it uses each message's SQL and parameters.

### Record a charging session

This option assumes the simulator's fixed assignments from AGV-01 → DOCK-01 through AGV-11 → DOCK-11. PLC messages carry only the bay ID. Use it only with that pairing. The proposed schema extension records the latest battery sample at relay ON separately from the sample at dock request.

1. Confirm the pairing and the additional column with the group.
2. Run [charging.sql](charging.sql) once in Supabase SQL Editor. It adds a nullable start battery percentage and a unique key on bay and request time for safe retries. Existing rows keep an unknown start percentage.
3. For an existing deployment, paste [fleet-cache.js](fleet-cache.js) into **Contract 1 & 2 + Fleet Cache → On Message**. The same code is embedded in [flows.json](flows.json) for new imports.
4. Set `ENABLE_DATABASE` and `ENABLE_CHARGING` to `true` in that function after configuring PostgreSQL.
5. Deploy before starting a session.
6. In the Python monitor, wait for battery data and an idle bay with the same number.
7. Wait for Auto Dock to request the bay below 20%.
8. For bay 01, press **AGV arrived** after the door opens. Simulated bays 02–11 handle arrival automatically with `--bays`.
9. Wait for automatic release at 95%. For AGV-01, raise the battery reading manually in Proteus.

The receiver caches the PLC's rising request signal, then the relay start. It inserts one complete row at relay OFF. This differs from the proposed live updates in the v1 design. The request timestamp comes from the PLC confirmation. A cancelled request, a PLC gap over 75 seconds or a receiver restart that clears context can leave a cycle unrecorded. A failed database insert needs a retry through the PostgreSQL node.

The battery sample must precede or match the PLC timestamp by at most 10 seconds. A missing request or end sample skips the insert. A missing start sample leaves the KPI unknown. Check recent sessions in Supabase SQL Editor.

```sql
SELECT agv_id, dock_id, dock_request_time, charge_start_time, charge_end_time,
       charge_end_time - charge_start_time AS charging_duration,
       soc_at_dock_request, soc_at_charge_start, soc_at_charge_end,
       soc_at_charge_start < 15 AS started_below_15
FROM public.fact_charging_events
ORDER BY dock_request_time DESC
LIMIT 11;
```

## Testing status
The exported JSON and references, JavaScript parsing, sample AGV/dispatcher/PLC data, dynamic AGV IDs, demo/live UI logic, and selected-AGV line chart calculations were checked locally. The team confirmed automatic docking. Live database recording still needs verification.

`dashboard.html` is the UI Template source embedded in `flows.json`, provided separately for direct editing in the existing Node-RED UI Template node.
