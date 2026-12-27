module "tenant_foundation" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/tenant-foundation"
  version = "2.95.2"

  product     = local.project
  environment = var.environment

  stripe_webhook_enabled = false

  key_service_role_names = [module.lambda_api.role_name]

  tags = local.common_tags
}
