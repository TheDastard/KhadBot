-- 0010_access_stands_until.sql
-- A cached access answer that stands until a set time rather than for the access checker's recheck age. Only test
-- sessions (src/khadbot/auth/dev_sessions.py) set it, so their marks last the session; an answer from Warcraft Logs
-- leaves it null and replaces a mark it overwrites.

ALTER TABLE report_access ADD COLUMN stands_until timestamptz;
ALTER TABLE report_public_access ADD COLUMN stands_until timestamptz;
