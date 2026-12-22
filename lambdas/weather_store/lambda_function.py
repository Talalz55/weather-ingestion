"""
Lambda 2: weather_store

Triggered by the SQS queue. Saves each weather reading as a JSON file in S3.

Environment variables:
  BUCKET   S3 bucket name (required)

S3 layout:
  raw/weather/location=<location>/date=<YYYY-MM-DD>/<HH>00Z_run-<ingested_at>.json
"""

import json
import os

import boto3

s3 = boto3.client("s3")


def s3_key(rec):
    date = rec["time_utc"][:10]          # 2026-11-01
    hour = rec["time_utc"][11:13]        # 14
    run = rec["ingested_at"].replace(":", "-")
    return f"raw/weather/location={rec['location']}/date={date}/{hour}00Z_run-{run}.json"


def lambda_handler(event, context):
    bucket = os.environ["BUCKET"]
    failures = []

    for msg in event["Records"]:
        try:
            rec = json.loads(msg["body"])
            s3.put_object(
                Bucket=bucket,
                Key=s3_key(rec),
                Body=json.dumps(rec).encode("utf-8"),
                ContentType="application/json",
            )
        except Exception as e:
            print(f"failed message {msg['messageId']}: {e}")
            failures.append({"itemIdentifier": msg["messageId"]})

    print(f"saved {len(event['Records']) - len(failures)} readings, {len(failures)} failed")
    # only the failed messages go back to the queue to be retried
    return {"batchItemFailures": failures}
