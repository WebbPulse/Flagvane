locals {
  domain_name         = local.is_production ? var.domain_name : "staging.${var.domain_name}"
  api_domain_name     = "api.${local.domain_name}"
  cdn_domain_name     = "cdn.${local.domain_name}"
  console_default_url = "https://${module.console.distribution_domain_name}"
  console_origins     = distinct([module.console.frontend_url, local.console_default_url])
  console_url         = local.is_production ? local.console_default_url : "https://${local.domain_name}"
  api_url             = local.is_production ? module.api.api_endpoint : "https://${local.api_domain_name}"
}

import {
  for_each = local.is_production ? toset([var.apex_route53_zone_id]) : toset([])

  to = module.zone.aws_route53_zone.this[0]
  id = each.value
}

module "zone" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/staging-dns"
  version = "2.83.0"

  providers = {
    aws        = aws
    aws.parent = aws.parent_dns
  }

  enabled        = true
  zone_name      = local.domain_name
  delegate       = !local.is_production
  parent_zone_id = var.parent_route53_zone_id
  comment        = local.is_production ? "HostedZone created by Route53 Registrar" : null
}

module "console_certificate" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/acm-certificate"
  version = "2.83.0"

  providers = {
    aws         = aws.us_east_1
    aws.records = aws
  }

  enabled     = true
  domain_name = local.domain_name
  zone_id     = module.zone.zone_id

  depends_on = [module.zone]
}

module "cdn_certificate" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/acm-certificate"
  version = "2.83.0"

  providers = {
    aws         = aws.us_east_1
    aws.records = aws
  }

  enabled     = true
  domain_name = local.cdn_domain_name
  zone_id     = module.zone.zone_id

  depends_on = [module.zone]
}

module "api_certificate" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/acm-certificate"
  version = "2.83.0"

  providers = {
    aws         = aws
    aws.records = aws
  }

  enabled     = true
  domain_name = local.api_domain_name
  zone_id     = module.zone.zone_id

  depends_on = [module.zone]
}

resource "aws_route53_record" "api" {
  zone_id = module.zone.zone_id
  name    = local.api_domain_name
  type    = "A"

  alias {
    name                   = module.api.custom_domain_target_domain_name
    zone_id                = module.api.custom_domain_hosted_zone_id
    evaluate_target_health = false
  }
}

resource "aws_route53_record" "cdn" {
  for_each = toset(["A", "AAAA"])

  zone_id = module.zone.zone_id
  name    = local.cdn_domain_name
  type    = each.value

  alias {
    name                   = aws_cloudfront_distribution.snapshots.domain_name
    zone_id                = aws_cloudfront_distribution.snapshots.hosted_zone_id
    evaluate_target_health = false
  }
}
