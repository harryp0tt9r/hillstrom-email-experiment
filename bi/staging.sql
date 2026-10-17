CREATE TEMP TABLE stage_flight (
    flight_date DATE NOT NULL,
    marketing_carrier_id INTEGER NOT NULL,
    marketing_code TEXT NOT NULL,
    operating_carrier_id INTEGER NOT NULL,
    operating_code TEXT NOT NULL,
    origin_id INTEGER NOT NULL,
    origin_code TEXT NOT NULL,
    origin_city TEXT NOT NULL,
    destination_id INTEGER NOT NULL,
    destination_code TEXT NOT NULL,
    destination_city TEXT NOT NULL,
    marketing_flight_no INTEGER,
    scheduled_departure_hhmm SMALLINT NOT NULL,
    arrival_delay_minutes INTEGER,
    delay_15 BOOLEAN,
    cancelled BOOLEAN NOT NULL,
    diverted BOOLEAN NOT NULL,
    source_row INTEGER NOT NULL,
    CHECK (NOT (cancelled AND diverted)),
    CHECK ((NOT cancelled AND NOT diverted) = (delay_15 IS NOT NULL)),
    CHECK (delay_15 IS NULL OR (arrival_delay_minutes IS NOT NULL
                                AND delay_15 = (arrival_delay_minutes >= 15)))
) ON COMMIT DROP;
