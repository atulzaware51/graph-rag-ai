param(
    [Parameter(Mandatory = $true)]
    [string]$DbPassword,

    [string]$Region = "ap-south-1",
    [string]$StackName = "graph-rag-ai",
    [string]$AcmCertificateArn = ""
)

$ErrorActionPreference = "Stop"

$template = Join-Path $PSScriptRoot "ecs-fargate.yml"
$parameters = @(
    "ProjectName=graph-rag-ai",
    "DbPassword=$DbPassword"
)
if ($AcmCertificateArn) {
    $parameters += "AcmCertificateArn=$AcmCertificateArn"
}

aws cloudformation deploy `
    --region $Region `
    --stack-name $StackName `
    --template-file $template `
    --capabilities CAPABILITY_NAMED_IAM `
    --parameter-overrides $parameters

$account = aws sts get-caller-identity --query Account --output text
$ecrUri = "$account.dkr.ecr.$Region.amazonaws.com/graph-rag-ai"

aws ecr get-login-password --region $Region |
    docker login --username AWS --password-stdin $ecrUri

$projectRoot = (Resolve-Path "$PSScriptRoot\..").Path
docker build -t graph-rag-ai:latest $projectRoot
docker tag graph-rag-ai:latest "${ecrUri}:latest"
docker push "${ecrUri}:latest"

aws ecs update-service `
    --region $Region `
    --cluster graph-rag-ai `
    --service graph-rag-ai `
    --force-new-deployment

Write-Host "AWS deployment submitted. Stack outputs:"
aws cloudformation describe-stacks `
    --region $Region `
    --stack-name $StackName `
    --query "Stacks[0].Outputs" `
    --output table
