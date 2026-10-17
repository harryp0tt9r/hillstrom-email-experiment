WITH monthly AS (
    SELECT month, marketing_carrier, origin, destination,
           sum(scheduled)::integer AS scheduled,
           sum(cancelled + diverted + late)::integer AS disruptions
    FROM aviation.bi_route_day
    GROUP BY 1, 2, 3, 4
),
comparison AS (
    SELECT j.marketing_carrier, j.origin, j.destination,
           p.scheduled AS june_scheduled, p.disruptions AS june_disruptions,
           j.scheduled AS july_scheduled, j.disruptions AS july_disruptions,
           a.scheduled AS august_scheduled, a.disruptions AS august_disruptions,
           j.disruptions::double precision / j.scheduled
               - p.disruptions::double precision / p.scheduled AS rate_change,
           j.disruptions - j.scheduled * p.disruptions::double precision / p.scheduled AS excess
    FROM monthly j
    JOIN monthly p USING (marketing_carrier, origin, destination)
    LEFT JOIN monthly a ON a.marketing_carrier = j.marketing_carrier
                       AND a.origin = j.origin AND a.destination = j.destination
                       AND a.month = DATE '2024-08-01'
    WHERE j.month = DATE '2024-07-01' AND p.month = DATE '2024-06-01'
      AND j.scheduled >= 100 AND p.scheduled >= 100
)
SELECT *
FROM comparison
WHERE excess > 0
ORDER BY excess DESC, marketing_carrier, origin, destination;
