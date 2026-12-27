SELECT t.name AS technician, s.slot || ':00' AS start_time,
       v.id AS visit, c.name AS customer, v.reason
FROM schedule AS s
JOIN visits AS v ON (v.service_date, v.id) = (s.service_date, s.visit_id)
JOIN customers AS c ON c.id = v.customer_id
JOIN technicians AS t ON t.id = s.technician_id
WHERE s.service_date = (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Kolkata')::date + 1
  AND v.status = 'scheduled'
ORDER BY t.name, s.slot;
