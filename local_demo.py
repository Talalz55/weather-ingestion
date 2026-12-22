"""
Local demo: run the ingestion on your laptop, no AWS needed.

Does the same as the two Lambdas, but locally:
  1. pulls the hourly weather from Open-Meteo
  2. turns it into one record per hour (like the SQS messages)
  3. saves each record as a JSON file, in the same folder layout as the S3 bucket

Run:  python3 local_demo.py
Output goes to:  local_s3/raw/weather/...
"""

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API_URL = "https://api.open-meteo.com/v1/forecast"
LATITUDE, LONGITUDE = 43.47, -79.70          # Sheridan Trafalgar campus, Oakville
LOCATION = "sheridan-trafalgar"
OUT_DIR = "local_s3"                         # stands in for the S3 bucket

VARIABLES = {
    "temperature_2m": "temperature_c",
    "relative_humidity_2m": "humidity_pct",
    "precipitation": "precipitation_mm",
    "cloud_cover": "cloud_cover_pct",
    "wind_speed_10m": "wind_speed_kmh",
    "shortwave_radiation": "solar_radiation_wm2",
}


def get_weather():
    params = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "hourly": ",".join(VARIABLES),
        "timezone": "GMT",
        "forecast_days": 1,
    }
    url = API_URL + "?" + urllib.parse.urlencode(params)
    print("Calling:", url)
    with urllib.request.urlopen(url, timeout=20) as resp:
        return json.loads(resp.read())


def to_records(data, run_time):
    hourly = data["hourly"]
    records = []
    for i, t in enumerate(hourly["time"]):
        rec = {
            "source": "open-meteo",
            "location": LOCATION,
            "latitude": data["latitude"],
            "longitude": data["longitude"],
            "time_utc": t + ":00Z",
            "ingested_at": run_time,
        }
        for api_name, col in VARIABLES.items():
            rec[col] = hourly[api_name][i]
        records.append(rec)
    return records


def save(rec):
    date, hour = rec["time_utc"][:10], rec["time_utc"][11:13]
    run = rec["ingested_at"].replace(":", "-")
    folder = os.path.join(OUT_DIR, "raw", "weather", f"location={rec['location']}", f"date={date}")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{hour}00Z_run-{run}.json")
    with open(path, "w") as f:
        json.dump(rec, f, indent=2)
    return path


if __name__ == "__main__":
    run_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = get_weather()
    records = to_records(data, run_time)

    print(f"\nGot {len(records)} hours of weather\n")
    print(f"{'time (UTC)':<22}{'temp °C':>8}{'humid %':>9}{'rain mm':>9}{'cloud %':>9}{'wind km/h':>11}{'solar W/m²':>12}")
    for r in records:
        print(f"{r['time_utc']:<22}{r['temperature_c']:>8}{r['humidity_pct']:>9}{r['precipitation_mm']:>9}"
              f"{r['cloud_cover_pct']:>9}{r['wind_speed_kmh']:>11}{r['solar_radiation_wm2']:>12}")

    paths = [save(r) for r in records]
    print(f"\nSaved {len(paths)} files, e.g. {paths[0]}")
