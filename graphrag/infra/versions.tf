terraform {
  required_version = ">= 1.9"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Own state file, in the state bucket of the host (created by the AR6 Explorer repository):
  #   terraform init -backend-config="bucket=ipcc-rag-tfstate-<account id>" -backend-config="region=eu-central-1"
  backend "s3" {
    key          = "rcnum/terraform.tfstate"
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = var.project
      ManagedBy = "terraform"
    }
  }
}
