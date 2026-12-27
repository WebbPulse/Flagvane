locals {
  erasure_sweep_key = "erasure-sweep"

  erasure_sweep_function_name = module.lambda_api.workers[local.erasure_sweep_key].function_name

  erasure_sweep_tables_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "SweepPendingErasuresAndDeleteOrgItems"
        Effect = "Allow"
        Action = [
          "dynamodb:BatchWriteItem",
          "dynamodb:DeleteItem",
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
        ]
        Resource = [local.flags_table_arn]
      },
      {
        Sid      = "FindOrgSdkKeys"
        Effect   = "Allow"
        Action   = ["dynamodb:Query"]
        Resource = ["${local.sdk_keys_table_arn}/index/*"]
      },
      {
        Sid      = "ReadOrgStatusAndBackfillDeletedOrgs"
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:Scan"]
        Resource = [local.directory_table_arn]
      },
    ]
  })
}

resource "aws_iam_role_policy" "erasure_sweep_erasure" {
  name   = "erase-deleted-orgs"
  role   = module.lambda_api.worker_role_name
  policy = local.lambda_api_erasure_policy_json
}

resource "aws_iam_role_policy" "erasure_sweep_tables" {
  name   = "erasure-sweep-tables"
  role   = module.lambda_api.worker_role_name
  policy = local.erasure_sweep_tables_policy_json
}

resource "aws_cloudwatch_event_rule" "erasure_sweep" {
  name                = "${local.prefix}-erasure-sweep"
  description         = "Runs the Flagvane ${var.environment} erasure sweep once a day at 04:30 UTC."
  schedule_expression = "cron(30 4 * * ? *)"
}

resource "aws_cloudwatch_event_target" "erasure_sweep" {
  rule  = aws_cloudwatch_event_rule.erasure_sweep.name
  arn   = module.lambda_api.workers[local.erasure_sweep_key].alias_arn
  input = jsonencode({})
}

resource "aws_lambda_permission" "erasure_sweep" {
  statement_id  = "AllowErasureSweepSchedule"
  action        = "lambda:InvokeFunction"
  function_name = local.erasure_sweep_function_name
  qualifier     = local.lambda_api_alias
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.erasure_sweep.arn
}
