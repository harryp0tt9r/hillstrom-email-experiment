-- psql: pass -v network=DL -v origin=ATL -v destination=LGA -v flight_day=2024-07-20
SELECT f.flight_date, m.carrier_code AS marketing_carrier, o.carrier_code AS operating_carrier,
       a.airport_code AS origin, b.airport_code AS destination, f.marketing_flight_no,
       lpad(f.scheduled_departure_hhmm::text, 4, '0') AS scheduled_departure_local,
       f.outcome, f.arrival_delay_minutes, f.source_row
FROM aviation.fact_flight f
JOIN aviation.dim_carrier m ON m.carrier_id = f.marketing_carrier_id
JOIN aviation.dim_carrier o ON o.carrier_id = f.operating_carrier_id
JOIN aviation.dim_airport a ON a.airport_id = f.origin_id
JOIN aviation.dim_airport b ON b.airport_id = f.destination_id
WHERE m.carrier_code = :'network' AND a.airport_code = :'origin'
  AND b.airport_code = :'destination' AND f.flight_date = :'flight_day'::date
ORDER BY f.scheduled_departure_hhmm, f.marketing_flight_no, f.source_row;
