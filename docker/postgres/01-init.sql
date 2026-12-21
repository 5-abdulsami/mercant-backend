-- Local development only. In AWS the RDS master user creates the app role (see docs/deployment.md).
-- The API connects as mercant_app: NOT the table owner and NOT a superuser, so RLS applies to it.
CREATE ROLE mercant_app LOGIN PASSWORD 'mercant_app';
CREATE DATABASE mercant_test OWNER mercant_owner;
GRANT CONNECT ON DATABASE mercant TO mercant_app;
GRANT CONNECT ON DATABASE mercant_test TO mercant_app;
