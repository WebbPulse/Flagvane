module "dynamodb" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/dynamodb-tables"
  version = "2.51.0"

  name_prefix = local.prefix

  billing_mode           = "PAY_PER_REQUEST"
  point_in_time_recovery = local.is_production
  deletion_protection    = local.is_production

  tables = {
    flags = {
      attributes = [
        { name = "pk", type = "S" },
        { name = "sk", type = "S" },
        { name = "gsi1pk", type = "S" },
        { name = "gsi1sk", type = "S" },
      ]
      hash_key  = "pk"
      range_key = "sk"
      global_secondary_indexes = [
        {
          name            = "GSI1"
          hash_key        = "gsi1pk"
          range_key       = "gsi1sk"
          projection_type = "ALL"
        },
      ]
    }
    directory = {
      attributes = [
        { name = "pk", type = "S" },
        { name = "sk", type = "S" },
      ]
      hash_key      = "pk"
      range_key     = "sk"
      ttl_attribute = "expires_at"
    }
  }
}
