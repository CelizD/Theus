terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = {
      Project     = "vorantheus-autopilot"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

# Evidence & OEM Manual Bucket (S3 encrypted, private)
resource "aws_s3_bucket" "evidence" {
  bucket = "${var.project_name}-${var.environment}-evidence"
}

resource "aws_s3_bucket_public_access_block" "evidence" {
  bucket                  = aws_s3_bucket.evidence.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "evidence" {
  bucket = aws_s3_bucket.evidence.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Secrets Manager container (values populated out-of-band; never committed to Git)
resource "aws_secretsmanager_secret" "autopilot_secrets" {
  name        = "${var.project_name}/${var.environment}/runtime-secrets"
  description = "Runtime secrets for Vorantheus Autopilot (DB URL, JWT secret, scoped QSS tokens, LLM API key)"
}

# ECS Fargate Cluster for Staging/Production microservices
resource "aws_ecs_cluster" "autopilot" {
  name = "${var.project_name}-${var.environment}"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

# CloudWatch Log Group (structured JSON logs without PII)
resource "aws_cloudwatch_log_group" "autopilot" {
  name              = "/vorantheus/${var.environment}/autopilot"
  retention_in_days = var.log_retention_days
}
