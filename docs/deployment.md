# Deployment (AWS)

> Status: the Terraform passes `terraform validate` (locally with 1.17.3 and in CI). It has **not been applied** to an
> AWS account yet.

## What gets created

ECR (immutable tags, scan on push, lifecycle policy), an ECS Fargate cluster and service (circuit-breaker rollback,
health check, Container Insights), RDS Postgres 16 with pgvector (encrypted, 7-day backups, private), Secrets Manager
entries, CloudWatch logs, and an IAM OIDC role that lets GitHub Actions on `main` deploy without stored AWS keys.

## First deploy (bootstrap, once, from an admin shell)

```bash
aws s3 mb s3://<state-bucket>                       # versioning on is recommended
aws secretsmanager create-secret --name unitforge/anthropic --secret-string "$ANTHROPIC_API_KEY"
aws secretsmanager create-secret --name unitforge/github-token --secret-string "$GITHUB_TOKEN"
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars        # fill in the two secret ARNs
terraform init -backend-config="bucket=<state-bucket>" -backend-config="region=ap-south-1"
terraform apply -var image_tag=<an image you pushed>
```

## Continuous deployment

Set these repository variables (Settings → Variables): `AWS_DEPLOY_ROLE_ARN` (the `deploy_role_arn` output),
`AWS_REGION`, `TF_STATE_BUCKET`, `ANTHROPIC_SECRET_ARN`, `GITHUB_TOKEN_SECRET_ARN`. Create a `production`
environment (add required reviewers if you want a manual gate). Every push to `main` then builds, pushes and
applies.

## GitHub webhook

Point a repository webhook at `https://<host>:8000/webhooks/github` (content type JSON, *Pull requests* events)
with the secret stored in the `webhook_secret_arn` output. Production should put an ALB with TLS in front of the
service, and restrict `allowed_cidrs` to it.
