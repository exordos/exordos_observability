#    Copyright 2026 Genesis Corporation.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

import json
import os
import queue
import socket
import threading
import time
import uuid
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from exordos_observability.victoria.tests.functional import conftest as ft

INSTANCES = "/v1/types/alerting/instances/"
pytestmark = pytest.mark.skipif(
    not ft.EXORDOS_PASSWORD, reason="A deployed realm is required"
)


@pytest.fixture
def alerting_instance(observability_api_client):
    return ft._reuse_instance(
        observability_api_client,
        INSTANCES,
        "platform-alerting",
        ft.POLL_TIMEOUT,
        ft.POLL_INTERVAL,
    )


def test_manifest_rule_sets_apply(alerting_instance, observability_api_client):
    client = observability_api_client
    collection = f"{INSTANCES}{alerting_instance['uuid']}/rule_sets/"
    expected = {"node-cpu", "node-memory", "node-disks", "nginx-health"}
    if os.environ.get("EXORDOS_ALERTING_EXAMPLES"):
        expected.add("node-availability")
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        active = {
            entry["name"]
            for entry in client.filter(collection)
            if entry["status"] == "ACTIVE"
        }
        if expected <= active:
            return
        time.sleep(3)
    pytest.fail(f"Manifest rule sets did not become ACTIVE: {expected - active}")


def test_alert_fires_and_resolves_over_webhook(
    alerting_instance,
    observability_api_client,
    victoria_metrics_endpoint,
):
    client = observability_api_client
    instance_id = alerting_instance["uuid"]
    receivers = f"{INSTANCES}{instance_id}/receivers/"
    rule_sets = f"{INSTANCES}{instance_id}/rule_sets/"
    if client.filter(receivers):
        pytest.skip("Use a test realm without operational receivers")

    token = uuid.uuid4().hex
    metric = f"exordos_test_alert_{token}"
    alertname = f"ExordosTestAlert_{token}"
    received = queue.Queue()

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != f"/{token}":
                self.send_error(404)
                return
            received.put(
                json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            )
            self.send_response(204)
            self.end_headers()

    def expect(status, value, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ft.push_test_metric(victoria_metrics_endpoint, metric, value=value)
            try:
                notification = received.get(timeout=4)
            except queue.Empty:
                continue
            if notification["status"] == status and any(
                alert["labels"]["alertname"] == alertname
                for alert in notification["alerts"]
            ):
                return
        pytest.fail(f"No {status} webhook received for {alertname}")

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect((alerting_instance["ipsv4"][0], 9093))
        host = route.getsockname()[0]
    host = os.environ.get("EXORDOS_ALERT_WEBHOOK_HOST", host)

    with (
        ThreadingHTTPServer(("0.0.0.0", 0), Receiver) as server,
        ExitStack() as cleanup,
    ):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cleanup.callback(server.shutdown)
        base = {"project_id": alerting_instance["project_id"], "instance": instance_id}

        hook = client.create(
            receivers,
            {
                **base,
                "name": f"test-webhook-{token}",
                "delivery": {
                    "kind": "webhook",
                    "url": f"http://{host}:{server.server_port}/{token}",
                },
            },
        )
        cleanup.callback(client.delete, receivers, hook["uuid"])
        rule_set = client.create(
            rule_sets,
            {
                **base,
                "name": f"test-rules-{token}",
                "source": {
                    "kind": "inline",
                    "groups": [
                        {
                            "name": "test",
                            "interval": "15s",
                            "rules": [{"alert": alertname, "expr": f"{metric} > 0"}],
                        }
                    ],
                },
            },
        )
        cleanup.callback(client.delete, rule_sets, rule_set["uuid"])
        expect("firing", 1, 150)
        expect("resolved", 0, 390)
