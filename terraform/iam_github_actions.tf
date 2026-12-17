locals {
  artifacts_account_id = "432410731887"

  codeartifact_domain = "webbpulse"

  codeartifact_domain_arn = "arn:aws:codeartifact:${var.aws_region}:${local.artifacts_account_id}:domain/${local.codeartifact_domain}"

  codeartifact_repository_arns = [
    for repository in ["npm", "npm-store", "pypi-store", "python", "shared"] :
    "arn:aws:codeartifact:${var.aws_region}:${local.artifacts_account_id}:repository/${local.codeartifact_domain}/${repository}"
  ]

  codeartifact_package_arns = [
    for repository in ["npm", "npm-store", "pypi-store", "python", "shared"] :
    "arn:aws:codeartifact:${var.aws_region}:${local.artifacts_account_id}:package/${local.codeartifact_domain}/${repository}/*"
  ]

  lambda_artifact_bucket_arn = "arn:aws:s3:::${local.lambda_artifact_bucket}"

  codeartifact_read_policy_statements = [
    {
      sid       = "CodeArtifactToken"
      actions   = ["codeartifact:GetAuthorizationToken"]
      resources = [local.codeartifact_domain_arn]
    },
    {
      sid = "CodeArtifactRead"
      actions = [
        "codeartifact:DescribePackageVersion",
        "codeartifact:DescribeRepository",
        "codeartifact:GetPackageVersionAsset",
        "codeartifact:GetPackageVersionReadme",
        "codeartifact:GetRepositoryEndpoint",
        "codeartifact:ListPackageVersionAssets",
        "codeartifact:ListPackageVersionDependencies",
        "codeartifact:ListPackageVersions",
        "codeartifact:ListPackages",
        "codeartifact:ReadFromRepository",
      ]
      resources = concat(local.codeartifact_repository_arns, local.codeartifact_package_arns)
    },
    {
      sid       = "CodeArtifactBearerToken"
      actions   = ["sts:GetServiceBearerToken"]
      resources = ["*"]
      condition = {
        StringEquals = {
          "sts:AWSServiceName" = ["codeartifact.amazonaws.com"]
        }
      }
    },
  ]
}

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
  version = "2.83.0"

  role_name        = "${local.prefix}-github-actions-deploy"
  role_description = "Deploys WebbPulse/Flagvane to ${var.environment}: uploads the API zip, publishes the function and moves its live alias, smokes it, and reads CodeArtifact for the build and the e2e suite."
  subjects         = local.github_deploy_subjects

  policy_statements = concat(
    [
      {
        sid       = "LambdaArtifactObjects"
        actions   = ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject"]
        resources = ["${local.lambda_artifact_bucket_arn}/lambda/${local.lambda_api_artifact_name}/*"]
      },
      {
        sid       = "LambdaArtifactList"
        actions   = ["s3:ListBucket"]
        resources = [local.lambda_artifact_bucket_arn]
      },
    ],
    local.codeartifact_read_policy_statements,
    local.e2e_user_seed_policy_statements,
    flatten(module.staging_access_gate[*].ci_reader_policy_statements),
  )
}

resource "aws_iam_role_policy_attachment" "github_actions_lambda_api_deploy" {
  role       = module.github_actions_role.role_name
  policy_arn = aws_iam_policy.lambda_api_deploy.arn
}

module "github_actions_ci_role" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/github-actions-role"
  version = "2.83.0"

  role_name        = "${local.prefix}-github-actions-ci"
  role_description = "Read only CodeArtifact access for pull request CI in WebbPulse/Flagvane. Deploy permissions live on the separate github-actions-deploy role."

  create_oidc_provider = false
  oidc_provider_arn    = module.github_actions_role.oidc_provider_arn

  subjects = local.github_ci_subjects

  inline_policy_name = "codeartifact-read"

  policy_statements = local.codeartifact_read_policy_statements
}
