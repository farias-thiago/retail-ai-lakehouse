-- Schemas, file format and stage. Run as RETAIL_TRANSFORMER.
USE ROLE RETAIL_TRANSFORMER;
USE WAREHOUSE RETAIL_WH;
USE DATABASE RETAIL;

CREATE SCHEMA IF NOT EXISTS RAW        COMMENT = 'Files as landed, plus load metadata';
CREATE SCHEMA IF NOT EXISTS STAGING    COMMENT = 'Typed and deduplicated';
CREATE SCHEMA IF NOT EXISTS CORE       COMMENT = 'SCD Type 2 dimensions and facts';
CREATE SCHEMA IF NOT EXISTS AI         COMMENT = 'Cortex steps: entity resolution and review extraction';
CREATE SCHEMA IF NOT EXISTS MARTS      COMMENT = 'Tables read by Microsoft Fabric';
CREATE SCHEMA IF NOT EXISTS OPS        COMMENT = 'Load manifest, LLM call log, eval runs';
CREATE SCHEMA IF NOT EXISTS GOVERNANCE COMMENT = 'Tags, masking and row access policies';

CREATE FILE FORMAT IF NOT EXISTS RAW.PARQUET_FMT TYPE = PARQUET USE_LOGICAL_TYPE = TRUE;
CREATE STAGE IF NOT EXISTS RAW.LANDING
  FILE_FORMAT = RAW.PARQUET_FMT
  COMMENT = 'Landing zone: Contoso seed files and replayed change batches';
