locals {
  email_from = "no-reply@${local.domain_name}"

  identity_api_host = replace(local.api_url, "https://", "")

  identity_issuer = coalesce(var.identity_issuer, "https://${local.identity_api_host}/api/auth")

  identity_registrable_domain = local.is_production ? regex("^https://([^/]+)", local.identity_issuer)[0] : local.domain_name

  identity_device_audience = "${local.identity_issuer}/device"

  ephemeral_users_enabled = var.ephemeral_users_enabled && !local.is_production

  identity_ephemeral_environment = local.ephemeral_users_enabled ? {
    IDENTITY_EPHEMERAL_USERS_ENABLED = "true"
  } : {}

  identity_device_environment = var.device_login_enabled ? {
    IDENTITY_DEVICE_GRANT_ENABLED    = "true"
    IDENTITY_DEVICE_CLIENTS          = jsonencode({ "flagvane-cli" = "Flagvane CLI" })
    IDENTITY_DEVICE_SCOPES_SUPPORTED = jsonencode(["data:read", "data:write"])
    IDENTITY_DEVICE_LOGIN_URL        = "${local.console_url}/login"
    APP_SECRETS_ARN                  = module.app_secrets.arns["app"]
  } : {}

  users_table_arn       = module.dynamodb.table_arns["users"]
  rate_limits_table_arn = module.dynamodb.table_arns["rate-limits"]

  identity_lambda_environment = merge(
    module.identity.identity_environment,
    {
      IDENTITY_ENABLED      = "true"
      IDENTITY_TABLE_PREFIX = local.prefix
      DYNAMODB_TABLE_PREFIX = local.prefix
      IDENTITY_ENVIRONMENT  = var.environment

      IDENTITY_PRODUCT_NAME      = "Flagvane"
      IDENTITY_RP_NAME           = "Flagvane"
      IDENTITY_FRONTEND_BASE_URL = "https://${local.domain_name}"

      IDENTITY_EMAIL_FROM            = local.email_from
      IDENTITY_SES_CONFIGURATION_SET = module.ses.configuration_set_name

      IDENTITY_REGISTRATION_ENABLED = tostring(!local.is_production)
      IDENTITY_OAUTH_PROVIDERS      = jsonencode([])
      IDENTITY_PASSKEYS_ENABLED     = "false"
      IDENTITY_TOTP_ENABLED         = "false"

      IDENTITY_COOKIE_SAMESITE = "none"
    },
    local.identity_device_environment,
    local.identity_ephemeral_environment,
  )

  ephemeral_users_sweep_statements = local.ephemeral_users_enabled ? [
    {
      Sid      = "SweepEphemeralE2eUsers"
      Effect   = "Allow"
      Action   = ["dynamodb:Scan"]
      Resource = [local.users_table_arn]
    },
  ] : []

  lambda_api_identity_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = concat([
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
      module.app_secrets.read_policy_statement,
    ], local.ephemeral_users_sweep_statements)
  })
}

variable "device_login_enabled" {
  description = "Whether `flagvane login` can sign a person in through the OAuth device grant, and the management API accepts the device tokens it issues. On in every environment."
  type        = bool
  default     = true
}

variable "ephemeral_users_enabled" {
  description = "Whether the API mounts the admin-only ephemeral e2e user routes, POST /api/auth/e2e/users, DELETE /api/auth/e2e/users/{user_id} and POST /api/auth/e2e/users/sweep, the API role may Scan the users table for the sweep, and the deploy role may sign the admin token that calls them with the identity signing key. The e2e suite then creates one throwaway user per tenant and deletes it at teardown. Staging only: production ignores it, so neither the flag, the Scan grant nor the signing grant can reach production."
  type        = bool
  default     = false
  nullable    = false
}

module "identity" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/identity"
  version = "2.97.1"

  name_prefix        = local.prefix
  issuer             = local.identity_issuer
  audience           = local.identity_audience
  registrable_domain = local.identity_registrable_domain

  identity_role_name = module.lambda_api.role_name
  identity_role_arn  = module.lambda_api.role_arn

  enable_mfa_encryption_key = false

  device_grant_enabled = var.device_login_enabled

  attach_role_policies = true

  point_in_time_recovery = true
  deletion_protection    = local.is_production

  name_tag = true
}

module "app_secrets" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/app-secrets"
  version = "2.97.1"

  name_prefix = local.prefix

  secrets = {
    "app" = {
      description = "JSON map of runtime secrets the Flagvane API reads at cold start"
      version     = 1

      json_preserve_unmanaged = true
      json_generate = {
        mfa_master_key = {
          format = "bytes32-base64"
          keep   = true
        }
      }
    }
  }
}

module "ses" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/ses-identity"
  version = "2.97.1"

  configuration_set_name = "${local.prefix}-transactional"

  domain           = local.domain_name
  mail_from_domain = "bounce.${local.domain_name}"

  dkim_records_zone_id     = module.zone.zone_id
  create_dkim_records      = true
  dkim_record_ttl          = 60
  dmarc_record             = "v=DMARC1; p=none;"
  dmarc_record_ttl         = 60
  create_mail_from_records = true

  notification_topic_arn = format("%s", aws_sns_topic_policy.ses_notifications.arn)

  verified_recipients = var.ses_verified_recipients

  tags           = { Name = "${local.prefix}-transactional" }
  recipient_tags = { Name = "${local.prefix}-ses-recipient" }
}

moved {
  from = module.ses.aws_sesv2_email_identity.sender[0]
  to   = module.ses.aws_sesv2_email_identity.recipient["flagvane-staging@webbpulse.com"]
}

resource "aws_iam_role_policy" "lambda_api_identity" {
  name   = "identity-users-rate-limits-and-mail"
  role   = module.lambda_api.role_name
  policy = local.lambda_api_identity_policy_json
}
