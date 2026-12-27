module "console" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/spa-frontend"
  version = "2.95.2"

  name    = "${local.prefix}-console"
  comment = "Flagvane ${var.environment} console"

  aliases             = [local.domain_name]
  acm_certificate_arn = module.console_certificate.certificate_arn
  create_dns_records  = true
  dns_records         = { apex = local.domain_name }
  zone_id             = module.zone.zone_id

  security_headers = {
    content_security_policy = {
      mode        = "enforce"
      connect_src = local.is_production ? [local.api_connect_src] : [local.api_connect_src, "https://${local.api_domain_name}"]
    }
  }

  access_gate = local.staging_gate_enabled ? merge(module.staging_access_gate[0].spa_frontend_access_gate, { login_origin_id = "${local.prefix}-access-gate-login" }) : null
}
