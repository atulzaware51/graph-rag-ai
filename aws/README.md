# AWS deployment package

This package deploys the application to ECS Fargate in `ap-south-1`.
It creates:

- A public Application Load Balancer.
- A Cognito user pool and Cognito-protected listener.
- ECS Fargate tasks and CloudWatch logs.
- Amazon RDS PostgreSQL for application metadata and graph persistence.
- Amazon EFS for ChromaDB and the local Hugging Face model cache.
- AWS Secrets Manager secrets for API keys and Neo4j credentials.

The stack does not deploy automatically.

## Prerequisites

- AWS CLI configured with a practice account.
- Docker Desktop or a Docker-compatible daemon.
- An ACM certificate ARN if HTTPS is required.
- A database master password and enough AWS account quota for Fargate, RDS, and EFS.

## 1. Create the stack

```powershell
aws cloudformation deploy `
  --region ap-south-1 `
  --stack-name graph-rag-ai `
  --template-file aws/ecs-fargate.yml `
  --capabilities CAPABILITY_NAMED_IAM `
  --parameter-overrides `
    ProjectName=graph-rag-ai `
    DbPassword='<generate-a-strong-password>'
```

Do not commit the password. Generate a one-time value for practice and rotate it.

## 2. Store provider credentials

After the stack exists, update the secret names shown by stack outputs:

```powershell
aws secretsmanager put-secret-value `
  --region ap-south-1 `
  --secret-id graph-rag-ai/llm `
  --secret-string '{"GEMINI_API_KEY":"...","GROQ_API_KEY":"...","MISTRAL_API_KEY":"..."}'

aws secretsmanager put-secret-value `
  --region ap-south-1 `
  --secret-id graph-rag-ai/neo4j `
  --secret-string '{"NEO4J_URI":"","NEO4J_USERNAME":"","NEO4J_PASSWORD":"","NEO4J_DATABASE":""}'
```

## 3. Build and push the image

```powershell
$account = aws sts get-caller-identity --query Account --output text
$uri = "$account.dkr.ecr.ap-south-1.amazonaws.com/graph-rag-ai"
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin $uri
docker build -t graph-rag-ai:latest .
docker tag graph-rag-ai:latest "$uri:latest"
docker push "$uri:latest"
```

Then force a deployment:

```powershell
aws ecs update-service --region ap-south-1 `
  --cluster graph-rag-ai `
  --service graph-rag-ai `
  --force-new-deployment
```

Wait for the service:

```powershell
aws ecs wait services-stable --region ap-south-1 `
  --cluster graph-rag-ai `
  --services graph-rag-ai
```

Open the `ApplicationUrl` stack output. Cognito will require a user before
application access. Create a test user:

```powershell
aws cognito-idp admin-create-user `
  --region ap-south-1 `
  --user-pool-id '<UserPoolId>' `
  --username 'practice-user' `
  --temporary-password '<generate-a-temporary-password>' `
  --message-action SUPPRESS
```

For a custom HTTPS domain, create an ACM certificate in `ap-south-1`, set DNS,
and update the stack with `AcmCertificateArn`. Route 53/ACM validation is not
performed automatically.

## RDS and EFS note

RDS is used for application metadata and knowledge graph persistence. EFS is
mounted at `/app/data/chroma` and `/app/.cache/huggingface`. The stack does not
make RDS or EFS public.
