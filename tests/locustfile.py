import random
from datetime import datetime, timezone

from locust import FastHttpUser, constant_throughput, task


class Device(FastHttpUser):
    wait_time = constant_throughput(10)

    @task
    def ingest(self):
        source = random.randrange(16)
        point = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "cpu": random.uniform(38, 42),
            "rps": random.uniform(770, 830) if random.random() > 0.01 else 1500,
        }
        with self.client.post(f"/metrics?source={source}", json=point,
                              name="/metrics", catch_response=True) as response:
            if response.status_code == 200 and "anomaly" not in response.json():
                response.failure("missing analysis")
