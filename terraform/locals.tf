locals {
  project = "flagvane"

  prefix = "${local.project}-${var.environment}"

  account_ids = {
    staging    = "564612156413"
    production = "747730630105"
  }

  is_production = var.environment == "production"

  staging_gate_enabled = !local.is_production && var.staging_access_gate
  staging_gate_count   = local.staging_gate_enabled ? 1 : 0

  common_tags = {
    Project     = local.project
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}
