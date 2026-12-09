variable "project_name" {
  type        = string
  default     = "vorantheus-autopilot"
  description = "Canonical project prefix"
}

variable "environment" {
  type        = string
  default     = "staging"
  description = "Deployment environment (staging | prod)"
}

variable "aws_region" {
  type        = string
  default     = "us-east-1"
  description = "AWS region for staging/production deployment"
}

variable "log_retention_days" {
  type        = number
  default     = 30
  description = "CloudWatch log retention in days"
}
