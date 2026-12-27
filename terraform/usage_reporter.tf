locals {
  usage_reporter_key = "usage-reporter"

  lambda_workers = {
    (local.usage_reporter_key) = {
      handler     = "app.usage_reporter.handler"
      memory_size = 512
      timeout     = 300
      description = "Flagvane ${var.environment} usage reporter: sends each metered org's hourly flag evaluations to Stripe"
    }
    (local.erasure_sweep_key) = {
      handler     = "app.erasure_sweep.handler"
      memory_size = 512
      timeout     = 900
      description = "Flagvane ${var.environment} erasure sweep: finishes erasing deleted orgs whose purge failed"
    }
  }

  usage_reporter_function_name = module.lambda_api.workers[local.usage_reporter_key].function_name

  usage_reporter_tables_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadUsageCounters"
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:Query"]
        Resource = [local.flags_table_arn]
      },
      {
        Sid    = "ReadBillingWriteReportProgress"
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
          "dynamodb:UpdateItem",
        ]
        Resource = [local.directory_table_arn]
      },
    ]
  })

  usage_reporter_stripe_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadStripeApiKey"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = ["${local.stripe_parameter_arn_prefix}${local.stripe_api_key_parameter_name}"]
      },
    ]
  })
}

resource "aws_iam_role_policy" "usage_reporter_tables" {
  name   = "usage-reporter-tables"
  role   = module.lambda_api.worker_role_name
  policy = local.usage_reporter_tables_policy_json
}

resource "aws_iam_role_policy" "usage_reporter_stripe" {
  name   = "stripe-api-key"
  role   = module.lambda_api.worker_role_name
  policy = local.usage_reporter_stripe_policy_json
}

resource "aws_cloudwatch_event_rule" "usage_reporter" {
  name                = "${local.prefix}-usage-reporter"
  description         = "Runs the Flagvane ${var.environment} usage reporter at a quarter past every hour."
  schedule_expression = "cron(15 * * * ? *)"
}

resource "aws_cloudwatch_event_target" "usage_reporter" {
  rule  = aws_cloudwatch_event_rule.usage_reporter.name
  arn   = module.lambda_api.workers[local.usage_reporter_key].alias_arn
  input = jsonencode({})
}

resource "aws_lambda_permission" "usage_reporter" {
  statement_id  = "AllowUsageReporterSchedule"
  action        = "lambda:InvokeFunction"
  function_name = local.usage_reporter_function_name
  qualifier     = local.lambda_api_alias
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.usage_reporter.arn
}
