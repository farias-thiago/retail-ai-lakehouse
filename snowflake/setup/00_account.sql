-- Account setup for the retail AI lakehouse. Idempotent; run as ACCOUNTADMIN.
-- Bootstrap only: terraform/snowflake now owns the warehouse, monitors, roles, database, schemas, PII tag and the
-- Fabric mirroring user (imported from what these scripts created; `scripts/tf.sh plan` must show no changes).
-- Cost guardrails first: the trial has $400 of credits, so every warehouse is X-Small, suspends after 60 s
-- and sits under a resource monitor that suspends it before the credits run out.

USE ROLE ACCOUNTADMIN;

CREATE RESOURCE MONITOR IF NOT EXISTS RETAIL_MONITOR
  WITH CREDIT_QUOTA = 100 FREQUENCY = NEVER START_TIMESTAMP = IMMEDIATELY
  TRIGGERS ON 50 PERCENT DO NOTIFY
           ON 75 PERCENT DO NOTIFY
           ON 90 PERCENT DO SUSPEND
           ON 100 PERCENT DO SUSPEND_IMMEDIATE;

CREATE WAREHOUSE IF NOT EXISTS RETAIL_WH
  WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE
  COMMENT = 'Transformations, loads and Cortex calls for the retail lakehouse';
ALTER WAREHOUSE RETAIL_WH SET RESOURCE_MONITOR = RETAIL_MONITOR;

-- The default trial warehouse gets the same limits, so a stray worksheet cannot burn credits.
ALTER WAREHOUSE IF EXISTS COMPUTE_WH SET AUTO_SUSPEND = 60 RESOURCE_MONITOR = RETAIL_MONITOR;

-- Roles: the pipeline role owns the objects; analysts read marts; PII is visible only to PII_READER.
CREATE ROLE IF NOT EXISTS RETAIL_TRANSFORMER COMMENT = 'Runs loads, dbt and Cortex steps';
CREATE ROLE IF NOT EXISTS RETAIL_ANALYST     COMMENT = 'Reads marts; PII masked';
CREATE ROLE IF NOT EXISTS RETAIL_PII_READER  COMMENT = 'Sees unmasked customer PII';
GRANT ROLE RETAIL_TRANSFORMER TO ROLE SYSADMIN;
GRANT ROLE RETAIL_PII_READER TO ROLE SYSADMIN;

GRANT USAGE, OPERATE ON WAREHOUSE RETAIL_WH TO ROLE RETAIL_TRANSFORMER;
GRANT USAGE ON WAREHOUSE RETAIL_WH TO ROLE RETAIL_ANALYST;
GRANT DATABASE ROLE SNOWFLAKE.CORTEX_USER TO ROLE RETAIL_TRANSFORMER;

CREATE DATABASE IF NOT EXISTS RETAIL COMMENT = 'Retail AI lakehouse (Contoso V2)';
GRANT OWNERSHIP ON DATABASE RETAIL TO ROLE RETAIL_TRANSFORMER COPY CURRENT GRANTS;

-- The current user runs everything through the pipeline role.
SET grant_transformer = 'GRANT ROLE RETAIL_TRANSFORMER TO USER "' || CURRENT_USER() || '"';
SET grant_pii_reader  = 'GRANT ROLE RETAIL_PII_READER TO USER "' || CURRENT_USER() || '"';
EXECUTE IMMEDIATE $grant_transformer;
EXECUTE IMMEDIATE $grant_pii_reader;

-- Account-level backstop: covers every warehouse, including the ones the trial created on its own.
-- (Serverless and Cortex usage is not covered by warehouse monitors; it is tracked in OPS from METERING_HISTORY.)
CREATE RESOURCE MONITOR IF NOT EXISTS ACCOUNT_MONITOR
  WITH CREDIT_QUOTA = 120 FREQUENCY = NEVER START_TIMESTAMP = IMMEDIATELY
  TRIGGERS ON 80 PERCENT DO NOTIFY
           ON 100 PERCENT DO SUSPEND;
ALTER ACCOUNT SET RESOURCE_MONITOR = ACCOUNT_MONITOR;
ALTER WAREHOUSE IF EXISTS SNOWFLAKE_LEARNING_WH SET AUTO_SUSPEND = 60;
