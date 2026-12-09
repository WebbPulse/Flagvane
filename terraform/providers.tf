provider "aws" {
  region              = var.aws_region
  allowed_account_ids = [local.account_ids[var.environment]]

  default_tags {
    tags = local.common_tags
  }

  ignore_tags {
    keys = ["awsApplication"]
  }
}
