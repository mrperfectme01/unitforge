terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.60" }
  }
  # State lives in S3 (bucket passed with -backend-config, see backend.hcl.example).
  # S3-native locking (use_lockfile) needs Terraform >= 1.10; DynamoDB locking is not required.
  backend "s3" {
    key          = "unitforge/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "unitforge", ManagedBy = "terraform", Environment = var.environment }
  }
}
