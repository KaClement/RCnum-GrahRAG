# --- on the shared host ---------------------------------------------------------------------------------
# Its own policy on the host's instance role (the role belongs to AR6 Explorer's Terraform): this app's
# settings, its bucket, and the Bedrock model. Pulling the images is already allowed (ECR read-only policy).
# Every container on the host can use this role (IMDS hop limit 2): keep it to what the app needs.
data "aws_iam_policy_document" "host" {
  statement {
    actions = ["ssm:GetParametersByPath", "ssm:GetParameters", "ssm:GetParameter"]
    resources = [
      "arn:aws:ssm:${var.region}:${local.account_id}:parameter${local.param_prefix}",
      "arn:aws:ssm:${var.region}:${local.account_id}:parameter${local.param_prefix}/*",
    ]
  }
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.app.arn]
  }
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.app.arn}/deploy/*"]
  }
  # The EU inference profile routes each call to one of several regions, hence the region wildcard
  statement {
    actions = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = [
      "arn:aws:bedrock:${var.region}:${local.account_id}:inference-profile/${var.agent_model}",
      "arn:aws:bedrock:*::foundation-model/${local.bedrock_model}",
    ]
  }
}

resource "aws_iam_role_policy" "host" {
  name   = "${var.project}-runtime"
  role   = data.aws_iam_role.host.name
  policy = data.aws_iam_policy_document.host.json
}

# --- GitHub Actions deploy (OIDC, no stored keys) -----------------------------------------------------
# Only runs in this repository's "production" environment can assume it (restrict that environment to main).
data "aws_iam_policy_document" "github_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [data.aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["${var.github_oidc_sub_prefix}:environment:production"]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name               = "${var.project}-github-deploy"
  assume_role_policy = data.aws_iam_policy_document.github_trust.json
}

# Push the mcp/agent/web images, upload the bundle, run deploy.sh on the host
data "aws_iam_policy_document" "deploy" {
  statement {
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    actions = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload",
      "ecr:DescribeImages", "ecr:GetDownloadUrlForLayer", "ecr:InitiateLayerUpload", "ecr:PutImage",
    "ecr:UploadLayerPart"]
    resources = [for k in ["mcp", "agent", "web"] : aws_ecr_repository.app[k].arn]
  }
  statement {
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.app.arn}/deploy/*"]
  }
  statement {
    actions   = ["ssm:SendCommand"]
    resources = ["arn:aws:ssm:${var.region}::document/AWS-RunShellScript"]
  }
  statement {
    actions   = ["ssm:SendCommand"]
    resources = ["arn:aws:ec2:${var.region}:${local.account_id}:instance/*"]
    condition {
      test     = "StringEquals"
      variable = "ssm:resourceTag/Project"
      values   = [var.host_project_tag]
    }
  }
  statement {
    actions   = ["ssm:GetCommandInvocation", "ec2:DescribeInstances"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "deploy" {
  name   = "deploy"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}
