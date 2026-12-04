# Batch 1 — TEST Release Acceptance

## Certified release

- Application: Banking APP
- Environment: TEST
- Build: 10
- Commit: 29b8ffa7ddc896b3dc9ee93dcaa0d945ddf20d7b
- Certification ID: ffccc364-6774-4f1a-a346-4da038566170
- Mandatory certification checks: 14/14 PASS
- Certification objects verified: 15
- Audit objects verified: 6
- Total published objects verified: 21
- Last Known Good: Build 10
- LKG status: functionally_verified
- LKG promotion: 2026-12-04T05:11:46Z

## Integrity

Certification SHA256:

249318ed1753c70036673a974143bc5f830775b589cd63dcd915df2d1c787529

Manifest SHA256:

11b2ce88e233ea0ee789f48373079aaca716f6ef9e9701a14cbb20eb7f860c29

Backend SHA256:

145c0735de4c161dfe98c04f8c988b6fc8c6e0b6850609a7bfed802a4b7d7a35

Frontend SHA256:

1a25775f36430c4cd105621afaaa07abd9b423bf7b950759d3d4f19015d93d6f

## Reconciliation

- Accept supported Spring Boot Actuator JSON content types.
- Use the authorized TESTUSD004 to TESTUSD005 account pair.
- Preserve dedicated TEST certifier IAM permissions.
- Preserve the Build 10-specific certification read policy.
- Support resumable write-once certification publication.
- Verify evidence before publishing the certification record.
- Preserve the original release and certification identities.

## IAM policy mapping

BankingTestCertifierRole:

- BankingCertifierRemoteCLILogin:
  banking-test-certifier-remote-login-policy.json
- BankingTestEvidenceListing:
  banking-test-certifier-listing-policy.json
- BankingTestEvidenceReadBack:
  banking-test-certifier-readback-policy.json

BankingTestApplicationRole:

- BankingBuild10CertificationRead:
  banking-test-build10-certification-read-policy.json

## Outstanding operational improvements

- Establish Terraform ownership of existing IAM resources.
- Automate evidence-controlled LKG promotion.
- Define reusable least-privilege certification read access.
- Integrate generalized audit tooling publication.
- Provision and isolate UAT in Batch 2.

The Build 10-specific IAM read policy is a scoped exception.

The release uses SHA256 integrity verification, IAM authorization,
conditional S3 writes and SSE-S3 encryption. It is not
cryptographically signed.

Reconciliation changes do not modify or recertify Build 10.
