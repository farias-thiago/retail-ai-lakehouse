# The Snowflake side of the retail lakehouse as code: warehouse, cost guardrails, roles and their hierarchy, the
# database and its schemas, the PII tag and the Fabric mirroring user. These objects were first created by the
# scripts in snowflake/setup; the import blocks below adopt them, and `plan` must then show no changes.
# Data (tables, views) stays with dbt; grants on dbt-built objects stay with dbt.

terraform {
  required_version = ">= 1.9"
  required_providers {
    snowflake = { source = "snowflakedb/snowflake", version = "~> 2.25" }
  }
  # local state, git-ignored: a portfolio stack with one operator
}

provider "snowflake" {
  organization_name = var.organization
  account_name      = var.account
  user              = var.user
  authenticator     = "SNOWFLAKE_JWT"
  private_key       = file(var.private_key_path)
  role              = "ACCOUNTADMIN"
}

# ---------- compute and cost ----------

resource "snowflake_resource_monitor" "retail" {
  # applies only when the monitor is created
  lifecycle { ignore_changes = [start_timestamp] }
  name                      = "RETAIL_MONITOR"
  credit_quota              = 100
  frequency                 = "NEVER"
  start_timestamp           = "IMMEDIATELY"
  notify_triggers           = [50, 75]
  suspend_trigger           = 90
  suspend_immediate_trigger = 100
}

resource "snowflake_resource_monitor" "account" {
  # applies only when the monitor is created
  lifecycle { ignore_changes = [start_timestamp] }
  name            = "ACCOUNT_MONITOR"
  credit_quota    = 120
  frequency       = "NEVER"
  start_timestamp = "IMMEDIATELY"
  notify_triggers = [80]
  suspend_trigger = 100
}

resource "snowflake_warehouse" "retail" {
  name                = "RETAIL_WH"
  warehouse_type      = "STANDARD"
  generation          = "2"
  warehouse_size      = "XSMALL"
  auto_suspend        = 60
  auto_resume         = "true"
  initially_suspended = true
  resource_monitor    = snowflake_resource_monitor.retail.fully_qualified_name
  comment             = "Transformations, loads and Cortex calls for the retail lakehouse"
}

# ---------- roles ----------

locals {
  roles = {
    RETAIL_TRANSFORMER   = "Runs loads, dbt and Cortex steps"
    RETAIL_ANALYST       = "Reads marts; PII masked"
    RETAIL_PII_READER    = "Sees unmasked customer PII"
    RETAIL_READER        = "Read access to the SECURE schema; holds no row or PII rights"
    RETAIL_ANALYST_EU    = "Analyst for European stores; PII masked"
    RETAIL_ANALYST_NA    = "Analyst for North American stores; PII masked"
    RETAIL_FABRIC_MIRROR = "Microsoft Fabric mirroring: publish tables only, no PII columns"
  }
  # child role => parent role. RETAIL_ANALYST is not granted to RETAIL_TRANSFORMER: the pipeline does not need it
  # and it would blur the role checks in the secure views (revoked in the governance step)
  hierarchy = {
    "RETAIL_TRANSFORMER>SYSADMIN"     = ["RETAIL_TRANSFORMER", "SYSADMIN"]
    "RETAIL_PII_READER>SYSADMIN"      = ["RETAIL_PII_READER", "SYSADMIN"]
    "RETAIL_READER>RETAIL_ANALYST"    = ["RETAIL_READER", "RETAIL_ANALYST"]
    "RETAIL_READER>RETAIL_ANALYST_EU" = ["RETAIL_READER", "RETAIL_ANALYST_EU"]
    "RETAIL_READER>RETAIL_ANALYST_NA" = ["RETAIL_READER", "RETAIL_ANALYST_NA"]
    "RETAIL_READER>RETAIL_PII_READER" = ["RETAIL_READER", "RETAIL_PII_READER"]
    "RETAIL_ANALYST_EU>SYSADMIN"      = ["RETAIL_ANALYST_EU", "SYSADMIN"]
    "RETAIL_ANALYST_NA>SYSADMIN"      = ["RETAIL_ANALYST_NA", "SYSADMIN"]
    "RETAIL_FABRIC_MIRROR>SYSADMIN"   = ["RETAIL_FABRIC_MIRROR", "SYSADMIN"]
  }
  warehouse_users = {
    RETAIL_TRANSFORMER   = ["USAGE", "OPERATE"]
    RETAIL_ANALYST       = ["USAGE"]
    RETAIL_READER        = ["USAGE"]
    RETAIL_FABRIC_MIRROR = ["USAGE"]
  }
  schemas = {
    RAW        = "Files as landed, plus load metadata"
    STAGING    = "Typed and deduplicated"
    CORE       = "SCD Type 2 dimensions and facts"
    AI         = "Cortex steps: entity resolution and review extraction"
    MARTS      = "Tables read by Microsoft Fabric"
    OPS        = "Load manifest, LLM call log, eval runs"
    GOVERNANCE = "Tags, masking and row access policies"
    SECURE     = "Secure views for analysts: PII masked by role, rows filtered by region"
  }
}

resource "snowflake_account_role" "role" {
  for_each = local.roles
  name     = each.key
  comment  = each.value
}

resource "snowflake_grant_account_role" "hierarchy" {
  for_each         = local.hierarchy
  role_name        = each.value[0]
  parent_role_name = each.value[1]
  depends_on       = [snowflake_account_role.role]
}

resource "snowflake_grant_privileges_to_account_role" "warehouse" {
  for_each          = local.warehouse_users
  account_role_name = each.key
  privileges        = each.value
  on_account_object {
    object_type = "WAREHOUSE"
    object_name = snowflake_warehouse.retail.name
  }
}

# ---------- database and schemas ----------

resource "snowflake_database" "retail" {
  name    = "RETAIL"
  comment = "Retail AI lakehouse (Contoso V2)"
}

resource "snowflake_schema" "schema" {
  for_each            = local.schemas
  database            = snowflake_database.retail.name
  name                = each.key
  comment             = each.value
  is_transient        = "false" # left at the default, the provider plans to REPLACE every schema and drop its tables
  with_managed_access = "false"
}

resource "snowflake_tag" "pii" {
  database               = snowflake_database.retail.name
  schema                 = snowflake_schema.schema["GOVERNANCE"].name
  name                   = "PII"
  ordered_allowed_values = ["name", "address", "birth_date", "email", "geo", "personal"]
  comment                = "Personal data. Masked in SECURE views unless the session has RETAIL_PII_READER; never in publish tables"
}

# ---------- Fabric mirroring ----------

resource "snowflake_service_user" "fabric_mirror" {
  name                           = "FABRIC_MIRROR_SVC"
  login_name                     = "FABRIC_MIRROR_SVC"
  display_name                   = "FABRIC_MIRROR_SVC"
  disabled                       = "false"
  default_secondary_roles_option = "ALL"
  default_role                   = snowflake_account_role.role["RETAIL_FABRIC_MIRROR"].name
  default_warehouse              = snowflake_warehouse.retail.name
  comment                        = "Microsoft Fabric mirroring of the RETAIL publish tables"
  # the key pair is rotated outside Terraform so the private key never lands in state
  lifecycle { ignore_changes = [rsa_public_key, rsa_public_key_2, mins_to_unlock] }
}

resource "snowflake_grant_account_role" "fabric_mirror_user" {
  role_name = snowflake_account_role.role["RETAIL_FABRIC_MIRROR"].name
  user_name = snowflake_service_user.fabric_mirror.name
}
