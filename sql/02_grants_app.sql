-- Droits Postgres du service principal de l'App (le nom du rôle Postgres = client id du SP).
-- Usage : psql -v sp=<client-id> -f sql/02_grants_app.sql   (par le propriétaire du projet, base agent_memory)
-- Principe du moindre privilège : DML sur langgraph et coach, lecture seule sur catalogue, aucun droit DDL.
-- Les ALTER DEFAULT PRIVILEGES couvrent les tables créées plus tard par le propriétaire dans ces schémas.
CREATE EXTENSION IF NOT EXISTS databricks_auth;
SELECT databricks_create_role(:'sp', 'SERVICE_PRINCIPAL')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'sp');
GRANT CONNECT ON DATABASE agent_memory TO :"sp";
GRANT USAGE ON SCHEMA langgraph, catalogue, coach TO :"sp";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA langgraph TO :"sp";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA coach TO :"sp";
GRANT SELECT ON ALL TABLES IN SCHEMA catalogue TO :"sp";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA coach, langgraph TO :"sp";
ALTER DEFAULT PRIVILEGES IN SCHEMA langgraph GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"sp";
ALTER DEFAULT PRIVILEGES IN SCHEMA coach GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"sp";
ALTER DEFAULT PRIVILEGES IN SCHEMA coach GRANT USAGE, SELECT ON SEQUENCES TO :"sp";
