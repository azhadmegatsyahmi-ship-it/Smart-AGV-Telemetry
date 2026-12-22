-- Run once in the Supabase SQL Editor after agreeing the extra KPI field.
-- Existing sessions have no measured start SoC and keep a NULL value.
BEGIN;

ALTER TABLE public.fact_charging_events
  ADD COLUMN IF NOT EXISTS soc_at_charge_start numeric
  CHECK (soc_at_charge_start BETWEEN 0 AND 100);

-- A PLC bay can accept only one request at a given source timestamp.
CREATE UNIQUE INDEX IF NOT EXISTS fact_charging_events_dock_request_key
  ON public.fact_charging_events (dock_id, dock_request_time);

COMMIT;
