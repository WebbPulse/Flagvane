locals {
  identity_audience = "${local.prefix}-api"

  api_connect_src = "https://*.execute-api.${var.aws_region}.amazonaws.com"

  management_route = { integration = "api", require_identity_jwt = true }

  gated_routes = merge(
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

  sdk_route = { integration = "api", authorization_type = "NONE" }

  sdk_routes = {
    "GET /v1/config"    = local.sdk_route
    "POST /v1/evaluate" = local.sdk_route
  }

  sdk_route_throttle = { throttling_rate_limit = 100, throttling_burst_limit = 200 }

  preflight_paths = distinct(concat(
    ["/{proxy+}"],
    [for key in keys(merge(local.gated_routes, local.ungated_routes, local.sdk_routes)) : split(" ", key)[1]],
  ))

  preflight_routes = {
    for path in local.preflight_paths : "OPTIONS ${path}" => { integration = "api", authorizer = "NONE" }
  }
}

module "api" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/http-api"
  version = "2.104.0"

  name        = "${local.prefix}-api"
  description = "Flagvane ${var.environment} API"

  integrations = {
    api = module.lambda_api.http_api_integration
  }

  default_integration = "api"

  routes = merge(
    local.gated_routes,
    local.ungated_routes,
    local.sdk_routes,
    local.preflight_routes,
  )

  route_settings = { for key in keys(local.sdk_routes) : key => local.sdk_route_throttle }

  identity_jwt = local.identity_jwt_native_enforced ? local.identity_jwt_settings : null

  identity_jwt_depends_on = [module.lambda_api.alias_arn, module.lambda_api.version, module.identity.active_signing_key_arn, aws_iam_role_policy.lambda_api_identity.id]

  authorizer_id                = local.staging_gate_enabled ? module.staging_access_gate[0].http_api_authorizer_id : null
  disable_execute_api_endpoint = local.staging_gate_enabled

  access_log_retention_days = var.log_retention_days

  domain_name     = local.api_domain_name
  certificate_arn = module.api_certificate.certificate_arn

  zone_id            = module.zone.zone_id
  dns_record_enabled = true
}
