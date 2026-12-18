variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "image_tag" {
  type    = string
  default = "latest"
}

variable "allowed_cidrs" {
  type    = list(string)
  default = ["0.0.0.0/0"]
}

variable "anthropic_secret_arn" {
  description = "Secrets Manager ARN holding the Anthropic API key"
  type        = string
}
