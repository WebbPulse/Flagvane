locals {
  github_subject_prefixes = [
    "repo:WebbPulse/Flagvane",
    "repo:WebbPulse@185014056/Flagvane@1489550319",
  ]

  github_deploy_branch = var.environment == "production" ? "main" : "staging"

  github_deploy_subjects = flatten([
    for prefix in local.github_subject_prefixes : [
      "${prefix}:environment:${var.environment}",
      "${prefix}:ref:refs/heads/${local.github_deploy_branch}",
    ]
  ])

  e2e_user_seed_policy_statements = var.environment == "staging" ? [
    {
      sid       = "SeedStagingE2eUser"
      actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:UpdateItem"]
      resources = [local.users_table_arn, "${local.users_table_arn}/index/email_lower-index"]
    },
    {
      sid       = "RotateStagingE2eUserPassword"
      actions   = ["dynamodb:GetItem", "dynamodb:PutItem"]
      resources = [module.identity.table_arns["credentials"]]
    },
  ] : []

  e2e_mint_policy_statements = local.ephemeral_users_enabled ? [
    {
      sid       = "MintStagingE2eAdminToken"
      actions   = ["kms:Sign", "kms:GetPublicKey"]
      resources = module.identity.signing_key_arns
    },
  ] : []

  mail_test_inbox_policy_statements = var.environment == "staging" ? [
    {
      sid       = "ReadStagingMailTestInbox"
      actions   = ["sts:AssumeRole", "sts:TagSession"]
      resources = ["arn:aws:iam::007773500034:role/webbpulse-mail-test-inbox-flagvane-staging"]
    },
  ] : []

  github_ci_subjects = flatten([
    for prefix in local.github_subject_prefixes : [
      "${prefix}:pull_request",
      "${prefix}:ref:refs/heads/staging",
      "${prefix}:ref:refs/heads/main",
    ]
  ])
}

module "github_actions_role" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/github-actions-role"
  version = "2.97.1"

  role_name        = "${local.prefix}-github-actions-deploy"
  role_description = "Deploys WebbPulse/Flagvane to ${var.environment}: uploads the API zip, publishes the function and moves its live alias, smokes it, and reads CodeArtifact for the build and the e2e suite."
  subjects         = local.github_deploy_subjects

  codeartifact_read = {}

  lambda_artifact_upload = {
    prefix = "lambda/${local.lambda_api_artifact_name}/"
  }

  spa_deploy = {
    bucket_arns       = [module.console.bucket_arn]
    distribution_arns = [module.console.distribution_arn]
  }

  policy_statements = concat(
    local.e2e_user_seed_policy_statements,
    local.e2e_mint_policy_statements,
    local.mail_test_inbox_policy_statements,
    flatten(module.staging_access_gate[*].ci_reader_policy_statements),
    module.api.e2e_reader_policy_statements,
  )
}

resource "aws_iam_role_policy_attachment" "github_actions_lambda_api_deploy" {
  role       = module.github_actions_role.role_name
  policy_arn = aws_iam_policy.lambda_api_deploy.arn
}

module "github_actions_ci_role" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/github-actions-role"
  version = "2.97.1"

  role_name        = "${local.prefix}-github-actions-ci"
  role_description = "Read only CodeArtifact access for pull request CI in WebbPulse/Flagvane. Deploy permissions live on the separate github-actions-deploy role."

  create_oidc_provider = false
  oidc_provider_arn    = module.github_actions_role.oidc_provider_arn

  subjects = local.github_ci_subjects

  codeartifact_read = {}
}
