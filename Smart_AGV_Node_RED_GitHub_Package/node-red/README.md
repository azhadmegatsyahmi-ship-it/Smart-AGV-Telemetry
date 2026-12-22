# Smart AGV Telemetry — Node-RED receiver and fleet dashboard

Group A MB / Contract 1 + Contract 2. This module receives station telemetry and visualises the AGV fleet. It is **monitoring-only**: there is no MQTT command publisher or robot control.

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

## Data handling
- AGV/Arduino, Dispatcher and PLC bay messages are validated and cached by station/AGV ID. The fleet grows as new valid AGV IDs are received. The dashboard supports search, status filtering, sorting, pagination, selected-AGV battery history and PLC bay monitoring.
- The chart displays the latest 16 available readings for the selected AGV; it is a short telemetry cache, not a historical database query.
- The current contract uses a five-second AGV heartbeat and suggested 60-second telemetry storage. The optional database write path is event-driven, using the first fresh, merged message at or after the per-AGV interval; it is not a separate background timer. Obstacle events are separate from ordinary telemetry.
- Synchronise the station laptop and Node-RED laptop clocks. Timestamp strings must be UTC ISO 8601. The receiver rejects messages more than five seconds ahead of its clock; the specified freshness window is ten seconds. A 12–13 second clock offset was observed during testing and must be resolved at the publisher/receiver clocks.

## Database
Database writes are **disabled** by default (`ENABLE_DATABASE = false`). The PostgreSQL configuration contains a placeholder host, not credentials. Configure Supabase separately and use a trusted CA certificate with TLS verification enabled. Do not commit passwords, keys or private credential files. Confirm the schema, lookup IDs and proposed logging interval before enabling inserts.

The monitoring flow supports regular `fact_telemetry` and confirmed `fact_obstacle_events` mappings, but it does not create charging-event records or associate AGVs with docks automatically; that requires an agreed assignment contract. It does not issue charging or movement commands.

## Testing status
The exported JSON and references, JavaScript parsing, sample AGV/dispatcher/PLC data, dynamic AGV IDs, demo/live UI logic, and selected-AGV line chart calculations were checked locally. Deployed dashboard behavior, actual group broker reception following clock synchronisation, PostgreSQL connectivity and charging-event integration still require group integration testing.

`dashboard.html` is the UI Template source embedded in `flows.json`, provided separately for direct editing in the existing Node-RED UI Template node.
