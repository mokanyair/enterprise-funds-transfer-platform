#!/usr/bin/env python3

"""
Infrastructure certification checks.

Execute on the target application server while holding
the shared deployment lock.

No service restarts, configuration changes or publication.
"""

import json
import subprocess
import urllib.request

from pathlib import Path
from datetime import datetime, timezone


LIB = Path(__file__).resolve().parent.parent / "lib"

BACKEND = "http://127.0.0.1:8080"
FRONTEND = "http://127.0.0.1"
SERVICE = "funds-transfer.service"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(command, timeout=30):

    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
        timeout=timeout
    )

    return result.stdout.strip()


class NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(self, *args, **kwargs):
        return None


def get_json(url):

    require(
        url.startswith(BACKEND + "/")
        or url.startswith(FRONTEND + "/"),
        "Unexpected infrastructure endpoint"
    )

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        NoRedirect()
    )

    with opener.open(url, timeout=10) as response:

        require(response.status == 200, "Unexpected HTTP status")

        require(
            response.headers.get_content_type() in {
                "application/json",
                "application/vnd.spring-boot.actuator.v2+json",
                "application/vnd.spring-boot.actuator.v3+json"
            },
            "Unexpected HTTP content type"
        )

        raw = response.read(2 * 1024 * 1024 + 1)

        require(
            0 < len(raw) <= 2 * 1024 * 1024,
            "Invalid infrastructure response size"
        )

        return json.loads(raw), dict(response.headers.items())


def observation(details):

    return {
        "observed_utc": datetime.now(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
        "details": details
    }


def readiness_gate(environment):

    require(environment == "test", "Only TEST is currently enabled")

    output = run(
        ["bash", str(LIB / "validate-readiness.sh"), environment],
        timeout=120
    )

    require(
        "DEPLOYMENT_READINESS_SUCCESS" in output.splitlines(),
        "Deployment readiness gate failed"
    )


def process_identity():

    output = run([
        "systemctl", "show", SERVICE,
        "--property=ActiveState",
        "--property=SubState",
        "--property=MainPID",
        "--property=InvocationID"
    ])

    properties = dict(
        line.split("=", 1)
        for line in output.splitlines()
        if "=" in line
    )

    require(properties.get("ActiveState") == "active",
            "Backend service inactive")

    require(properties.get("SubState") == "running",
            "Backend service not running")

    pid = int(properties.get("MainPID", "0"))

    require(pid > 0, "Invalid backend process")

    invocation = properties.get("InvocationID", "")

    require(
        len(invocation) == 32 and invocation != "0" * 32,
        "Invalid systemd invocation identity"
    )

    return {
        "pid": pid,
        "invocation_id": invocation
    }


def check_application():

    before = process_identity()

    health, _ = get_json(BACKEND + "/actuator/health")

    readiness, _ = get_json(
        BACKEND + "/actuator/health/readiness"
    )

    require(health.get("status") == "UP",
            "Application health failed")

    require(readiness.get("status") == "UP",
            "Application readiness failed")

    require(before == process_identity(),
            "Backend process changed during validation")

    return observation({
        "health": "UP",
        "readiness": "UP",
        "process": before
    })


def check_kafka(broker_tool, topic_tool, required_topic):

    require(bool(required_topic), "Required Kafka topic missing")

    broker = "127.0.0.1:9092"

    metadata = run([
        str(broker_tool),
        "--bootstrap-server", broker
    ])

    require(bool(metadata), "Kafka broker metadata unavailable")

    description = run([
        str(topic_tool),
        "--bootstrap-server", broker,
        "--describe",
        "--topic", required_topic
    ])

    require(bool(description), "Kafka topic metadata unavailable")

    return observation({
        "bootstrap_server": broker,
        "required_topic": required_topic,
        "broker_metadata_received": True,
        "topic_metadata_received": True
    })


def check_frontend(environment):

    expected = json.loads(
        Path("/etc/novabank/runtime-config.json").read_text()
    )

    actual, headers = get_json(
        FRONTEND + "/runtime-config.json"
    )

    require(actual == expected, "Runtime configuration mismatch")

    require(actual.get("environment") == environment,
            "Frontend environment mismatch")

    require(actual.get("useMocks") is False,
            "Frontend mock mode enabled")

    require(actual.get("authMode") == "keycloak",
            "Incorrect authentication mode")

    require(actual.get("apiUrl") == "/api/v1",
            "Incorrect API endpoint")

    require(
        actual["keycloak"]["realm"] == f"bank-{environment}",
        "Incorrect Keycloak realm"
    )

    headers = {
        key.lower(): value
        for key, value in headers.items()
    }

    require(
        "no-store" in {
            value.strip().lower()
            for value in headers.get("cache-control", "").split(",")
        },
        "Runtime configuration must not be cached"
    )

    return observation({
        "environment": environment,
        "runtime_configuration_matches": True,
        "mock_mode": False,
        "authentication": "keycloak",
        "realm": actual["keycloak"]["realm"],
        "cache_control": headers["cache-control"]
    })
