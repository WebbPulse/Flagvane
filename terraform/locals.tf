locals {
  project = "flagvane"

  prefix = "${local.project}-${var.environment}"

  account_ids = {
    staging    = "564612156413"
    production = "747730630105"
  }

  is_production = var.environment == "production"

  common_tags = {
    Project     = local.project
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}
