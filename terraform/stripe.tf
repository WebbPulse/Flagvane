locals {
  stripe_account_id = "acct_1UkxmoI383NKypyv"

  stripe_billing_count = var.stripe_billing_enabled ? 1 : 0

  stripe_webhook_url = var.stripe_webhook_url != null ? var.stripe_webhook_url : try(
    "${trimsuffix(aws_lambda_function_url.api[0].function_url, "/")}/billing/stripe/webhook",
    null,
  )

  stripe_saas_tax_code = "txcd_10103001"

  stripe_products = {
    free = {
      name     = "Flagvane Free"
      tax_code = local.stripe_saas_tax_code
      marketing_features = [
        "${var.stripe_pricing.free_evaluations_per_month / 1000000}M flag evaluations a month",
        "${var.stripe_pricing.free_seats} seats",
      ]
      metadata = {
        plan                      = "free"
        evaluations_per_month     = tostring(var.stripe_pricing.free_evaluations_per_month)
        seats                     = tostring(var.stripe_pricing.free_seats)
        overage_cents_per_million = "0"
      }
    }
    pro = {
      name       = "Flagvane Pro"
      tax_code   = local.stripe_saas_tax_code
      unit_label = "organization"
      marketing_features = [
        "${var.stripe_pricing.pro_included_evaluations / 1000000}M flag evaluations a month included",
        "Unlimited seats",
      ]
      metadata = {
        plan                      = "pro"
        evaluations_per_month     = tostring(var.stripe_pricing.pro_included_evaluations)
        seats                     = "unlimited"
        overage_cents_per_million = tostring(var.stripe_pricing.pro_overage_cents_per_million)
      }
    }
  }

  stripe_meters = {
    flag_evaluations = {
      display_name = "Flag evaluations"
      event_name   = "flag_evaluations"
      aggregation  = "sum"
    }
  }

  stripe_prices = {
    free_monthly = {
      product     = "free"
      nickname    = "Free, monthly"
      lookup_key  = "flag_free_monthly"
      unit_amount = 0
      recurring   = { interval = "month" }
    }
    pro_monthly = {
      product     = "pro"
      nickname    = "Pro, monthly per organization"
      lookup_key  = "flag_pro_monthly"
      unit_amount = var.stripe_pricing.pro_monthly_cents
      recurring   = { interval = "month" }
    }
    pro_evaluations = {
      product    = "pro"
      nickname   = "Pro, flag evaluations beyond the included allowance"
      lookup_key = "flag_pro_evaluations"
      tiers_mode = "graduated"
      tiers = [
        {
          up_to       = tostring(var.stripe_pricing.pro_included_evaluations)
          unit_amount = 0
        },
        {
          up_to               = "inf"
          unit_amount_decimal = tostring(var.stripe_pricing.pro_overage_cents_per_million / 1000000)
        },
      ]
      recurring = { interval = "month", meter = "flag_evaluations" }
    }
  }
}

module "stripe_billing" {
  count = local.stripe_billing_count

  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/stripe-billing"
  version = "2.60.0"

  product           = "flag"
  environment       = var.environment
  stripe_account_id = local.stripe_account_id
  live_mode         = local.is_production

  stripe_webhook_url                   = local.stripe_webhook_url
  stripe_webhook_secret_parameter_name = "/flag/${var.environment}/stripe/webhook-signing-secret"

  products = local.stripe_products
  meters   = local.stripe_meters
  prices   = local.stripe_prices

  portal = {
    headline               = "Manage your Flagvane subscription"
    customer_update_fields = ["email", "address", "tax_id"]
    invoice_history        = true
    payment_method_update  = true
    cancel = {
      enabled              = true
      mode                 = "at_period_end"
      proration_behavior   = "none"
      cancellation_reasons = ["too_expensive", "missing_features", "switched_service", "unused", "other"]
    }
  }
}
