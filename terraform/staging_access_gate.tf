locals {
  identity_jwt_settings = {
    issuer    = local.identity_issuer
    audience  = local.identity_audience
    audiences = var.device_login_enabled ? [local.identity_audience, local.identity_device_audience] : null
  }

  identity_jwt_gate_enforced   = var.identity_jwt_enabled && local.staging_gate_enabled
  identity_jwt_native_enforced = var.identity_jwt_enabled && !local.staging_gate_enabled

  ungated_route = { integration = "api", authorization_type = "NONE" }

  ungated_routes = local.staging_gate_enabled ? {
    "GET /v1/config"               = local.ungated_route
    "POST /v1/evaluate"            = local.ungated_route
    "POST /billing/stripe/webhook" = local.ungated_route
  } : {}
}

module "staging_access_gate" {
  count = local.staging_gate_count

  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/staging-access-gate"
  version = "2.83.0"

  name              = local.prefix
  cookie_domain     = local.domain_name
  site_host         = local.domain_name
  allowed_emails    = var.staging_access_users
  http_api_id       = module.api.api_id
  http_api_attached = true

  identity_jwt            = local.identity_jwt_gate_enforced ? local.identity_jwt_settings : null
  identity_jwt_route_keys = local.identity_jwt_gate_enforced ? module.api.identity_jwt_route_keys : []
}
