# Adopt the objects snowflake/setup created, instead of recreating them. Kept after the first apply as a record of
# what was imported; importing an object already in state is a no-op.

import {
  to = snowflake_resource_monitor.retail
  id = "\"RETAIL_MONITOR\""
}

import {
  to = snowflake_resource_monitor.account
  id = "\"ACCOUNT_MONITOR\""
}

import {
  to = snowflake_warehouse.retail
  id = "\"RETAIL_WH\""
}

import {
  for_each = local.roles
  to       = snowflake_account_role.role[each.key]
  id       = "\"${each.key}\""
}

import {
  for_each = local.hierarchy
  to       = snowflake_grant_account_role.hierarchy[each.key]
  id       = "\"${each.value[0]}\"|ROLE|\"${each.value[1]}\""
}

import {
  for_each = local.warehouse_users
  to       = snowflake_grant_privileges_to_account_role.warehouse[each.key]
  id       = "\"${each.key}\"|false|false|${join(",", each.value)}|OnAccountObject|WAREHOUSE|\"RETAIL_WH\""
}

import {
  to = snowflake_database.retail
  id = "\"RETAIL\""
}

import {
  for_each = local.schemas
  to       = snowflake_schema.schema[each.key]
  id       = "\"RETAIL\".\"${each.key}\""
}

import {
  to = snowflake_tag.pii
  id = "\"RETAIL\".\"GOVERNANCE\".\"PII\""
}

import {
  to = snowflake_service_user.fabric_mirror
  id = "\"FABRIC_MIRROR_SVC\""
}

import {
  to = snowflake_grant_account_role.fabric_mirror_user
  id = "\"RETAIL_FABRIC_MIRROR\"|USER|\"FABRIC_MIRROR_SVC\""
}
