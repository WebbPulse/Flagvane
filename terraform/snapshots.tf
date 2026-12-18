locals {
  snapshot_key_prefix = "snapshots/v1"

  snapshot_history_tag = {
    flagvane-snapshot = "history"
  }

  snapshot_cors_headers = ["If-None-Match"]

  snapshot_expose_headers = ["ETag"]

  managed_cors_s3_origin_request_policy_id = "88a5eaf4-2fd4-4709-b370-b4c650ea3fcf"

  lambda_api_snapshots_policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "PublishSnapshots"
      Effect   = "Allow"
      Action   = ["s3:PutObject", "s3:PutObjectTagging", "s3:DeleteObject"]
      Resource = ["${module.snapshots_bucket.bucket_arn}/${local.snapshot_key_prefix}/*"]
    }]
  })
}

module "snapshots_bucket" {
  source  = "terraform.webbpulse.com/WebbPulse/platform-modules/aws//modules/s3-bucket"
  version = "2.83.0"

  bucket            = "${local.prefix}-snapshots"
  versioning_status = "Suspended"

  extra_policy_statements = [{
    Sid       = "CloudFrontReadsSnapshots"
    Effect    = "Allow"
    Principal = { Service = "cloudfront.amazonaws.com" }
    Action    = "s3:GetObject"
    Resource  = "arn:aws:s3:::${local.prefix}-snapshots/${local.snapshot_key_prefix}/*"
    Condition = {
      StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.snapshots.arn }
    }
  }]

  lifecycle_rules = {
    expire-snapshot-history = {
      prefix          = "${local.snapshot_key_prefix}/"
      tags            = local.snapshot_history_tag
      expiration_days = 30
    }
    clean-up-uploads-and-markers = {
      abort_incomplete_multipart_upload_days = 1
      expired_object_delete_marker           = true
    }
  }

  cors_rules = [{
    id              = "sdk-reads"
    allowed_methods = ["GET", "HEAD"]
    allowed_origins = ["*"]
    allowed_headers = local.snapshot_cors_headers
    expose_headers  = local.snapshot_expose_headers
    max_age_seconds = 86400
  }]

  tags = local.common_tags
}

resource "aws_cloudfront_origin_access_control" "snapshots" {
  name                              = "${local.prefix}-snapshots"
  description                       = "CloudFront reads Flagvane config snapshots from S3."
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_cache_policy" "snapshots" {
  name        = "${local.prefix}-snapshots"
  comment     = "Honour the publisher's Cache-Control: latest.json for seconds, content-addressed copies for a year."
  min_ttl     = 0
  default_ttl = 10
  max_ttl     = 31536000

  parameters_in_cache_key_and_forwarded_to_origin {
    enable_accept_encoding_brotli = true
    enable_accept_encoding_gzip   = true

    cookies_config {
      cookie_behavior = "none"
    }

    headers_config {
      header_behavior = "none"
    }

    query_strings_config {
      query_string_behavior = "none"
    }
  }
}

resource "aws_cloudfront_response_headers_policy" "snapshots" {
  name    = "${local.prefix}-snapshots"
  comment = "CORS for browser SDKs on every cached snapshot, whatever Origin the first reader sent."

  cors_config {
    access_control_allow_credentials = false
    access_control_max_age_sec       = 86400
    origin_override                  = true

    access_control_allow_headers {
      items = local.snapshot_cors_headers
    }

    access_control_allow_methods {
      items = ["GET", "HEAD", "OPTIONS"]
    }

    access_control_allow_origins {
      items = ["*"]
    }

    access_control_expose_headers {
      items = local.snapshot_expose_headers
    }
  }

  security_headers_config {
    content_type_options {
      override = true
    }
  }
}

resource "aws_cloudfront_distribution" "snapshots" {
  enabled         = true
  is_ipv6_enabled = true
  http_version    = "http2and3"
  comment         = "${local.prefix} config snapshots for SDKs"
  price_class     = "PriceClass_100"
  aliases         = [local.cdn_domain_name]

  origin {
    origin_id                = "snapshots"
    domain_name              = module.snapshots_bucket.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.snapshots.id
  }

  default_cache_behavior {
    target_origin_id           = "snapshots"
    viewer_protocol_policy     = "https-only"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = aws_cloudfront_cache_policy.snapshots.id
    origin_request_policy_id   = local.managed_cors_s3_origin_request_policy_id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.snapshots.id
  }

  custom_error_response {
    error_code            = 403
    error_caching_min_ttl = 0
  }

  custom_error_response {
    error_code            = 404
    error_caching_min_ttl = 0
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    acm_certificate_arn      = module.cdn_certificate.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }

  tags = local.common_tags
}

resource "aws_iam_role_policy" "lambda_api_snapshots" {
  name   = "publish-config-snapshots"
  role   = module.lambda_api.role_name
  policy = local.lambda_api_snapshots_policy_json
}
