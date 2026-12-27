locals {
  lambda_artifact_bucket = "webbpulse-lambda-artifacts-${data.aws_caller_identity.current.account_id}-${var.aws_region}"

  lambda_api_artifact_name = "flagvane-api"

  lambda_api_alias = "live"

  flags_table_arn     = module.dynamodb.table_arns["flags"]
  directory_table_arn = module.dynamodb.table_arns["directory"]
  sdk_keys_table_arn  = module.dynamodb.table_arns["sdk_keys"]

  lambda_api_tables_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadWriteFlagsTable"
        Effect = "Allow"
        Action = [
          "dynamodb:BatchGetItem",
          "dynamodb:BatchWriteItem",
          "dynamodb:ConditionCheckItem",
          "dynamodb:DeleteItem",
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
          "dynamodb:TransactGetItems",
          "dynamodb:TransactWriteItems",
          "dynamodb:UpdateItem",
        ]
        Resource = [local.flags_table_arn, "${local.flags_table_arn}/index/*"]
      },
      {
        Sid    = "ReadWriteDirectoryTable"
        Effect = "Allow"
        Action = [
          "dynamodb:ConditionCheckItem",
          "dynamodb:DeleteItem",
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
          "dynamodb:UpdateItem",
        ]
        Resource = [local.directory_table_arn]
      },
      {
        Sid    = "ReadWriteSdkKeysTable"
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
          "dynamodb:UpdateItem",
        ]
        Resource = [local.sdk_keys_table_arn, "${local.sdk_keys_table_arn}/index/*"]
      },
    ]
  })
}

module "lambda_api" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/lambda-api"
  version = "2.95.2"

  name = local.prefix

  handler = "run.sh"

  artifact = {
    s3_bucket = local.lambda_artifact_bucket
    s3_key    = "lambda/${local.lambda_api_artifact_name}/bootstrap.zip"
  }

  deploy_artifact_s3_prefix = "lambda/${local.lambda_api_artifact_name}"

  description = "Flagvane ${var.environment} API"
  timeout     = 29

  alias_name = local.lambda_api_alias

  environment_variables = merge({
    ENVIRONMENT     = var.environment
    SERVICE_NAME    = "flagvane-api"
    LOG_LEVEL       = "INFO"
    FLAGS_TABLE     = module.dynamodb.table_names["flags"]
    DIRECTORY_TABLE = module.dynamodb.table_names["directory"]
    SDK_KEYS_TABLE  = module.dynamodb.table_names["sdk_keys"]

    RATE_LIMITS_TABLE = module.dynamodb.table_names["rate-limits"]

    CORS_ALLOW_ORIGINS = join(",", local.console_origins)

    SNAPSHOT_BUCKET          = module.snapshots_bucket.bucket
    SNAPSHOT_CDN_URL         = "https://${aws_route53_record.cdn["A"].fqdn}"
    SNAPSHOT_DISTRIBUTION_ID = aws_cloudfront_distribution.snapshots.id

    STRIPE_API_KEY_PARAMETER        = local.stripe_api_key_parameter_name
    STRIPE_WEBHOOK_SECRET_PARAMETER = local.stripe_webhook_secret_parameter_name

    KEK_STORE_TABLE = module.tenant_foundation.key_store_table_name
    TENANT_CMK_ARN  = module.tenant_foundation.pooled_key_arn
  }, local.identity_lambda_environment)

  api_role = {
    inline_policies = {
      tables = local.lambda_api_tables_policy_json
    }
  }

  workers = local.lambda_workers

  log_retention_days    = var.log_retention_days
  log_format            = "JSON"
  application_log_level = "INFO"
  system_log_level      = "INFO"
}

data "aws_iam_policy_document" "lambda_api_deploy" {
  source_policy_documents = [module.lambda_api.deploy_policy_json]

  statement {
    sid       = "LambdaSmokeInvoke"
    actions   = ["lambda:InvokeFunction"]
    resources = ["arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${module.lambda_api.function_name}:${local.lambda_api_alias}"]
  }
}

resource "aws_iam_policy" "lambda_api_deploy" {
  name        = "${local.prefix}-lambda-api-deploy"
  description = "Lets the Flagvane ${var.environment} deploy role publish the API function, move its live alias and smoke it. Attached by the plane that owns the deploy role."
  policy      = data.aws_iam_policy_document.lambda_api_deploy.json
}
