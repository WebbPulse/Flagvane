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

variable "staging_profile" { # tflint-ignore: terraform_unused_declarations
  description = "How much of the stack this environment provisions. 'none' switches the environment off. Set on the workspace by WebbPulse-Platform."
  type        = string
  default     = "full"
  nullable    = false

  validation {
    condition     = contains(["none", "reduced", "full"], var.staging_profile)
    error_message = "staging_profile must be one of 'none', 'reduced', or 'full'."
  }

  validation {
    condition     = var.staging_profile != "none"
    error_message = "Refusing to plan: staging_profile is 'none', so this environment is switched off and no resources should be created in it. To stand this environment up, change staging_profile to 'reduced' or 'full' on the workspace in WebbPulse-Platform."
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
  description = "Whether this workspace manages Flagvane's Stripe catalogue, meter and portal configuration in account acct_1UkxmoI383NKypyv. True on staging, where the provider holds a test-mode key. False on production until the account is activated (OWN-6), so no live-mode object is created before then. Enabling it requires stripe_api_key."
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

variable "staging_access_gate" {
  description = "Put the staging console and API behind the shared staging access gate: Cognito sign-in and CloudFront signed cookies on the console, the gate's REQUEST authorizer on every API route but the SDK and Stripe webhook routes, and no execute-api endpoint. WebbPulse-Platform sets this on the staging workspace only; production ignores it and creates no gate resource."
  type        = bool
  default     = false
  nullable    = false
}

variable "staging_access_users" {
  description = "Email addresses allowed through the staging access gate; each becomes an invited Cognito user. WebbPulse-Platform sets this on the staging workspace only."
  type        = list(string)
  default     = []
  nullable    = false

  validation {
    condition     = !var.staging_access_gate || length(var.staging_access_users) > 0
    error_message = "staging_access_users must list at least one email when staging_access_gate is true. An empty list is a gate nobody can open."
  }

  validation {
    condition     = alltrue([for email in var.staging_access_users : can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", email))])
    error_message = "Each staging_access_users entry must be an email address."
  }
}

variable "staging_gate_origin_verify_version" {
  description = "Version of the staging access gate's origin-verify value. Raise it in env/staging.tfvars to generate a fresh value in SSM and recycle the gate authorizer in the same apply. Production has no gate and ignores it."
  type        = number
  default     = 1
  nullable    = false

  validation {
    condition     = var.staging_gate_origin_verify_version >= 1 && floor(var.staging_gate_origin_verify_version) == var.staging_gate_origin_verify_version
    error_message = "staging_gate_origin_verify_version must be a whole number of one or more."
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

variable "domain_name" {
  description = "Registered apex domain. Production serves the console on it and the API on api.<domain_name>; staging serves the same pair under staging.<domain_name> from a delegated child zone."
  type        = string
  default     = "flagvane.dev"
  nullable    = false

  validation {
    condition     = can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.domain_name))
    error_message = "domain_name must be a lowercase DNS name without a trailing dot, such as flagvane.dev."
  }
}

variable "apex_route53_zone_id" {
  description = "Hosted zone id of <domain_name> that the Route 53 Registrar created in the production account. Production imports it into the zone module instead of creating a second zone, because the registrar's NS records point at it."
  type        = string
  default     = "Z017559213X77H879LBBD"
  nullable    = false
}

variable "parent_route53_zone_id" {
  description = "Hosted zone id of <domain_name> in the production account. Staging writes the NS delegation for its child zone into it. Pushed to the staging workspace by WebbPulse-Platform."
  type        = string
  default     = null

  validation {
    condition     = var.environment != "staging" || var.parent_route53_zone_id != null
    error_message = "parent_route53_zone_id must be set in staging: the staging.<domain_name> zone is delegated from the parent zone owned by the production workspace. WebbPulse-Platform pushes it to the workspace."
  }
}

variable "route53_write_role_arn" {
  description = "IAM role in the production account assumed to write the NS delegation record into parent_route53_zone_id. Pushed to the staging workspace by WebbPulse-Platform; null means no cross-account provider is configured."
  type        = string
  default     = null

  validation {
    condition     = var.environment != "staging" || var.route53_write_role_arn != null
    error_message = "route53_write_role_arn must be set in staging: the NS delegation for staging.<domain_name> is written into the parent zone through that role. WebbPulse-Platform pushes it to the workspace."
  }
}

variable "route53_read_role_arn" {
  description = "Read-only counterpart of route53_write_role_arn, assumed instead of it during plans on the WebbPulse control plane. Pushed by WebbPulse-Platform next to the writer."
  type        = string
  default     = null

  validation {
    condition     = var.route53_write_role_arn == null || var.route53_read_role_arn != null
    error_message = "route53_read_role_arn must be set whenever route53_write_role_arn is: plans on the WebbPulse control plane assume the reader. WebbPulse-Platform pushes both to the workspace."
  }
}

variable "webbpulse_run_phase" {
  description = "Run phase the WebbPulse control plane exports as TF_VAR_webbpulse_run_phase: plan or apply. Plans assume route53_read_role_arn and applies route53_write_role_arn. Ephemeral so a saved plan never carries plan into its apply."
  type        = string
  default     = "apply"
  ephemeral   = true

  validation {
    condition     = contains(["plan", "apply"], var.webbpulse_run_phase)
    error_message = "webbpulse_run_phase must be plan or apply."
  }
}
