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
  description = "Name of the API Lambda function."
  value       = module.lambda_api.function_name
}

output "api_url" {
  description = "Base URL of the API without a trailing slash, the E2E_API_BASE_URL Environment variable: the HTTP API's execute-api endpoint in production, api.<domain> in staging, where the staging access gate can turn the execute-api endpoint off."
  value       = local.api_url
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
  description = "Function name to the aliases the deploy job moves, the LAMBDA_DEPLOY_TARGETS Environment variable."
  value       = module.lambda_api.deploy_targets
}

output "lambda_api_deploy_policy_arn" {
  description = "ARN of the managed policy the deploy role needs to publish and smoke the API."
  value       = aws_iam_policy.lambda_api_deploy.arn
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
  description = "SSM SecureString holding the Stripe webhook signing secret, which the webhook handler reads. The endpoint is registered in the Stripe dashboard and its secret put here out of band, so it never enters Terraform state. Null while stripe_billing_enabled is false."
  value       = var.stripe_billing_enabled ? local.stripe_webhook_secret_parameter_name : null
}

output "frontend_url" {
  description = "Public URL of the console, the E2E_WEB_BASE_URL Environment variable: the CloudFront default hostname in production, the environment's own domain in staging, where the staging access gate's cookies are scoped. console_custom_url is always the console on the environment's own domain."
  value       = local.console_url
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
  description = "API base URL the console is built against, without a trailing slash, the VITE_API_BASE_URL Environment variable. Always equal to api_url."
  value       = local.api_url
}

output "frontend_deploy_policy_arn" {
  description = "ARN of the github-actions-role spa_deploy preset policy that lets the deploy role sync the console bucket and invalidate its distribution. The module attaches it to the github-actions-deploy role."
  value       = module.github_actions_role.managed_policy_arns["spa_deploy"]
}

output "identity_audience" {
  description = "The aud claim the HTTP API's JWT authorizer requires on /v1/orgs and /me routes. The identity issuer stamps exactly this on the access tokens it mints for Flagvane."
  value       = local.identity_audience
}

output "identity_jwt_authorizer_id" {
  description = "Id of the HTTP API's JWT authorizer, null while identity_jwt_enabled is false."
  value       = module.api.identity_jwt_authorizer_id
}

output "identity_issuer" {
  description = "The identity issuer: IDENTITY_ISSUER on the function, the iss claim and the JWT authorizer's issuer. Check it with curl <issuer>/.well-known/openid-configuration."
  value       = local.identity_issuer
}

output "identity_signing_key_arns" {
  description = "The KMS identity signing keys, active signer first."
  value       = module.identity.signing_key_arns
}

output "identity_signing_key_alias" {
  description = "Alias of the active identity signing key. On staging it is the E2E_KMS_KEY_ID the e2e suite signs its admin token with."
  value       = module.identity.signing_key_alias
}

output "identity_table_names" {
  description = "Logical name to physical name for the identity module's tables, for a reviewer checking an apply. The function derives the same names from IDENTITY_TABLE_PREFIX."
  value       = module.identity.table_names
}

output "ses_configuration_set_name" {
  description = "SES configuration set the identity emails are sent through."
  value       = module.ses.configuration_set_name
}

output "snapshot_bucket_name" {
  description = "Name of the S3 bucket the API publishes config snapshots to."
  value       = module.snapshots_bucket.bucket
}

output "snapshot_cdn_url" {
  description = "Base URL SDKs fetch config snapshots from: the cdn.<domain> alias of the snapshots CloudFront distribution, without a trailing slash."
  value       = "https://${aws_route53_record.cdn["A"].fqdn}"
}

output "route53_zone_id" {
  description = "Hosted zone of the environment's domain: the apex in production, the delegated staging.<domain_name> child in staging."
  value       = module.zone.zone_id
}

output "route53_name_servers" {
  description = "Name servers of the environment's hosted zone; in staging they are what the parent-zone NS delegation points at."
  value       = module.zone.name_servers
}

output "api_custom_url" {
  description = "Public URL of the API on the environment's own domain, api.<domain>."
  value       = "https://${local.api_domain_name}"
}

output "console_custom_url" {
  description = "Public URL of the console on the environment's own domain."
  value       = module.console.frontend_url
}

output "staging_access_gate_ssm_parameter_name" {
  description = "SSM SecureString holding the staging access gate's origin-verify secret, the E2E_GATE_SSM_PARAMETER Environment variable. Null wherever the gate is off, which includes production."
  value       = one(module.staging_access_gate[*].origin_verify_ssm_parameter_name)
}

output "e2e_gate_signing_key_ssm_parameter_name" {
  description = "SSM SecureString holding the private key the e2e suite signs CloudFront gate cookies with, the E2E_GATE_SIGNING_KEY_SSM_PARAMETER Environment variable. Null wherever the gate is off."
  value       = one(module.staging_access_gate[*].signing_key_ssm_parameter_name)
}

output "e2e_gate_key_pair_id" {
  description = "CloudFront public key id matching the gate signing key, the E2E_GATE_KEY_PAIR_ID Environment variable. Null wherever the gate is off."
  value       = one(module.staging_access_gate[*].signing_key_pair_id)
}

output "e2e_gate_cookie_domain" {
  description = "Domain the staging access gate's cookies are scoped to, the E2E_GATE_COOKIE_DOMAIN Environment variable. Null wherever the gate is off."
  value       = one(module.staging_access_gate[*].cookie_domain)
}

output "staging_access_gate_hosted_ui" {
  description = "Cognito hosted UI domain the staging access gate signs people in through. Null wherever the gate is off."
  value       = one(module.staging_access_gate[*].hosted_ui_domain)
}

output "staging_access_gate_user_pool_id" {
  description = "Cognito user pool holding the staging access gate's invited users. Null wherever the gate is off."
  value       = one(module.staging_access_gate[*].user_pool_id)
}

output "e2e_identity_route_keys" {
  description = "JSON array of the METHOD /path route keys on which the staging access gate also demands an identity access token, the E2E_IDENTITY_ROUTE_KEYS Environment variable. Null wherever the gate is off."
  value       = length(module.staging_access_gate) == 0 ? null : jsonencode(module.staging_access_gate[0].identity_jwt_route_keys)
}

output "tenant_cmk_arn" {
  description = "ARN of the shared tenant KMS key that wraps every org's KEK."
  value       = module.tenant_foundation.pooled_key_arn
}

output "kek_store_table_name" {
  description = "Name of the key-store table holding each org's wrapped KEK; deleting an org's items crypto-shreds it."
  value       = module.tenant_foundation.key_store_table_name
}
