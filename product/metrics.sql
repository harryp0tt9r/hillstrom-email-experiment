SELECT segment,
       COUNT(*) AS assigned,
       SUM(visit) AS visits,
       SUM(conversion) AS purchases,
       SUM(spend) AS revenue,
       AVG(spend) AS revenue_per_customer
FROM assignment
GROUP BY segment
ORDER BY segment;
