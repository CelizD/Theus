output "evidence_bucket_name" {
  value       = aws_s3_bucket.evidence.id
  description = "Private S3 bucket for OEM manuals and audit evidence"
}

output "secrets_manager_arn" {
  value       = aws_secretsmanager_secret.autopilot_secrets.arn
  description = "Secrets Manager ARN where runtime secrets must be populated"
}

output "ecs_cluster_arn" {
  value       = aws_ecs_cluster.autopilot.arn
  description = "ECS Fargate cluster ARN"
}
