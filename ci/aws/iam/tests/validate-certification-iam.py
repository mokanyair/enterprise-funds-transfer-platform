#!/usr/bin/env python3

"""
Validate IAM identity-policy authorization for Banking APP
TEST certification and UAT release approval roles.

This script performs read-only IAM simulations.
It does not create, modify or delete AWS resources.
"""

import json
import subprocess
import sys

ACCOUNT = "866317130608"

BASE = (
    "arn:aws:s3:::eftabankingnvddatavdc/"
    "jenkins-artifacts/banking-app"
)

ROLES = {
    "certifier": (
        f"arn:aws:iam::{ACCOUNT}:role/"
        "BankingTestCertifierRole"
    ),
    "approver": (
        f"arn:aws:iam::{ACCOUNT}:role/"
        "BankingReleaseApproverRole"
    ),
}

# Operation, action, resource, certifier, approver
TESTS = [
    (
        "Read release",
        "s3:GetObject",
        "releases/validation-probe/manifest.json",
        True, True
    ),
    (
        "Read TEST certification",
        "s3:GetObject",
        "certifications/test/validation-probe/certification.json",
        True, True
    ),
    (
        "Read UAT approval",
        "s3:GetObject",
        "approvals/uat/validation-probe.json",
        False, True
    ),
    (
        "Publish release",
        "s3:PutObject",
        "releases/validation-probe/manifest.json",
        False, False
    ),
    (
        "Publish TEST certification",
        "s3:PutObject",
        "certifications/test/validation-probe/certification.json",
        True, False
    ),
    (
        "Publish TEST audit",
        "s3:PutObject",
        "audit/test/validation-probe.json",
        True, False
    ),
    (
        "Publish UAT approval",
        "s3:PutObject",
        "approvals/uat/validation-probe.json",
        False, True
    ),
    (
        "Publish UAT certification",
        "s3:PutObject",
        "certifications/uat/validation-probe/certification.json",
        False, False
    ),
    (
        "Publish UAT audit",
        "s3:PutObject",
        "audit/uat/validation-probe.json",
        False, False
    ),
    (
        "Delete release",
        "s3:DeleteObject",
        "releases/validation-probe/manifest.json",
        False, False
    ),
    (
        "Delete TEST certification",
        "s3:DeleteObject",
        "certifications/test/validation-probe/certification.json",
        False, False
    ),
    (
        "Delete UAT approval",
        "s3:DeleteObject",
        "approvals/uat/validation-probe.json",
        False, False
    ),
]


def simulate(role, action, resource):

    command = [
        "aws", "iam", "simulate-principal-policy",
        "--policy-source-arn", role,
        "--action-names", action,
        "--resource-arns", resource,
        "--output", "json",
        "--no-cli-pager",
    ]

    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True
    )

    evaluations = json.loads(
        result.stdout
    )["EvaluationResults"]

    if len(evaluations) != 1:
        raise ValueError("Unexpected evaluation count")

    evaluation = evaluations[0]

    if evaluation["EvalResourceName"] != resource:
        raise ValueError("Incorrect simulated resource ARN")

    if evaluation["EvalActionName"] != action:
        raise ValueError("Incorrect simulated action")

    if evaluation.get("MissingContextValues"):
        raise ValueError("Missing simulation context")

    return evaluation["EvalDecision"]


def main():

    passed = 0
    failed = 0

    for name, action, key, certifier, approver in TESTS:

        resource = f"{BASE}/{key}"

        for role_name, expected in [
            ("certifier", certifier),
            ("approver", approver)
        ]:

            try:
                decision = simulate(
                    ROLES[role_name],
                    action,
                    resource
                )

                if expected:
                    success = decision == "allowed"
                else:
                    success = decision in (
                        "implicitDeny",
                        "explicitDeny"
                    )

                if success:
                    passed += 1
                    print(
                        f"PASS: {role_name} | "
                        f"{name} | {decision}"
                    )
                else:
                    failed += 1
                    print(
                        f"FAIL: {role_name} | "
                        f"{name} | {decision}"
                    )

            except (
                ValueError,
                KeyError,
                subprocess.CalledProcessError
            ) as error:

                failed += 1
                print(
                    f"ERROR: {role_name} | "
                    f"{name} | {error}"
                )

    print("\n=== AUTHORIZATION SUMMARY ===")
    print(f"Total:  {passed + failed}")
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")

    if failed or passed != 24:
        return 1

    print("STAGE_6D_S3_AUTHORIZATION_SUCCESS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
