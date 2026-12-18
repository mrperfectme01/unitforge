output "ecr_repository_url" { value = aws_ecr_repository.api.repository_url }
output "ecs_cluster" { value = aws_ecs_cluster.main.name }
output "ecs_service" { value = aws_ecs_service.api.name }
output "rds_endpoint" { value = aws_db_instance.db.address }
output "deploy_role_arn" { value = aws_iam_role.deploy.arn }
output "webhook_secret_arn" { value = aws_secretsmanager_secret.webhook.arn }
