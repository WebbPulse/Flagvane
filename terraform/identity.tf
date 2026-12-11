locals {
  identity_api_host = local.lambda_api_count == 0 ? null : replace(module.api[0].api_url, "https://", "")

  identity_issuer = local.lambda_api_count == 0 ? null : coalesce(var.identity_issuer, "https://${local.identity_api_host}/api/auth")

  identity_registrable_domain = local.lambda_api_count == 0 ? null : regex("^https://([^/]+)", local.identity_issuer)[0]

  users_table_arn       = module.dynamodb.table_arns["users"]
  rate_limits_table_arn = module.dynamodb.table_arns["rate-limits"]

  identity_lambda_environment = local.lambda_api_count == 0 ? {} : merge(
    module.identity[0].identity_environment,
    {
      IDENTITY_ENABLED      = "true"
      IDENTITY_TABLE_PREFIX = local.prefix
      DYNAMODB_TABLE_PREFIX = local.prefix
      IDENTITY_ENVIRONMENT  = var.environment

      IDENTITY_PRODUCT_NAME      = "Flagvane"
      IDENTITY_RP_NAME           = "Flagvane"
      IDENTITY_FRONTEND_BASE_URL = module.console.frontend_url

      IDENTITY_EMAIL_FROM            = var.email_from
      IDENTITY_SES_CONFIGURATION_SET = module.ses.configuration_set_name

      IDENTITY_REGISTRATION_ENABLED = "true"
      IDENTITY_OAUTH_PROVIDERS      = jsonencode([])
      IDENTITY_PASSKEYS_ENABLED     = "false"
      IDENTITY_TOTP_ENABLED         = "false"

      IDENTITY_COOKIE_SAMESITE = "none"
    },
  )

  lambda_api_identity_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadWriteUsersTable"
        Effect = "Allow"
        Action = [
          "dynamodb:ConditionCheckItem",
          "dynamodb:DeleteItem",
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
          "dynamodb:UpdateItem",
        ]
        Resource = [local.users_table_arn, "${local.users_table_arn}/index/*"]
      },
      {
        Sid      = "CountRateLimits"
        Effect   = "Allow"
        Action   = ["dynamodb:DeleteItem", "dynamodb:GetItem", "dynamodb:UpdateItem"]
        Resource = [local.rate_limits_table_arn]
      },
      {
        Sid    = "SendIdentityMail"
        Effect = "Allow"
        Action = ["ses:SendEmail"]
        Resource = [
          "arn:aws:ses:${var.aws_region}:${data.aws_caller_identity.current.account_id}:identity/*",
          module.ses.configuration_set_arn,
        ]
      },
    ]
  })
}

module "identity" {
  count = local.lambda_api_count

  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/identity"
  version = "2.64.0"

  name_prefix        = local.prefix
  issuer             = local.identity_issuer
  audience           = local.identity_audience
  registrable_domain = local.identity_registrable_domain

  identity_role_name = module.lambda_api[0].role_name
  identity_role_arn  = module.lambda_api[0].role_arn

  enable_mfa_encryption_key = false

  attach_role_policies = true

  point_in_time_recovery = true
  deletion_protection    = local.is_production

  name_tag = true
}

module "ses" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/ses-identity"
  version = "2.64.0"

  configuration_set_name = "${local.prefix}-transactional"

  sender_address = var.email_from

  verified_recipients = var.ses_verified_recipients

  tags           = { Name = "${local.prefix}-transactional" }
  recipient_tags = { Name = "${local.prefix}-ses-recipient" }
}

resource "aws_iam_role_policy" "lambda_api_identity" {
  count = local.lambda_api_count

  name   = "identity-users-rate-limits-and-mail"
  role   = module.lambda_api[0].role_name
  policy = local.lambda_api_identity_policy_json
}
