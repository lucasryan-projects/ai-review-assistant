SELECT
    current_database() AS database,
    current_user AS username,
    COUNT(*) OVER () AS total_records,
    d.*
FROM public."departments" AS d
ORDER BY department_id
LIMIT 10;

SELECT COUNT(*) FROM public."departments";