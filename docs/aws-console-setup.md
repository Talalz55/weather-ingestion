# Setting it up by hand in the AWS console

This is the click-by-click version of what `deploy.sh` does. Use it if you want to see each piece being created.

In `policies/`, replace `<ACCOUNT_ID>` with your 12-digit AWS account ID (top right of the console) and `<BUCKET_NAME>` with your bucket name before pasting them.

Do everything in the **Canada (Central) – ca-central-1** region (top right of the console).

### 0. Budget alert (once)
Billing and Cost Management → **Budgets** → Create budget → *Zero spend budget* or a $5 monthly budget → add your email.

### 1. S3 bucket
S3 → **Create bucket**
- Name: something unique, e.g. `solar-load-<yourname>-2026`
- Keep **Block all public access** on and default encryption on
- Create

### 2. SQS queue
SQS → **Create queue**
- Type: **Standard**
- Name: `weather-queue`
- Visibility timeout: **3 minutes** (AWS recommends at least 6× the Lambda timeout; the Lambda timeout will be 30 s)
- Create, then copy the **queue URL** (looks like `https://sqs.ca-central-1.amazonaws.com/123456789012/weather-queue`)

Optional but good practice: create a second queue `weather-dlq` and, in `weather-queue` → Edit → **Dead-letter queue**, point to it with *Maximum receives* = 3. Messages that keep failing end up there instead of retrying forever.

### 3. Lambda 1: `weather_ingest`
Lambda → **Create function** → Author from scratch
- Name: `weather_ingest`
- Runtime: **Python 3.12**
- Permissions: *Create a new role with basic Lambda permissions*
- Create

Then:
1. **Code** tab: replace the code with `lambdas/weather_ingest/lambda_function.py` → **Deploy**
2. **Configuration → General configuration → Edit:** timeout **30 sec**
3. **Configuration → Environment variables → Edit:** add `QUEUE_URL` = your queue URL
   (optional: `LATITUDE`, `LONGITUDE`, `LOCATION`)
4. **Configuration → Permissions:** click the role name → *Add permissions → Create inline policy → JSON* → paste `policies/ingest_policy.json` → name it `send-to-weather-queue`

**Test it:** Test tab → create a test event with `{}` → Test. The log should say
`sheridan-trafalgar: got 24 hours, sent 24 to SQS, 0 failed`.
In SQS → `weather-queue` you'll see about 24 messages available.

### 4. Lambda 2: `weather_store`
Create a second function the same way:
- Name: `weather_store`, Runtime **Python 3.12**
1. **Code:** paste `lambdas/weather_store/lambda_function.py` → **Deploy**
2. **Timeout:** 30 sec
3. **Environment variables:** `BUCKET` = your bucket name
4. **Permissions:** add an inline policy with `policies/store_policy.json`
5. **Add trigger:** *SQS* → `weather-queue` → Batch size **10** → tick **Report batch item failures** → Add

As soon as the trigger is added it picks up the messages from step 3.

**Check it:** S3 → your bucket → `raw/weather/location=sheridan-trafalgar/date=.../` → you should see one JSON file per hour. Open one; it looks like:

```json
{"source": "open-meteo", "location": "sheridan-trafalgar", "latitude": 43.47, "longitude": -79.7,
 "time_utc": "2026-11-01T14:00:00Z", "ingested_at": "2026-11-01T21:06:40Z",
 "temperature_c": 6.3, "humidity_pct": 71, "precipitation_mm": 0.0,
 "cloud_cover_pct": 88, "wind_speed_kmh": 14.2, "solar_radiation_wm2": 215.0}
```

### 5. Run it every hour
Open `weather_ingest` → **Add trigger** → *EventBridge (CloudWatch Events)* → Create a new rule
- Rule name: `weather-every-hour`
- Rule type: **Schedule expression**: `rate(1 hour)`
- Add

### 6. Where to look when something goes wrong
CloudWatch → **Log groups** → `/aws/lambda/weather_ingest` and `/aws/lambda/weather_store`. Every `print()` from the code shows up there.
