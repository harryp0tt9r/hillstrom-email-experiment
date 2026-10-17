INSERT INTO aviation.dim_date
SELECT DISTINCT flight_date, date_trunc('month', flight_date)::date FROM stage_flight
ON CONFLICT DO NOTHING;

WITH codes AS (
    SELECT marketing_carrier_id AS id, marketing_code AS code, flight_date FROM stage_flight
    UNION ALL SELECT operating_carrier_id, operating_code, flight_date FROM stage_flight
)
INSERT INTO aviation.dim_carrier
SELECT DISTINCT ON (id) id, code FROM codes ORDER BY id, flight_date DESC, code
ON CONFLICT (carrier_id) DO UPDATE SET carrier_code = EXCLUDED.carrier_code;

WITH airports AS (
    SELECT origin_id AS id, origin_code AS code, origin_city AS city, flight_date FROM stage_flight
    UNION ALL SELECT destination_id, destination_code, destination_city, flight_date FROM stage_flight
)
INSERT INTO aviation.dim_airport
SELECT DISTINCT ON (id) id, code, city
FROM airports ORDER BY id, flight_date DESC, code, city
ON CONFLICT (airport_id) DO UPDATE SET airport_code = EXCLUDED.airport_code, city = EXCLUDED.city;

INSERT INTO aviation.fact_flight
SELECT flight_date, marketing_carrier_id, operating_carrier_id, origin_id, destination_id,
       marketing_flight_no, scheduled_departure_hhmm,
       CASE WHEN NOT (cancelled OR diverted) THEN arrival_delay_minutes END,
       CASE WHEN cancelled THEN 'cancelled'
            WHEN diverted THEN 'diverted'
            WHEN delay_15 THEN 'late'
            ELSE 'on_time' END,
       source_row
FROM stage_flight;
