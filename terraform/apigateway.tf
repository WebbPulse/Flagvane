locals {
  identity_audience = "${local.prefix}-api"

  api_connect_src = "https://*.execute-api.${var.aws_region}.amazonaws.com"

  management_route = { integration = "api", require_identity_jwt = true }
}

module "api" {
  count = local.lambda_api_count

  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/http-api"
  version = "2.64.0"

  name        = "${local.prefix}-api"
  description = "Flagvane ${var.environment} API"

  integrations = {
    api = module.lambda_api[0].http_api_integration
  }

  default_integration = "api"

  routes = {
    "ANY /v1/orgs"          = local.management_route
    "ANY /v1/orgs/{proxy+}" = local.management_route
    "ANY /me/{proxy+}"      = local.management_route
  }

  identity_jwt = var.identity_jwt_enabled ? {
    issuer   = local.identity_issuer
    audience = local.identity_audience
  } : null

  identity_jwt_depends_on = [module.lambda_api, module.identity, aws_iam_role_policy.lambda_api_identity]

  access_log_retention_days = var.log_retention_days

  cors_configuration = {
    allow_origins     = [module.console.frontend_url]
    allow_methods     = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    allow_headers     = ["Authorization", "Content-Type"]
    allow_credentials = true
    max_age           = 86400
  }
}
