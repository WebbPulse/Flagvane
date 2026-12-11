locals {
  api_origin = one([for url in aws_lambda_function_url.api[*].function_url : trimsuffix(url, "/")])
}

module "console" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/spa-frontend"
  version = "2.64.0"

  name    = "${local.prefix}-console"
  comment = "Flagvane ${var.environment} console"

  security_headers = {
    content_security_policy = {
      mode        = "enforce"
      connect_src = compact([local.api_origin])
    }
  }
}

data "aws_iam_policy_document" "frontend_deploy" {
  statement {
    sid       = "ConsoleBucketList"
    actions   = ["s3:ListBucket"]
    resources = [module.console.bucket_arn]
  }

  statement {
    sid       = "ConsoleBucketSync"
    actions   = ["s3:DeleteObject", "s3:GetObject", "s3:PutObject"]
    resources = ["${module.console.bucket_arn}/*"]
  }

  statement {
    sid       = "ConsoleInvalidate"
    actions   = ["cloudfront:CreateInvalidation", "cloudfront:GetInvalidation"]
    resources = [module.console.distribution_arn]
  }
}

resource "aws_iam_policy" "frontend_deploy" {
  name        = "${local.prefix}-frontend-deploy"
  description = "Lets the Flagvane ${var.environment} deploy role sync the console build into its bucket and invalidate its CloudFront distribution."
  policy      = data.aws_iam_policy_document.frontend_deploy.json
}

resource "aws_iam_role_policy_attachment" "github_actions_frontend_deploy" {
  role       = module.github_actions_role.role_name
  policy_arn = aws_iam_policy.frontend_deploy.arn
}
