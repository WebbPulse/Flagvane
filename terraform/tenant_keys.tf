module "tenant_foundation" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/tenant-foundation"
  version = "2.97.1"

  product     = local.project
  environment = var.environment

  stripe_webhook_enabled = false

  key_service_role_names = [module.lambda_api.role_name]

  tags = local.common_tags
}

locals {
  lambda_api_key_store_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "CheckShredTombstoneOnKekCreate"
        Effect   = "Allow"
        Action   = ["dynamodb:ConditionCheckItem"]
        Resource = [module.tenant_foundation.key_store_table_arn]
      },
      {
        Sid      = "BatchDeleteKekVersionsOnShred"
        Effect   = "Allow"
        Action   = ["dynamodb:BatchWriteItem"]
        Resource = [module.tenant_foundation.key_store_table_arn]
      },
    ]
  })
}

resource "aws_iam_role_policy" "lambda_api_key_store" {
  name   = "tenant-key-store-transactions"
  role   = module.lambda_api.role_name
  policy = local.lambda_api_key_store_policy_json
}
