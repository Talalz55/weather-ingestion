# Hourly Weather Ingestion on AWS

[![Tests](https://github.com/Talalz55/weather-ingestion/actions/workflows/tests.yml/badge.svg)](https://github.com/Talalz55/weather-ingestion/actions/workflows/tests.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![AWS](https://img.shields.io/badge/AWS-Lambda%20%7C%20SQS%20%7C%20S3%20%7C%20EventBridge-orange)

A serverless pipeline that collects hourly weather for Oakville, Ontario and stores it in S3, ready to feed load-forecasting models.

I built it during my research internship at Sheridan College as the data-collection layer for a project that forecasts electricity use in homes with solar panels and a home battery. Weather drives a large part of a home's consumption and almost all of its solar output, so the forecasting models need a steady, reliable supply of it.

## How it works

```mermaid
flowchart LR
    EB["EventBridge<br/>every hour"] --> ING["weather_ingest<br/>Lambda"]
    API["Open-Meteo API"] -.->|hourly forecast| ING
    ING -->|one message per hour| Q[("SQS<br/>weather-queue")]
    Q -->|batches of 10| STO["weather_store<br/>Lambda"]
    STO -->|one JSON file per hour| S3[("S3<br/>raw/weather/...")]
```

1. Every hour, **EventBridge** starts `weather_ingest`. It pulls the day's 24 hourly values from Open-Meteo (temperature, humidity, rain, cloud cover, wind and solar radiation) and sends each hour to **SQS** as its own message.
2. The queue triggers `weather_store`, which saves each message to **S3** as a JSON file.
3. Files land in a partitioned layout, one folder per location and day:

```
raw/weather/location=sheridan-trafalgar/date=2026-11-01/1400Z_run-2026-11-01T21-06-40Z.json
```

## Design decisions

- **A queue between the two functions.** Fetching and saving are separate, so if a write to S3 fails the reading waits in the queue and is retried instead of being lost.
- **Only failed messages are retried.** `weather_store` reports partial batch failures, so one bad message doesn't send the other nine back through the queue.
- **Least-privilege permissions.** `weather_ingest` can only send to one queue. `weather_store` can only read that queue and write under one S3 prefix. See [`policies/`](policies).
- **No AWS keys stored anywhere.** Deployments log in to AWS with OIDC, which gives each pipeline run a short-lived login.
- **No dependencies to package.** The functions use only the Python standard library and `boto3`, which Lambda already includes, so each deployment is a single file.
- **Query-ready storage.** The `location=` / `date=` folders follow the Hive partition convention, so tools like Athena or Spark can read only the days they need.
- **Forecast history is kept.** Each hourly run writes a new file for every forecast hour, so you can later measure how forecasts changed as the hour got closer.
- **UTC everywhere.** All timestamps are ISO 8601 in UTC, which avoids daylight-saving surprises.
- **Costs almost nothing.** About 24 messages and 24 small files an hour. Lambda and SQS stay inside the free tier, and S3 costs a few cents a month.

## Tech stack

Python 3.12 · AWS Lambda · Amazon SQS · Amazon S3 · Amazon EventBridge · IAM · CloudWatch Logs · Bitbucket Pipelines (OIDC) · GitHub Actions · Open-Meteo API

## Quick start

### Run it on your laptop (no AWS account needed)

```bash
python3 local_demo.py
```

This does the same work as the two Lambdas, but saves the files to `local_s3/` instead of S3, and prints the day's weather as a table. The notebook [`weather_ingestion.ipynb`](weather_ingestion.ipynb) walks through the same steps one cell at a time and plots temperature and solar radiation.

### Run the tests

```bash
python -m unittest discover tests -v
```

The tests replace SQS, S3 and the weather API with fakes, so they need no internet or AWS account. They check the message format, that SQS's 10-message batch limit is respected, the S3 file names, and that only failed messages are reported back to the queue.

### Deploy to AWS with one command

Open **AWS CloudShell** in the `ca-central-1` region, then:

```bash
git clone https://github.com/Talalz55/weather-ingestion.git
cd weather-ingestion
bash deploy.sh <a-unique-bucket-name>
```

The script creates the S3 bucket (with public access blocked), the SQS queue, both IAM roles, both Lambda functions, the SQS trigger and the hourly schedule. It then does a test run and lists the newest files saved in S3. It is safe to run again: anything that already exists is skipped, and the function code is updated.

If you'd rather build it by hand to see each piece, follow [docs/aws-console-setup.md](docs/aws-console-setup.md).

## Sample record

```json
{
  "source": "open-meteo",
  "location": "sheridan-trafalgar",
  "latitude": 43.47,
  "longitude": -79.7,
  "time_utc": "2026-11-01T14:00:00Z",
  "ingested_at": "2026-11-01T21:06:40Z",
  "temperature_c": 6.3,
  "humidity_pct": 71,
  "precipitation_mm": 0.0,
  "cloud_cover_pct": 88,
  "wind_speed_kmh": 14.2,
  "solar_radiation_wm2": 215.0
}
```

## CI/CD

- **GitHub Actions** ([`tests.yml`](.github/workflows/tests.yml)) runs the tests on every push and pull request.
- **Bitbucket Pipelines** ([`bitbucket-pipelines.yml`](bitbucket-pipelines.yml)) was the deployment pipeline for the project. On every push to `main` it runs the tests, packages both functions and updates them in AWS, logging in through OIDC. Setup steps are in [docs/bitbucket-deploy.md](docs/bitbucket-deploy.md).

## Configuration

| Function | Variable | Default | Purpose |
|---|---|---|---|
| `weather_ingest` | `QUEUE_URL` | (required) | SQS queue to send to |
| `weather_ingest` | `LATITUDE`, `LONGITUDE` | `43.47`, `-79.70` | Where to get the weather for |
| `weather_ingest` | `LOCATION` | `sheridan-trafalgar` | Name used in the S3 folders |
| `weather_store` | `BUCKET` | (required) | S3 bucket to write to |

## Project structure

```
weather-ingestion/
├── lambdas/
│   ├── weather_ingest/lambda_function.py   # Open-Meteo → SQS
│   └── weather_store/lambda_function.py    # SQS → S3
├── policies/                               # least-privilege IAM policies
├── tests/test_lambdas.py                   # unit tests with fake AWS services
├── docs/                                   # console and CI/CD setup guides
├── deploy.sh                               # one-command AWS setup
├── local_demo.py                           # run the pipeline locally
├── weather_ingestion.ipynb                 # step-by-step walkthrough
├── bitbucket-pipelines.yml                 # test and deploy on push
└── .github/workflows/tests.yml             # tests on GitHub
```

## Monitoring

Every function logs to **CloudWatch** (`/aws/lambda/weather_ingest` and `/aws/lambda/weather_store`). A normal hourly run logs `sheridan-trafalgar: got 24 hours, sent 24 to SQS, 0 failed`. To pause the pipeline, disable the `weather-every-hour` rule in EventBridge.
