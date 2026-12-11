-- 0012_usage_wcl_runs.sql
-- One WCL usage row per run of a job, not per job: a run the queue retries spent its points too. 'run' is the job's
-- run number (jobs.attempts after the worker began that run); settling the same run again still writes nothing.

ALTER TABLE usage ADD COLUMN run integer;  -- kind = 'wcl' with a job: which run of the job spent the points

-- Until now a job kept one WCL row, from its last run, so that row belongs to the job's latest run.
UPDATE usage SET run = jobs.attempts
FROM jobs
WHERE usage.job_id = jobs.id AND usage.kind = 'wcl';

-- A job's WCL row names its run; a row whose job was pruned (job_id set null) keeps the number it had.
ALTER TABLE usage ADD CONSTRAINT usage_wcl_job_run CHECK (kind <> 'wcl' OR job_id IS NULL OR run IS NOT NULL);

DROP INDEX usage_wcl_job;
CREATE UNIQUE INDEX usage_wcl_job_run ON usage (job_id, run) WHERE kind = 'wcl' AND job_id IS NOT NULL;
