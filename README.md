# Smart-AGV-Telemetry

Smart AGV Telemetry and Predictive Charging System (UniKL IoT & Data Analytics, Group A MB).

Simulated AGV battery and obstacle telemetry flows over MQTT (Mosquitto) into Node-RED, which drives an Omron PLC simulator and stores data in PostgreSQL on Supabase for Excel and Power BI analysis.

- [Data contracts v1](docs/data-contracts-v1.md): the MQTT message contract, the message-to-database mapping and the change rule. The block and deployment diagrams live in the shared Claude Doc and appear here only as text placeholders.
