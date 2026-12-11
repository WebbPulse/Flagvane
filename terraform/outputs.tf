output "flags_table_name" {
  description = "Name of the DynamoDB single table holding every tenant's flags."
  value       = module.dynamodb.table_names["flags"]
}

output "flags_table_arn" {
  description = "ARN of the DynamoDB single table holding every tenant's flags."
  value       = module.dynamodb.table_arns["flags"]
}

output "directory_table_arn" {
  description = "ARN of the DynamoDB org directory table: orgs, slugs and the user-to-org membership mirror."
  value       = module.dynamodb.table_arns["directory"]
}

output "api_function_name" {
  description = "Name of the API Lambda function, null until lambda_api_bootstrap_artifact is set."
  value       = one(module.lambda_api[*].function_name)
}

output "api_url" {
  description = "Base URL of the API's HTTP API, without a trailing slash, the E2E_API_BASE_URL Environment variable. Null until lambda_api_bootstrap_artifact is set."
  value       = one(module.api[*].api_url)
}

output "github_actions_role_arn" {
  description = "IAM role ARN the deploy workflows assume through GitHub OIDC. Set it as the AWS_DEPLOY_ROLE_ARN variable of this workspace's GitHub Environment."
  value       = module.github_actions_role.role_arn
}

output "github_actions_ci_role_arn" {
  description = "IAM role ARN for pull request CI: read only CodeArtifact access, no deploy permissions. Set it as the CI_AWS_ROLE_ARN repository variable, taking the staging workspace's value."
  value       = module.github_actions_ci_role.role_arn
}

output "lambda_deploy_targets" {
  description = "Function name to the aliases the deploy job moves, the LAMBDA_DEPLOY_TARGETS Environment variable. Empty until lambda_api_bootstrap_artifact is set."
  value       = try(module.lambda_api[0].deploy_targets, {})
}

output "lambda_api_deploy_policy_arn" {
  description = "ARN of the managed policy the deploy role needs to publish and smoke the API. Null until lambda_api_bootstrap_artifact is set."
  value       = one(aws_iam_policy.lambda_api_deploy[*].arn)
}

output "sdk_keys_table_arn" {
  description = "ARN of the DynamoDB table holding SDK key hashes, keyed by hash, with user and tenant indexes."
  value       = module.dynamodb.table_arns["sdk_keys"]
}

output "stripe_price_lookup_keys" {
  description = "Lookup keys of Flagvane's Stripe prices, by catalogue key, for the backend's find_price_id. Null while stripe_billing_enabled is false."
  value       = one(module.stripe_billing[*].price_lookup_keys)
}

output "stripe_meter_event_names" {
  description = "Event names the backend reports usage under, by meter key. Null while stripe_billing_enabled is false."
  value       = one(module.stripe_billing[*].meter_event_names)
}

output "stripe_portal_configuration_id" {
  description = "Customer portal configuration id to pass when creating portal sessions. Null while stripe_billing_enabled is false."
  value       = one(module.stripe_billing[*].portal_configuration_id)
}

output "stripe_webhook_secret_parameter_name" {
  description = "SSM SecureString holding the Stripe webhook signing secret, which the webhook handler reads. Null while stripe_billing_enabled is false."
  value       = one(module.stripe_billing[*].webhook_secret_parameter_name)
}

output "frontend_url" {
  description = "Public URL of the console: its CloudFront distribution's default hostname until a custom domain is attached."
  value       = module.console.frontend_url
}

output "frontend_bucket" {
  description = "S3 bucket the console deploy syncs the build into, the FRONTEND_S3_BUCKET Environment variable."
  value       = module.console.bucket_name
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution serving the console, the CLOUDFRONT_DISTRIBUTION_ID Environment variable."
  value       = module.console.distribution_id
}

output "frontend_api_base_url" {
  description = "API base URL the console is built against, without a trailing slash, the VITE_API_BASE_URL Environment variable. Null until lambda_api_bootstrap_artifact is set."
  value       = one(module.api[*].api_url)
}

output "frontend_deploy_policy_arn" {
  description = "ARN of the managed policy that lets the deploy role sync the console bucket and invalidate its distribution. This workspace attaches it to the github-actions-deploy role."
  value       = aws_iam_policy.frontend_deploy.arn
}

output "identity_audience" {
  description = "The aud claim the HTTP API's JWT authorizer requires on /v1/orgs and /me routes. The identity issuer stamps exactly this on the access tokens it mints for Flagvane."
  value       = local.identity_audience
}

output "identity_jwt_authorizer_id" {
  description = "Id of the HTTP API's JWT authorizer, null while identity_jwt_enabled is false or lambda_api_bootstrap_artifact is unset."
  value       = one(module.api[*].identity_jwt_authorizer_id)
}

output "identity_issuer" {
  description = "The identity issuer: IDENTITY_ISSUER on the function, the iss claim and the JWT authorizer's issuer. Null until lambda_api_bootstrap_artifact is set. Check it with curl <issuer>/.well-known/openid-configuration."
  value       = local.identity_issuer
}

output "identity_signing_key_arns" {
  description = "The KMS identity signing keys, active signer first. Null until lambda_api_bootstrap_artifact is set."
  value       = one(module.identity[*].signing_key_arns)
}

output "identity_table_names" {
  description = "Logical name to physical name for the identity module's tables, for a reviewer checking an apply. The function derives the same names from IDENTITY_TABLE_PREFIX."
  value       = one(module.identity[*].table_names)
}

output "ses_configuration_set_name" {
  description = "SES configuration set the identity emails are sent through."
  value       = module.ses.configuration_set_name
}
