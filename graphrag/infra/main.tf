# RCnum on the shared EC2 host of AR6 Explorer (eu-central-1). This app owns its images, bucket, secrets and
# deploy role; the host itself (instance, data volume, Elastic IP, shared Caddy) belongs to the AR6 Explorer
# repository (IPCC_RAG, infra/), which this configuration only reads:
#   registry.tf  ECR repositories (kg, mcp, agent, web)
#   storage.tf   bucket for deploy bundles + settings and secrets in SSM Parameter Store (/rcnum/*)
#   iam.tf       its own policy on the host's instance role, and the GitHub OIDC deploy role
data "aws_caller_identity" "me" {}

data "aws_iam_role" "host" {
  name = var.host_instance_role
}

data "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"
}

locals {
  account_id   = data.aws_caller_identity.me.account_id
  registry     = "${local.account_id}.dkr.ecr.${var.region}.amazonaws.com"
  bucket       = "${var.project}-${local.account_id}" # read by the host's boot script (hosted_apps)
  param_prefix = "/${var.project}"
  services     = ["kg", "mcp", "agent", "web"]
  # "eu.anthropic.claude-haiku-4-5-..." -> "anthropic.claude-haiku-4-5-..."
  bedrock_model = replace(var.agent_model, "/^(eu|us|apac|global)\\./", "")
}
