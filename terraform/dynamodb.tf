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
    rate-limits = {
      attributes    = [{ name = "pk", type = "S" }]
      hash_key      = "pk"
      ttl_attribute = "expires_at"
    }
    users = {
      attributes = [
        { name = "id", type = "S" },
        { name = "email_lower", type = "S" },
      ]
      hash_key = "id"
      global_secondary_indexes = [
        {
          name            = "email_lower-index"
          hash_key        = "email_lower"
          projection_type = "ALL"
        },
      ]
    }
    sdk_keys = {
      attributes = [
        { name = "key_hash", type = "S" },
        { name = "user_id", type = "S" },
        { name = "tenant_id", type = "S" },
        { name = "created_at", type = "S" },
      ]
      hash_key = "key_hash"
      global_secondary_indexes = [
        {
          name            = "user_id-created_at-index"
          hash_key        = "user_id"
          range_key       = "created_at"
          projection_type = "ALL"
        },
        {
          name            = "tenant_id-created_at-index"
          hash_key        = "tenant_id"
          range_key       = "created_at"
          projection_type = "ALL"
        },
      ]
    }
  }
}
