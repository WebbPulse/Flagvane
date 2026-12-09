variable "aws_region" {
  description = "AWS region every Flagvane resource is created in."
  type        = string
  default     = "us-west-2"

  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]$", var.aws_region))
    error_message = "aws_region must be an AWS region name such as us-west-2."
  }
}

variable "environment" {
  description = "Deployment this workspace manages, staging or production. Set by the workspace's env/<environment>.tfvars; it selects the AWS account the provider may touch and prefixes every resource name."
  type        = string

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "lambda_api_bootstrap_artifact" {
  description = "The zip the lambda-api function is created from, as the python-lambda-zip job in deploy-backend.yml uploaded it to this account's Platform artifact bucket under lambda/flagvane-api/. s3_key is its s3-key output (lambda/flagvane-api/bootstrap.zip for the seeded object), s3_object_version and source_code_hash the matching outputs. CreateFunction reads the object, so it must exist before the apply that first sets this. Null, the default, creates no lambda-api resource at all. Once the function exists the deploy workflow owns its code, so this value never needs changing again."
  type = object({
    s3_key            = string
    s3_object_version = optional(string)
    source_code_hash  = optional(string)
  })
  default = null

  validation {
    condition     = var.lambda_api_bootstrap_artifact == null || can(regex("^lambda/flagvane-api/[^/]+\\.zip$", try(var.lambda_api_bootstrap_artifact.s3_key, "")))
    error_message = "lambda_api_bootstrap_artifact.s3_key must be lambda/flagvane-api/<name>.zip, the s3-key output of the zip job in deploy-backend.yml."
  }
}

variable "log_retention_days" {
  description = "Days the API function's CloudWatch log group keeps events."
  type        = number
  default     = 14

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365], var.log_retention_days)
    error_message = "log_retention_days must be a CloudWatch Logs retention value between 1 and 365 days."
  }
}
