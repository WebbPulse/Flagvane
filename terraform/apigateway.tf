locals {
  identity_audience = "${local.prefix}-api"

  api_connect_src = "https://*.execute-api.${var.aws_region}.amazonaws.com"

  management_route = { integration = "api", require_identity_jwt = true }
}

module "api" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/http-api"
  version = "2.64.0"

  name        = "${local.prefix}-api"
  description = "Flagvane ${var.environment} API"

  integrations = {
    api = module.lambda_api.http_api_integration
  }

  default_integration = "api"

  routes = merge(
    {
      "ANY /v1/orgs"          = local.management_route
      "ANY /v1/orgs/{proxy+}" = local.management_route
      "ANY /me/{proxy+}"      = local.management_route
    },
    var.device_login_enabled ? {
      "POST /api/auth/device/code"                = { integration = "api" }
      "POST /api/auth/device/token"               = { integration = "api" }
      "POST /api/auth/device/revoke"              = { integration = "api" }
      "GET /api/auth/device"                      = { integration = "api" }
      "POST /api/auth/device/approve"             = { integration = "api" }
      "GET /api/auth/device/grants"               = { integration = "api" }
      "DELETE /api/auth/device/grants/{grant_id}" = { integration = "api" }
    } : {},
  )

  identity_jwt = var.identity_jwt_enabled ? {
    issuer    = local.identity_issuer
    audience  = local.identity_audience
    audiences = var.device_login_enabled ? [local.identity_audience, local.identity_device_audience] : null
  } : null

  identity_jwt_depends_on = [module.lambda_api.alias_arn, module.lambda_api.version, module.identity, aws_iam_role_policy.lambda_api_identity]

  access_log_retention_days = var.log_retention_days

  domain_name     = local.api_domain_name
  certificate_arn = module.api_certificate.certificate_arn
  zone_id         = module.zone.zone_id

  cors_configuration = {
    allow_origins     = local.console_origins
    allow_methods     = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    allow_headers     = ["Authorization", "Content-Type"]
    allow_credentials = true
    max_age           = 86400
  }
}
