variable "region" {
  description = "AWS region"
  type        = string
  default     = "ap-south-1"
}

variable "environment" {
  description = "dev | prod (prod turns on deletion protection and final snapshots)"
  type        = string
  default     = "dev"
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be dev or prod"
  }
}

variable "image_tag" {
  description = "ECR image tag to deploy (the git SHA in CI)"
  type        = string
  default     = "latest"
}

variable "model" {
  description = "Claude model the writer uses"
  type        = string
  default     = "claude-opus-5-5"
}

variable "desired_count" {
  type    = number
  default = 1
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "allowed_cidrs" {
  description = "CIDRs allowed to reach the API (put an ALB / API gateway in front for production)"
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "anthropic_secret_arn" {
  description = "Secrets Manager ARN holding the Anthropic API key"
  type        = string
}

variable "github_token_secret_arn" {
  description = "Secrets Manager ARN holding a GitHub token (read PRs, write PR comments)"
  type        = string
}

variable "github_repository" {
  description = "owner/repo allowed to deploy through OIDC"
  type        = string
  default     = "mrperfectme01/unitforge"
}

variable "create_github_oidc_provider" {
  description = "false if the account already has the GitHub OIDC provider"
  type        = bool
  default     = true
}

variable "tf_state_bucket" {
  description = "S3 bucket holding Terraform state (the deploy role needs access)"
  type        = string
  default     = "unitforge-terraform-state"
}
