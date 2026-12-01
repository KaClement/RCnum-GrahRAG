# Private bucket:
#   deploy/bundles/<tag>/   compose file, deploy script and Caddy site of each release (deploy workflow)
#   deploy/current          tag of the release in service (read by the host when a new instance boots)
resource "aws_s3_bucket" "app" {
  bucket = local.bucket
}

resource "aws_s3_bucket_public_access_block" "app" {
  bucket                  = aws_s3_bucket.app.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "app" {
  bucket = aws_s3_bucket.app.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "app" {
  bucket = aws_s3_bucket.app.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Settings and secrets, written by deploy.sh to the root-only /opt/rcnum/.env (/rcnum/mcp_api_key -> MCP_API_KEY)
resource "random_password" "mcp_api_key" {
  length  = 48
  special = false
}

resource "aws_ssm_parameter" "mcp_api_key" {
  name  = "${local.param_prefix}/mcp_api_key"
  type  = "SecureString"
  value = random_password.mcp_api_key.result
}

resource "aws_ssm_parameter" "setting" {
  for_each = { site_address = var.site_address, agent_model = var.agent_model }
  name     = "${local.param_prefix}/${each.key}"
  type     = "String"
  value    = each.value
}

# Knowledge-graph release served by the kg container, set by `make kg-push-aws` after pushing its image
resource "aws_ssm_parameter" "kg_release" {
  name  = "${local.param_prefix}/kg_release"
  type  = "String"
  value = "set-me"
  lifecycle {
    ignore_changes = [value]
  }
}
