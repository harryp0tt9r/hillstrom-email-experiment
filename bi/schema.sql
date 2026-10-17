CREATE SCHEMA IF NOT EXISTS aviation;

CREATE TABLE IF NOT EXISTS aviation.load_manifest (
    month DATE PRIMARY KEY,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    row_count INTEGER NOT NULL CHECK (row_count > 0),
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT current_timestamp
);

CREATE TABLE IF NOT EXISTS aviation.dim_date (
    date_key DATE PRIMARY KEY,
    month DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS aviation.dim_carrier (
    carrier_id INTEGER PRIMARY KEY,
    carrier_code TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS aviation.dim_airport (
    airport_id INTEGER PRIMARY KEY,
    airport_code TEXT NOT NULL,
    city TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS aviation.fact_flight (
    flight_date DATE NOT NULL REFERENCES aviation.dim_date(date_key),
    marketing_carrier_id INTEGER NOT NULL REFERENCES aviation.dim_carrier,
    operating_carrier_id INTEGER NOT NULL REFERENCES aviation.dim_carrier,
    origin_id INTEGER NOT NULL REFERENCES aviation.dim_airport,
    destination_id INTEGER NOT NULL REFERENCES aviation.dim_airport,
    marketing_flight_no INTEGER,
    scheduled_departure_hhmm SMALLINT NOT NULL
        CHECK ((scheduled_departure_hhmm BETWEEN 0 AND 2359 AND scheduled_departure_hhmm % 100 < 60)
               OR scheduled_departure_hhmm = 2400),
    arrival_delay_minutes INTEGER,
    outcome TEXT NOT NULL CHECK (outcome IN ('on_time', 'late', 'cancelled', 'diverted')),
    source_row INTEGER NOT NULL CHECK (source_row > 0),
    CHECK ((outcome IN ('on_time', 'late')) = (arrival_delay_minutes IS NOT NULL)),
    CHECK ((outcome = 'late') = (coalesce(arrival_delay_minutes, 0) >= 15)),
    PRIMARY KEY (flight_date, source_row),
    UNIQUE NULLS NOT DISTINCT (flight_date, marketing_carrier_id, origin_id, destination_id,
                               marketing_flight_no, scheduled_departure_hhmm)
);

CREATE INDEX IF NOT EXISTS aviation_fact_route_day
    ON aviation.fact_flight (marketing_carrier_id, origin_id, destination_id, flight_date);

CREATE MATERIALIZED VIEW IF NOT EXISTS aviation.mart_route_day AS
SELECT f.flight_date, d.month, f.marketing_carrier_id, f.origin_id, f.destination_id,
       count(*) AS scheduled,
       count(*) FILTER (WHERE f.outcome = 'on_time') AS on_time,
       count(*) FILTER (WHERE f.outcome = 'late') AS late,
       count(*) FILTER (WHERE f.outcome = 'cancelled') AS cancelled,
       count(*) FILTER (WHERE f.outcome = 'diverted') AS diverted
FROM aviation.fact_flight f
JOIN aviation.dim_date d ON d.date_key = f.flight_date
GROUP BY 1, 2, 3, 4, 5
WITH NO DATA;

CREATE UNIQUE INDEX IF NOT EXISTS aviation_mart_route_day_key
    ON aviation.mart_route_day (flight_date, marketing_carrier_id, origin_id, destination_id);

CREATE OR REPLACE VIEW aviation.bi_route_day AS
SELECT m.flight_date, m.month, c.carrier_code AS marketing_carrier,
       a.airport_code AS origin, a.city AS origin_city,
       b.airport_code AS destination, b.city AS destination_city,
       m.scheduled, m.on_time, m.late, m.cancelled, m.diverted
FROM aviation.mart_route_day m
JOIN aviation.dim_carrier c ON c.carrier_id = m.marketing_carrier_id
JOIN aviation.dim_airport a ON a.airport_id = m.origin_id
JOIN aviation.dim_airport b ON b.airport_id = m.destination_id;
