-- Governance as code: who sees which rows and which personal data.
--
-- This account is Standard edition: tags and secure views exist, masking and row access policies do not
-- ("Unsupported feature 'MASKING POLICY'"). So the controls are built from what Standard has:
--   classification  a PII tag on every personal column, set by dbt from the column meta (macros/governance.sql);
--   analysts        read only the SECURE schema: secure views that mask PII unless the session has
--                   RETAIL_PII_READER, and keep each role to the store countries mapped to it in
--                   GOVERNANCE.REGION_ACCESS (a new region is an INSERT, not a code change);
--   Microsoft Fabric reads through RETAIL_FABRIC_MIRROR, which is granted only the publish tables, none of which
--                   holds a PII column; mirroring takes native tables only, so it could not read the views anyway.
-- Nobody but the pipeline role can read RAW, STAGING, CORE.DIM_CUSTOMER or AI, where the raw values live.
--
-- Run with: scripts/snow.sh sql -f snowflake/setup/02_governance.sql

USE ROLE ACCOUNTADMIN;

CREATE ROLE IF NOT EXISTS RETAIL_READER        COMMENT = 'Read access to the SECURE schema; holds no row or PII rights';
CREATE ROLE IF NOT EXISTS RETAIL_ANALYST_EU    COMMENT = 'Analyst for European stores; PII masked';
CREATE ROLE IF NOT EXISTS RETAIL_ANALYST_NA    COMMENT = 'Analyst for North American stores; PII masked';
CREATE ROLE IF NOT EXISTS RETAIL_FABRIC_MIRROR COMMENT = 'Microsoft Fabric mirroring: publish tables only, no PII columns';
GRANT ROLE RETAIL_READER TO ROLE RETAIL_ANALYST;
GRANT ROLE RETAIL_READER TO ROLE RETAIL_ANALYST_EU;
GRANT ROLE RETAIL_READER TO ROLE RETAIL_ANALYST_NA;
GRANT ROLE RETAIL_READER TO ROLE RETAIL_PII_READER;
GRANT ROLE RETAIL_ANALYST_EU TO ROLE SYSADMIN;
GRANT ROLE RETAIL_ANALYST_NA TO ROLE SYSADMIN;
GRANT ROLE RETAIL_FABRIC_MIRROR TO ROLE SYSADMIN;
GRANT USAGE ON WAREHOUSE RETAIL_WH TO ROLE RETAIL_READER;
GRANT USAGE ON WAREHOUSE RETAIL_WH TO ROLE RETAIL_FABRIC_MIRROR;

-- The pipeline role tags columns and reads AI usage for the cost guardrail (macros/ai_budget.sql).
GRANT APPLY TAG ON ACCOUNT TO ROLE RETAIL_TRANSFORMER;
GRANT DATABASE ROLE SNOWFLAKE.USAGE_VIEWER TO ROLE RETAIL_TRANSFORMER;

-- The analyst role was first granted to the pipeline role; the pipeline does not need it, and it would blur the
-- role checks in the secure views.
REVOKE ROLE RETAIL_ANALYST FROM ROLE RETAIL_TRANSFORMER;
-- A first version let the mirror inherit RETAIL_READER (SECURE views); the mirror reads publish tables only.
REVOKE ROLE RETAIL_READER FROM ROLE RETAIL_FABRIC_MIRROR;

-- The current user can switch to every role (to run the governance checks).
SET grant_analyst    = 'GRANT ROLE RETAIL_ANALYST TO USER "' || CURRENT_USER() || '"';
SET grant_analyst_eu = 'GRANT ROLE RETAIL_ANALYST_EU TO USER "' || CURRENT_USER() || '"';
SET grant_analyst_na = 'GRANT ROLE RETAIL_ANALYST_NA TO USER "' || CURRENT_USER() || '"';
SET grant_mirror     = 'GRANT ROLE RETAIL_FABRIC_MIRROR TO USER "' || CURRENT_USER() || '"';
EXECUTE IMMEDIATE $grant_analyst;
EXECUTE IMMEDIATE $grant_analyst_eu;
EXECUTE IMMEDIATE $grant_analyst_na;
EXECUTE IMMEDIATE $grant_mirror;

USE ROLE RETAIL_TRANSFORMER;
USE DATABASE RETAIL;
CREATE SCHEMA IF NOT EXISTS SECURE COMMENT = 'Secure views for analysts: PII masked by role, rows filtered by region';
USE SCHEMA GOVERNANCE;

-- Readers see SECURE only; the mirror sees the schemas of the publish tables, and dbt grants it the tables.
GRANT USAGE ON DATABASE RETAIL TO ROLE RETAIL_READER;
GRANT USAGE ON SCHEMA RETAIL.SECURE TO ROLE RETAIL_READER;
GRANT USAGE ON DATABASE RETAIL TO ROLE RETAIL_FABRIC_MIRROR;
GRANT USAGE ON SCHEMA RETAIL.CORE TO ROLE RETAIL_FABRIC_MIRROR;
GRANT USAGE ON SCHEMA RETAIL.MARTS TO ROLE RETAIL_FABRIC_MIRROR;

CREATE TAG IF NOT EXISTS PII
  ALLOWED_VALUES 'name', 'address', 'birth_date', 'email', 'geo', 'personal'
  COMMENT = 'Personal data. Masked in SECURE views unless the session has RETAIL_PII_READER; never in publish tables';

-- Row security mapping: which store countries each role may see. '--' is the online store.
CREATE TABLE IF NOT EXISTS REGION_ACCESS (role_name STRING, country_code STRING, region STRING)
  COMMENT = 'A role sees the store rows of the countries listed for it (used by the SECURE views)';
DELETE FROM REGION_ACCESS;
INSERT INTO REGION_ACCESS (role_name, country_code, region)
SELECT r.role_name, c.country_code, c.region
FROM (SELECT column1 AS country_code, column2 AS region FROM VALUES
        ('DE', 'EU'), ('FR', 'EU'), ('GB', 'EU'), ('IT', 'EU'), ('NL', 'EU'),
        ('US', 'NA'), ('CA', 'NA'), ('AU', 'APAC'), ('--', 'ONLINE')) c
JOIN (SELECT column1 AS role_name, column2 AS region FROM VALUES
        ('RETAIL_ANALYST', 'ALL'), ('RETAIL_PII_READER', 'ALL'),
        ('RETAIL_ANALYST_EU', 'EU'), ('RETAIL_ANALYST_NA', 'NA')) r
  ON r.region IN ('ALL', c.region);
