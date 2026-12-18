module "tenant_foundation" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/tenant-foundation"
  version = "2.66.0"

  product     = local.project
  environment = var.environment

  stripe_webhook_secret_parameter_name = local.stripe_webhook_secret_parameter_name

  key_service_role_names = [module.lambda_api.role_name]

  tags = local.common_tags
}
