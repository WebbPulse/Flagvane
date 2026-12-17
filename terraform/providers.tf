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

provider "stripe" {
  api_key = var.stripe_api_key
}

provider "aws" {
  alias               = "us_east_1"
  region              = "us-east-1"
  allowed_account_ids = [local.account_ids[var.environment]]

  default_tags {
    tags = local.common_tags
  }

  ignore_tags {
    keys = ["awsApplication"]
  }
}

provider "aws" {
  alias  = "parent_dns"
  region = var.aws_region

  dynamic "assume_role" {
    for_each = var.route53_write_role_arn == null ? [] : [var.route53_write_role_arn]

    content {
      role_arn = var.webbpulse_run_phase == "plan" ? var.route53_read_role_arn : assume_role.value
    }
  }

  default_tags {
    tags = local.common_tags
  }

  ignore_tags {
    keys = ["awsApplication"]
  }
}
