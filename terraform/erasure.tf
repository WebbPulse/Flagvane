locals {
  lambda_api_erasure_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ListSnapshotVersions"
        Effect   = "Allow"
        Action   = ["s3:ListBucketVersions"]
        Resource = [module.snapshots_bucket.bucket_arn]
        Condition = {
          StringLike = { "s3:prefix" = ["${local.snapshot_key_prefix}/*"] }
        }
      },
      {
        Sid      = "DeleteSnapshotVersions"
        Effect   = "Allow"
        Action   = ["s3:DeleteObjectVersion"]
        Resource = ["${module.snapshots_bucket.bucket_arn}/${local.snapshot_key_prefix}/*"]
      },
      {
        Sid      = "InvalidateSnapshotCdn"
        Effect   = "Allow"
        Action   = ["cloudfront:CreateInvalidation", "cloudfront:GetInvalidation"]
        Resource = [aws_cloudfront_distribution.snapshots.arn]
      },
      {
        Sid      = "ScanFlagsTableForOrgItems"
        Effect   = "Allow"
        Action   = ["dynamodb:Scan"]
        Resource = [local.flags_table_arn]
      },
      {
        Sid      = "DeleteOrgSdkKeys"
        Effect   = "Allow"
        Action   = ["dynamodb:BatchWriteItem"]
        Resource = [local.sdk_keys_table_arn]
      },
    ]
  })
}

resource "aws_iam_role_policy" "lambda_api_erasure" {
  name   = "erase-deleted-orgs"
  role   = module.lambda_api.role_name
  policy = local.lambda_api_erasure_policy_json
}
