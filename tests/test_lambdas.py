"""
Tests for both Lambdas. No AWS or internet needed: SQS, S3 and the weather API are faked.
Run:  python -m unittest discover tests -v
"""

import importlib.util
import io
import json
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeSQS:
    def __init__(self):
        self.sent = []

    def send_message_batch(self, QueueUrl, Entries):
        assert len(Entries) <= 10, "SQS allows max 10 per batch"
        self.sent.extend(e["MessageBody"] for e in Entries)
        return {"Successful": [{"Id": e["Id"]} for e in Entries]}


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType):
        if b'"location": "bad"' in Body:
            raise ValueError("write failed")
        self.objects[Key] = Body


FAKES = {"sqs": FakeSQS(), "s3": FakeS3()}
sys.modules["boto3"] = types.SimpleNamespace(client=lambda name, **kw: FAKES[name])


def load(name):
    path = os.path.join(ROOT, "lambdas", name, "lambda_function.py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ingest = load("weather_ingest")
store = load("weather_store")


def sample_response():
    times = [f"2026-11-01T{h:02d}:00" for h in range(24)]
    return {
        "latitude": 43.47,
        "longitude": -79.7,
        "hourly": {"time": times, **{k: [float(h) for h in range(24)] for k in ingest.VARIABLES}},
    }


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class TestIngest(unittest.TestCase):
    def setUp(self):
        FAKES["sqs"].sent.clear()
        os.environ["QUEUE_URL"] = "https://sqs.ca-central-1.amazonaws.com/123456789012/weather-queue"
        ingest.urllib.request.urlopen = lambda url, timeout: FakeResponse(json.dumps(sample_response()).encode())

    def test_sends_one_message_per_hour(self):
        result = ingest.lambda_handler({}, None)
        self.assertEqual(result, {"hours": 24, "sent": 24})
        self.assertEqual(len(FAKES["sqs"].sent), 24)

    def test_record_format(self):
        ingest.lambda_handler({}, None)
        rec = json.loads(FAKES["sqs"].sent[5])
        self.assertEqual(rec["time_utc"], "2026-11-01T05:00:00Z")
        self.assertEqual(rec["location"], "sheridan-trafalgar")
        for col in ingest.VARIABLES.values():
            self.assertIn(col, rec)


class TestStore(unittest.TestCase):
    def setUp(self):
        FAKES["s3"].objects.clear()
        os.environ["BUCKET"] = "test-bucket"

    def record(self, location="sheridan-trafalgar"):
        return {"location": location, "time_utc": "2026-11-01T14:00:00Z", "ingested_at": "2026-11-01T21:55:26Z"}

    def test_s3_key(self):
        self.assertEqual(
            store.s3_key(self.record()),
            "raw/weather/location=sheridan-trafalgar/date=2026-11-01/1400Z_run-2026-11-01T21-55-26Z.json",
        )

    def test_saves_messages_and_reports_failures(self):
        event = {"Records": [
            {"messageId": "ok", "body": json.dumps(self.record())},
            {"messageId": "bad", "body": json.dumps(self.record("bad"))},
        ]}
        result = store.lambda_handler(event, None)
        self.assertEqual(len(FAKES["s3"].objects), 1)
        self.assertEqual(result, {"batchItemFailures": [{"itemIdentifier": "bad"}]})


if __name__ == "__main__":
    unittest.main()
