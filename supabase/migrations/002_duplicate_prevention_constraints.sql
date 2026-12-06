-- 002_duplicate_prevention_constraints.sql
-- Hard PostgreSQL constraints preventing duplicate provider bookings, slot reuse, and overlapping patient appointments

-- 1. Prevent booking the same authoritative schedule slot twice
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_schedule_slot
ON appointments (schedule_slot_id)
WHERE status IN ('confirmed', 'checked_in');

-- 2. Prevent two active appointments for the same provider at the exact same slot start
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_provider_slot
ON appointments (provider_id, slot_start)
WHERE status IN ('confirmed', 'checked_in');

-- 3. Prevent overlapping active appointments for the same patient across any provider
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'excl_patient_overlapping_appointment'
    ) THEN
        ALTER TABLE appointments
        ADD CONSTRAINT excl_patient_overlapping_appointment
        EXCLUDE USING gist (
            patient_id WITH =,
            tstzrange(slot_start, slot_end, '[)') WITH &&
        )
        WHERE (status IN ('confirmed', 'checked_in'));
    END IF;
END $$;
