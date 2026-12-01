output "github_variables" {
  description = "Repository variables for .github/workflows/graphrag-deploy.yml (Settings -> Secrets and variables -> Actions -> Variables)"
  value = {
    AWS_REGION          = var.region
    AWS_DEPLOY_ROLE_ARN = aws_iam_role.deploy.arn
    AWS_BUCKET          = aws_s3_bucket.app.id
    PUBLIC_URL          = "https://${var.site_address}"
  }
}

output "registry" {
  value = local.registry
}

output "url" {
  value = "https://${var.site_address}"
}
