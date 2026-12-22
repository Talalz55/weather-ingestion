#!/bin/bash
# Sets up the weather ingestion in AWS (run in CloudShell, Canada Central):
#   S3 bucket, SQS queue, IAM roles, 2 Lambdas, SQS trigger, hourly schedule
# Usage:  bash deploy.sh <bucket-name>
# Safe to run again: it skips what already exists and updates the Lambda code.

set -euo pipefail

BUCKET="${1:?Usage: bash deploy.sh <bucket-name>}"
REGION="ca-central-1"
QUEUE="weather-queue"
RUNTIME="python3.12"
export AWS_DEFAULT_REGION="$REGION"
export AWS_PAGER=""

cd "$(dirname "$0")"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "Account $ACCOUNT_ID, region $REGION, bucket $BUCKET"

# ---------- 1. S3 bucket ----------
echo "== 1. S3 bucket"
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  echo "bucket already exists"
else
  aws s3api create-bucket --bucket "$BUCKET" \
    --create-bucket-configuration LocationConstraint="$REGION" > /dev/null
  echo "created s3://$BUCKET"
fi
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

# ---------- 2. SQS queue ----------
echo "== 2. SQS queue"
QUEUE_URL=$(aws sqs get-queue-url --queue-name "$QUEUE" --query QueueUrl --output text 2>/dev/null || true)
if [ -z "$QUEUE_URL" ] || [ "$QUEUE_URL" = "None" ]; then
  QUEUE_URL=$(aws sqs create-queue --queue-name "$QUEUE" \
    --attributes VisibilityTimeout=180 --query QueueUrl --output text)
  echo "created $QUEUE_URL"
else
  aws sqs set-queue-attributes --queue-url "$QUEUE_URL" --attributes VisibilityTimeout=180
  echo "queue already exists: $QUEUE_URL"
fi
QUEUE_ARN=$(aws sqs get-queue-attributes --queue-url "$QUEUE_URL" \
  --attribute-names QueueArn --query Attributes.QueueArn --output text)

# ---------- 3. IAM roles ----------
echo "== 3. IAM roles"
cat > /tmp/trust.json <<'EOF'
{"Version": "2012-10-17",
 "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
EOF

make_role() {  # role_name policy_file
  local role="$1" policy="$2"
  if aws iam get-role --role-name "$role" > /dev/null 2>&1; then
    echo "role $role already exists"
  else
    aws iam create-role --role-name "$role" --assume-role-policy-document file:///tmp/trust.json > /dev/null
    echo "created role $role"
  fi
  aws iam attach-role-policy --role-name "$role" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
  sed -e "s/<ACCOUNT_ID>/$ACCOUNT_ID/g" -e "s/<BUCKET_NAME>/$BUCKET/g" "$policy" > /tmp/policy.json
  aws iam put-role-policy --role-name "$role" --policy-name "${role}-access" \
    --policy-document file:///tmp/policy.json
}
make_role weather-ingest-role policies/ingest_policy.json
make_role weather-store-role policies/store_policy.json

# ---------- 4. Lambda functions ----------
echo "== 4. Lambda functions"
deploy_lambda() {  # name role env_json
  local name="$1" role="$2" env="$3"
  (cd "lambdas/$name" && python3 -m zipfile -c "/tmp/$name.zip" lambda_function.py)

  if aws lambda get-function --function-name "$name" > /dev/null 2>&1; then
    aws lambda update-function-code --function-name "$name" --zip-file "fileb:///tmp/$name.zip" > /dev/null
    aws lambda wait function-updated-v2 --function-name "$name"
    aws lambda update-function-configuration --function-name "$name" \
      --timeout 30 --environment "$env" > /dev/null
    echo "updated $name"
  else
    # a new IAM role takes a few seconds before Lambda can use it, so retry
    for attempt in 1 2 3 4 5 6; do
      if aws lambda create-function --function-name "$name" --runtime "$RUNTIME" \
          --handler lambda_function.lambda_handler \
          --role "arn:aws:iam::$ACCOUNT_ID:role/$role" \
          --zip-file "fileb:///tmp/$name.zip" --timeout 30 \
          --environment "$env" > /dev/null 2>/tmp/err.txt; then
        echo "created $name"
        break
      fi
      if [ "$attempt" = 6 ]; then cat /tmp/err.txt; exit 1; fi
      echo "waiting for IAM role... ($attempt)"; sleep 10
    done
  fi
  aws lambda wait function-active-v2 --function-name "$name"
}
deploy_lambda weather_ingest weather-ingest-role "{\"Variables\":{\"QUEUE_URL\":\"$QUEUE_URL\"}}"
deploy_lambda weather_store  weather-store-role  "{\"Variables\":{\"BUCKET\":\"$BUCKET\"}}"

# ---------- 5. SQS trigger for weather_store ----------
echo "== 5. SQS trigger"
MAPPING=$(aws lambda list-event-source-mappings --function-name weather_store \
  --event-source-arn "$QUEUE_ARN" --query 'EventSourceMappings[0].UUID' --output text)
if [ "$MAPPING" = "None" ] || [ -z "$MAPPING" ]; then
  # the role's new SQS permissions can take a few seconds to apply, so retry
  for attempt in 1 2 3 4 5 6; do
    if aws lambda create-event-source-mapping --function-name weather_store \
        --event-source-arn "$QUEUE_ARN" --batch-size 10 \
        --function-response-types ReportBatchItemFailures > /dev/null 2>/tmp/err.txt; then
      echo "connected weather-queue -> weather_store"
      break
    fi
    if [ "$attempt" = 6 ]; then cat /tmp/err.txt; exit 1; fi
    echo "waiting for permissions... ($attempt)"; sleep 10
  done
else
  echo "trigger already exists"
fi

# ---------- 6. Hourly schedule for weather_ingest ----------
echo "== 6. Hourly schedule"
INGEST_ARN=$(aws lambda get-function --function-name weather_ingest --query Configuration.FunctionArn --output text)
RULE_ARN=$(aws events put-rule --name weather-every-hour \
  --schedule-expression "rate(1 hour)" --query RuleArn --output text)
aws lambda add-permission --function-name weather_ingest --statement-id weather-every-hour \
  --action lambda:InvokeFunction --principal events.amazonaws.com \
  --source-arn "$RULE_ARN" > /dev/null 2>&1 || true
aws events put-targets --rule weather-every-hour \
  --targets "[{\"Id\":\"1\",\"Arn\":\"$INGEST_ARN\"}]" > /dev/null
echo "weather_ingest runs every hour"

# ---------- 7. Test ----------
echo "== 7. Test run"
aws lambda invoke --function-name weather_ingest --cli-binary-format raw-in-base64-out \
  --payload '{}' /tmp/out.json > /dev/null
echo "weather_ingest returned: $(cat /tmp/out.json)"
echo "waiting 30 s for weather_store to save the files..."
sleep 30
echo "files in S3:"
aws s3 ls "s3://$BUCKET/raw/weather/" --recursive | tail -5
echo "total: $(aws s3 ls "s3://$BUCKET/raw/weather/" --recursive | wc -l) files"
echo "Done."
