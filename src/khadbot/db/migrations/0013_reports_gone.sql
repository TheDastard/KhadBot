-- 0013_reports_gone.sql
-- When Warcraft Logs first said a report does not exist (its owner deleted it). Lists skip a report with it set; the
-- row prune clears it when the report's metadata was fetched again since, and otherwise deletes the report's rows
-- (its pulls cascade) once it is older than KHADBOT_RETENTION_GONE_REPORTS_DAYS (jobs/prune.py).

ALTER TABLE reports ADD COLUMN gone_at timestamptz;
