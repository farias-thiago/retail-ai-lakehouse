-- The service user Microsoft Fabric mirroring connects as (key-pair auth, no password).
--
-- Fabric mirroring reads the publish tables through table streams, so the mirror role needs SELECT (granted by dbt,
-- see the grants configs), CREATE STREAM on their schemas, and change tracking on the tables (set by dbt post-hooks,
-- macros/governance.sql). The private key stays on the machine that creates the Fabric connection.
--
-- Run with: scripts/snow.sh sql -f snowflake/setup/03_fabric_mirror.sql \
--             -D "mirror_public_key=$(grep -v -- '-----' ~/.snowflake-personal/keys/fabric_mirror_rsa_key.pub | tr -d '\n')"

USE ROLE ACCOUNTADMIN;

CREATE USER IF NOT EXISTS FABRIC_MIRROR_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = RETAIL_FABRIC_MIRROR
  DEFAULT_WAREHOUSE = RETAIL_WH
  COMMENT = 'Microsoft Fabric mirroring of the RETAIL publish tables';
ALTER USER FABRIC_MIRROR_SVC SET RSA_PUBLIC_KEY = '<% mirror_public_key %>';
GRANT ROLE RETAIL_FABRIC_MIRROR TO USER FABRIC_MIRROR_SVC;

USE ROLE RETAIL_TRANSFORMER;
GRANT CREATE STREAM ON SCHEMA RETAIL.CORE TO ROLE RETAIL_FABRIC_MIRROR;
GRANT CREATE STREAM ON SCHEMA RETAIL.MARTS TO ROLE RETAIL_FABRIC_MIRROR;
