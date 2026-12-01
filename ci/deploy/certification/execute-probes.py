#!/usr/bin/env python3

"""Controlled execution of Oracle and Kafka certification probes."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile

from pathlib import Path
from contextlib import contextmanager


BASE = Path(__file__).resolve().parent
HELPERS = BASE / "helpers"
APP_JAR = Path("/opt/funds-transfer/app.jar")

REQUIRED_ENV = {
    "FUNDS_DB_URL",
    "FUNDS_DB_USER",
    "FUNDS_DB_PASSWORD",
    "FUNDS_DB_SCHEMA",
    "FUNDS_KAFKA_BOOTSTRAP_SERVERS",
    "FUNDS_JWT_ISSUER_URI"
}

OPTIONAL_ENV = {
    "FUNDS_OUTBOX_TOPIC"
}

DEPENDENCIES = (
    "ojdbc11",
    "kafka-clients",
    "jackson-core",
    "jackson-databind",
    "jackson-annotations",
    "slf4j-api",
    "lz4-java",
    "snappy-java",
    "zstd-jni"
)

MANDATORY_DEPENDENCIES = DEPENDENCIES[:6]

OPERATIONS = {
    "OracleProbe": {
        "identity": 0,
        "accounts": 2,
        "transfer": 1,
        "ledger": 1,
        "outbox": 1,
        "reference-count": 1,
        "customer": 1
    },
    "KafkaProbe": {
        "metadata": 0,
        "offsets": 0,
        "consume": 3
    }
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def runtime_environment(pid):

    require(
        type(pid) is int and pid > 0,
        "Invalid application process ID"
    )

    raw = Path(f"/proc/{pid}/environ").read_bytes()

    result = {}

    for entry in raw.split(b"\0"):

        if not entry or b"=" not in entry:
            continue

        key, value = entry.split(b"=", 1)
        key = key.decode("utf-8", errors="replace")

        if key not in REQUIRED_ENV | OPTIONAL_ENV:
            continue

        require(key not in result,
                "Duplicate runtime configuration")

        result[key] = value.decode("utf-8")

    require(
        REQUIRED_ENV.issubset(result),
        "Required runtime configuration missing"
    )

    require(
        all(result[key] for key in REQUIRED_ENV),
        "Empty runtime configuration"
    )

    validate_environment(result)

    return result


def validate_environment(environment):

    expected = {
        "FUNDS_DB_URL":
            "jdbc:oracle:thin:@//10.30.21.63:1521/FREEPDB1",
        "FUNDS_DB_USER": "FUNDS_APP",
        "FUNDS_DB_SCHEMA": "FUNDS_OWNER",
        "FUNDS_KAFKA_BOOTSTRAP_SERVERS": "127.0.0.1:9092",
        "FUNDS_JWT_ISSUER_URI":
            "http://auth.eftbank.internal:8180/realms/bank-test"
    }

    for key, value in expected.items():

        require(
            environment.get(key) == value,
            f"Unexpected TEST configuration: {key}"
        )

    require(
        bool(environment.get("FUNDS_DB_PASSWORD")),
        "Database credential missing"
    )


def extract_dependencies(jar, directory):

    jar = Path(jar)
    directory = Path(directory)

    require(
        jar.is_file() and not jar.is_symlink(),
        "Invalid application JAR"
    )

    extracted = {}

    with zipfile.ZipFile(jar) as archive:

        for member in archive.infolist():

            if not member.filename.startswith("BOOT-INF/lib/"):
                continue

            name = Path(member.filename).name

            for dependency in DEPENDENCIES:

                pattern = (
                    re.escape(dependency)
                    + r"-[0-9][A-Za-z0-9._+-]*\.jar"
                )

                if not re.fullmatch(pattern, name):
                    continue

                require(
                    dependency not in extracted,
                    "Duplicate packaged dependency"
                )

                require(
                    member.filename == "BOOT-INF/lib/" + name,
                    "Unexpected dependency path"
                )

                require(
                    0 < member.file_size <= 100 * 1024 * 1024,
                    "Invalid dependency size"
                )

                destination = directory / name

                with archive.open(member) as source:
                    with destination.open("xb") as target:
                        shutil.copyfileobj(source, target)

                destination.chmod(0o600)

                extracted[dependency] = destination

    require(
        set(MANDATORY_DEPENDENCIES).issubset(extracted),
        "Required packaged dependencies missing"
    )

    return extracted


class ProbeExecutor:

    def __init__(self, dependencies, environment):

        self.dependencies = dependencies
        self.environment = environment

        self.java = shutil.which("java")

        require(bool(self.java), "Java executable unavailable")

        result = subprocess.run(
            [self.java, "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            env={"PATH": "/usr/bin:/bin"}
        )

        require(
            bool(re.search(r'version "21(?:[."]|$)', result.stderr)),
            "Java 21 required"
        )

    def execute(self, helper, operation, *arguments):

        require(helper in OPERATIONS,
                "Unsupported Java helper")

        require(operation in OPERATIONS[helper],
                "Unsupported probe operation")

        require(
            len(arguments) == OPERATIONS[helper][operation],
            "Incorrect probe argument count"
        )

        require(
            all(isinstance(arg, str) for arg in arguments),
            "Invalid probe argument type"
        )

        source = HELPERS / (helper + ".java")

        require(
            source.is_file() and not source.is_symlink(),
            "Java helper source missing"
        )

        environment = {
            "PATH": "/usr/bin:/bin",
            "LANG": "C.UTF-8"
        }

        if helper == "OracleProbe":

            keys = {
                "FUNDS_DB_URL",
                "FUNDS_DB_USER",
                "FUNDS_DB_PASSWORD",
                "FUNDS_DB_SCHEMA"
            }

        else:

            keys = {
                "FUNDS_KAFKA_BOOTSTRAP_SERVERS",
                "FUNDS_OUTBOX_TOPIC"
            }

        environment.update({
            key: self.environment[key]
            for key in keys
            if key in self.environment
        })

        classpath = os.pathsep.join(
            str(path)
            for path in self.dependencies.values()
        )

        command = [
            self.java,
            "-Xmx256m",
            "--class-path",
            classpath,
            str(source),
            operation,
            *arguments
        ]

        try:

            result = subprocess.run(
                command,
                env=environment,
                capture_output=True,
                text=True,
                timeout=120,
                check=False
            )

        except subprocess.TimeoutExpired:

            raise RuntimeError(
                f"{helper}/{operation} timed out"
            ) from None

        require(
            result.returncode == 0,
            f"{helper}/{operation} failed"
        )

        require(
            0 < len(result.stdout) <= 2 * 1024 * 1024,
            "Invalid probe response size"
        )

        try:

            response = json.loads(result.stdout)

        except json.JSONDecodeError:

            raise ValueError(
                "Invalid probe JSON response"
            ) from None

        require(
            isinstance(response, (dict, list)),
            "Invalid probe response structure"
        )

        return response


@contextmanager
def probe_session(pid, jar=APP_JAR):

    environment = runtime_environment(pid)

    with tempfile.TemporaryDirectory(
        prefix="banking-certification-"
    ) as temporary:

        directory = Path(temporary)
        directory.chmod(0o700)

        dependencies = extract_dependencies(jar, directory)

        yield ProbeExecutor(dependencies, environment)
