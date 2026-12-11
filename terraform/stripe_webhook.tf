locals {
  stripe_parameter_prefix = "/flag/${var.environment}/stripe"

  stripe_api_key_parameter_name        = "${local.stripe_parameter_prefix}/api-key"
  stripe_webhook_secret_parameter_name = "${local.stripe_parameter_prefix}/webhook-signing-secret"

  stripe_parameter_arn_prefix = "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter"

  lambda_api_stripe_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadStripeParameters"
        Effect = "Allow"
        Action = ["ssm:GetParameter"]
        Resource = [
          "${local.stripe_parameter_arn_prefix}${local.stripe_api_key_parameter_name}",
          "${local.stripe_parameter_arn_prefix}${local.stripe_webhook_secret_parameter_name}",
        ]
      },
    ]
  })
}

resource "aws_iam_role_policy" "lambda_api_stripe" {
  count = local.lambda_api_count

  name   = "stripe-webhook-parameters"
  role   = module.lambda_api[0].role_name
  policy = local.lambda_api_stripe_policy_json
}
