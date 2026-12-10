locals {
  lambda_api_count = var.lambda_api_bootstrap_artifact == null ? 0 : 1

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
  count = local.lambda_api_count

  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/lambda-api"
  version = "2.51.0"

  name = local.prefix

  handler = "run.sh"

  artifact = {
    s3_bucket         = local.lambda_artifact_bucket
    s3_key            = var.lambda_api_bootstrap_artifact.s3_key
    s3_object_version = var.lambda_api_bootstrap_artifact.s3_object_version
    source_code_hash  = var.lambda_api_bootstrap_artifact.source_code_hash
  }

  deploy_artifact_s3_prefix = "lambda/${local.lambda_api_artifact_name}"

  description = "Flagvane ${var.environment} API"
  memory_size = 512
  timeout     = 29

  alias_name = local.lambda_api_alias

  environment_variables = {
    ENVIRONMENT     = var.environment
    SERVICE_NAME    = "flagvane-api"
    LOG_LEVEL       = "INFO"
    FLAGS_TABLE     = module.dynamodb.table_names["flags"]
    DIRECTORY_TABLE = module.dynamodb.table_names["directory"]
    SDK_KEYS_TABLE  = module.dynamodb.table_names["sdk_keys"]
  }

  api_role = {
    inline_policies = {
      tables = local.lambda_api_tables_policy_json
    }
  }

  warm_ping = false

  log_retention_days    = var.log_retention_days
  log_format            = "JSON"
  application_log_level = "INFO"
  system_log_level      = "INFO"
}

resource "aws_lambda_function_url" "api" {
  count = local.lambda_api_count

  function_name      = module.lambda_api[0].function_name
  qualifier          = module.lambda_api[0].alias_name
  authorization_type = "NONE"
  invoke_mode        = "BUFFERED"
}

resource "aws_lambda_permission" "api_function_url" {
  count = local.lambda_api_count

  statement_id           = "AllowPublicFunctionUrlInvoke"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = module.lambda_api[0].function_name
  qualifier              = module.lambda_api[0].alias_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "api_function_url_invoke" {
  count = local.lambda_api_count

  statement_id             = "AllowPublicInvokeThroughFunctionUrl"
  action                   = "lambda:InvokeFunction"
  function_name            = module.lambda_api[0].function_name
  qualifier                = module.lambda_api[0].alias_name
  principal                = "*"
  invoked_via_function_url = true
}

data "aws_iam_policy_document" "lambda_api_deploy" {
  count = local.lambda_api_count

  source_policy_documents = [module.lambda_api[0].deploy_policy_json]

  statement {
    sid       = "LambdaSmokeInvoke"
    actions   = ["lambda:InvokeFunction"]
    resources = ["arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${module.lambda_api[0].function_name}:${local.lambda_api_alias}"]
  }
}

resource "aws_iam_policy" "lambda_api_deploy" {
  count = local.lambda_api_count

  name        = "${local.prefix}-lambda-api-deploy"
  description = "Lets the Flagvane ${var.environment} deploy role publish the API function, move its live alias and smoke it. Attached by the plane that owns the deploy role."
  policy      = data.aws_iam_policy_document.lambda_api_deploy[0].json
}
