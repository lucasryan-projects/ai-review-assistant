\set ON_ERROR_STOP on

BEGIN;

SET LOCAL search_path = public, pg_catalog;
SET CONSTRAINTS ALL DEFERRED;

\copy departments FROM 'data/organizational/departments.csv' WITH (DELIMITER ',', FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy locations FROM 'data/organizational/locations.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy teams FROM 'data/organizational/teams.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy positions FROM 'data/organizational/positions.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy employees FROM 'data/organizational/employees.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy employee_history FROM 'data/organizational/employee_history.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy employee_training FROM 'data/organizational/employee_training.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy email_accounts FROM 'data/organizational/email_accounts.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy email_records FROM 'data/organizational/emails/records.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy email_recipients FROM 'data/organizational/emails/recipients.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy projects FROM 'data/operational/projects.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy project_tasks FROM 'data/operational/project_tasks.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy employee_goals FROM 'data/performance/employee_goals.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy performance_reviews FROM 'data/performance/performance_reviews.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy feedback_survey_data FROM 'data/performance/feedback_survey_data.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy manager_notes FROM 'data/performance/manager_notes.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy q12_questions FROM 'data/engagement/q12/questions.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy q12_groups FROM 'data/engagement/q12/groups.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy q12_surveys FROM 'data/engagement/q12/surveys.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy q12_results FROM 'data/engagement/q12/results.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')
\copy self_assessments FROM 'data/engagement/self_assessments.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')

COMMIT;

-- Verify rows after committing
SELECT
    (SELECT COUNT(*) FROM public.departments) AS departments_count,
    (SELECT COUNT(*) FROM public.employees) AS employees_count;
