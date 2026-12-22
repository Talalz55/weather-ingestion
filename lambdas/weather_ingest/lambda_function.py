"""
Lambda 1: weather_ingest

Gets the hourly weather from Open-Meteo and sends one message per hour to SQS.
Runs every hour (EventBridge schedule).

Environment variables:
  QUEUE_URL   SQS queue URL (required)
  LATITUDE    default 43.47   (Sheridan Trafalgar campus, Oakville)
  LONGITUDE   default -79.70
  LOCATION    default sheridan-trafalgar
"""

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import boto3

API_URL = "https://api.open-meteo.com/v1/forecast"

# Open-Meteo name -> our column name
VARIABLES = {
    "temperature_2m": "temperature_c",
    "relative_humidity_2m": "humidity_pct",
    "precipitation": "precipitation_mm",
    "cloud_cover": "cloud_cover_pct",
    "wind_speed_10m": "wind_speed_kmh",
    "shortwave_radiation": "solar_radiation_wm2",
}

sqs = boto3.client("sqs")


def get_weather(lat, lon):
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": ",".join(VARIABLES),
        "timezone": "GMT",       # store everything in UTC
        "forecast_days": 1,
    }
    url = API_URL + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=20) as resp:
        return json.loads(resp.read())


def to_records(data, location, run_time):
    hourly = data["hourly"]
    records = []
    for i, t in enumerate(hourly["time"]):
        rec = {
            "source": "open-meteo",
            "location": location,
            "latitude": data["latitude"],
            "longitude": data["longitude"],
            "time_utc": t + ":00Z",          # "2026-11-01T14:00" -> "2026-11-01T14:00:00Z"
            "ingested_at": run_time,
        }
        for api_name, col in VARIABLES.items():
            rec[col] = hourly[api_name][i]
        records.append(rec)
    return records


def send_to_sqs(queue_url, records):
    sent, failed = 0, 0
    # SQS takes at most 10 messages per batch
    for start in range(0, len(records), 10):
        batch = records[start:start + 10]
        resp = sqs.send_message_batch(
            QueueUrl=queue_url,
            Entries=[{"Id": str(i), "MessageBody": json.dumps(r)} for i, r in enumerate(batch)],
        )
        sent += len(resp.get("Successful", []))
        failed += len(resp.get("Failed", []))
    return sent, failed


def lambda_handler(event, context):
    queue_url = os.environ["QUEUE_URL"]
    lat = float(os.environ.get("LATITUDE", "43.47"))
    lon = float(os.environ.get("LONGITUDE", "-79.70"))
    location = os.environ.get("LOCATION", "sheridan-trafalgar")
    run_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    data = get_weather(lat, lon)
    records = to_records(data, location, run_time)
    sent, failed = send_to_sqs(queue_url, records)

    print(f"{location}: got {len(records)} hours, sent {sent} to SQS, {failed} failed")
    if failed:
        raise RuntimeError(f"{failed} messages failed to send")
    return {"hours": len(records), "sent": sent}
