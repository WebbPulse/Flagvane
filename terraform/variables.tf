variable "aws_region" {
  description = "AWS region every Flagvane resource is created in."
  type        = string
  default     = "us-west-2"

  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]$", var.aws_region))
    error_message = "aws_region must be an AWS region name such as us-west-2."
  }
}

variable "environment" {
  description = "Deployment this workspace manages, staging or production. Set by the workspace's env/<environment>.tfvars; it selects the AWS account the provider may touch and prefixes every resource name."
  type        = string

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "lambda_api_bootstrap_artifact" {
  description = "The zip the lambda-api function is created from, as the python-lambda-zip job in deploy-backend.yml uploaded it to this account's Platform artifact bucket under lambda/flagvane-api/. s3_key is its s3-key output (lambda/flagvane-api/bootstrap.zip for the seeded object), s3_object_version and source_code_hash the matching outputs. CreateFunction reads the object, so it must exist before the apply that first sets this. Null, the default, creates no lambda-api resource at all. Once the function exists the deploy workflow owns its code, so this value never needs changing again."
  type = object({
    s3_key            = string
    s3_object_version = optional(string)
    source_code_hash  = optional(string)
  })
  default = null

  validation {
    condition     = var.lambda_api_bootstrap_artifact == null || can(regex("^lambda/flagvane-api/[^/]+\\.zip$", try(var.lambda_api_bootstrap_artifact.s3_key, "")))
    error_message = "lambda_api_bootstrap_artifact.s3_key must be lambda/flagvane-api/<name>.zip, the s3-key output of the zip job in deploy-backend.yml."
  }
}

variable "log_retention_days" {
  description = "Days the API function's CloudWatch log group keeps events."
  type        = number
  default     = 14

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365], var.log_retention_days)
    error_message = "log_retention_days must be a CloudWatch Logs retention value between 1 and 365 days."
  }
}

variable "stripe_billing_enabled" {
  description = "Whether this workspace manages Flagvane's Stripe catalogue, meter, webhook endpoint and portal configuration in account acct_1UkxmoI383NKypyv. True on staging, where the provider holds a test-mode key. False on production until the account is activated (OWN-6), so no live-mode object is created before then. Enabling it requires stripe_api_key."
  type        = bool
  default     = false
  nullable    = false

  validation {
    condition     = !var.stripe_billing_enabled || var.stripe_api_key != null
    error_message = "stripe_billing_enabled needs stripe_api_key: set the workspace's sensitive stripe_api_key variable to the environment's restricted Terraform key from the Flagvane 1Password vault."
  }
}

variable "stripe_api_key" {
  description = "Restricted Stripe key the stripe provider authenticates with: test mode on staging, live mode on production. It is the workspace's sensitive stripe_api_key variable, moved there from the Flagvane 1Password vault through stdin, and is never written to a file. Null leaves Stripe unmanaged."
  type        = string
  default     = null
  sensitive   = true
  ephemeral   = true

  validation {
    condition     = var.stripe_api_key == null || can(regex("^rk_(test|live)_[A-Za-z0-9]+$", var.stripe_api_key))
    error_message = "stripe_api_key must be a restricted Stripe key, rk_test_ or rk_live_, never a standard secret key."
  }
}

variable "stripe_webhook_url" {
  description = "https URL Stripe posts billing events to. Null registers the API's HTTP API URL plus the shared /billing/stripe/webhook route, which needs lambda_api_bootstrap_artifact set."
  type        = string
  default     = null

  validation {
    condition     = var.stripe_webhook_url == null || can(regex("^https://[^\\s/]+/[^\\s]*$", var.stripe_webhook_url))
    error_message = "stripe_webhook_url must be an https URL with a path, such as https://api.example.com/billing/stripe/webhook."
  }
}

variable "stripe_pricing" {
  description = "Flagvane's price catalogue. Free allows free_evaluations_per_month flag evaluations and free_seats seats at no charge. Pro charges pro_monthly_cents a month per organization, includes pro_included_evaluations evaluations, then pro_overage_cents_per_million for each further million. Amounts are US cents. Changing an amount replaces the Stripe price and archives the old one; lookup keys move to the replacement."
  type = object({
    free_evaluations_per_month    = number
    free_seats                    = number
    pro_monthly_cents             = number
    pro_included_evaluations      = number
    pro_overage_cents_per_million = number
  })
  default = {
    free_evaluations_per_month    = 1000000
    free_seats                    = 3
    pro_monthly_cents             = 2500
    pro_included_evaluations      = 10000000
    pro_overage_cents_per_million = 500
  }
  nullable = false

  validation {
    condition = alltrue([
      for value in values(var.stripe_pricing) : value >= 0 && floor(value) == value
    ])
    error_message = "Every stripe_pricing value must be a non-negative integer."
  }

  validation {
    condition     = var.stripe_pricing.pro_included_evaluations >= 1 && var.stripe_pricing.free_seats >= 1
    error_message = "pro_included_evaluations and free_seats must be at least 1."
  }
}

variable "identity_issuer" {
  description = "Override for the identity issuer, byte for byte the iss claim, https and without a trailing slash. Null, the default, derives it from the HTTP API's own endpoint as https://<api host>/api/auth, where the Flagvane API serves the issuer; set it only once a custom API domain serves /api/auth. The same string is IDENTITY_ISSUER on the function and the JWT authorizer's issuer."
  type        = string
  default     = null

  validation {
    condition     = var.identity_issuer == null || can(regex("^https://[^/]+(/.*[^/])?$", var.identity_issuer))
    error_message = "identity_issuer must be an https URL without a trailing slash, or null."
  }
}

variable "identity_jwt_enabled" {
  description = "Whether the HTTP API's JWT authorizer guards /v1/orgs and /me routes. API Gateway fetches <issuer>/.well-known/openid-configuration during CreateAuthorizer, so the authorizer is ordered after the function, identity module and role policy it needs. Set false only to get past an apply whose CreateAuthorizer raced the first deploy, then set it back; while false those routes reach the app, whose claims dependency refuses every request with 401."
  type        = bool
  default     = true
  nullable    = false
}

variable "email_from" {
  description = "Sender address of the identity emails: verification, password reset and change notices. Flagvane has no sending domain yet, so it is verified in SES as a single address identity; SES mails a confirmation link to it on the first apply, and sending fails until that link is opened."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.email_from))
    error_message = "email_from must be a single email address such as flagvane@webbpulse.com."
  }
}

variable "ses_verified_recipients" {
  description = "Addresses verified as SES recipient identities, so the account can mail them while SES is still in the sandbox. Each receives a confirmation link on the first apply. Leave empty once the account has SES production access."
  type        = list(string)
  default     = []
  nullable    = false

  validation {
    condition     = alltrue([for address in var.ses_verified_recipients : can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", address))])
    error_message = "Every ses_verified_recipients entry must be a single email address."
  }
}
