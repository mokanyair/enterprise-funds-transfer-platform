#!/usr/bin/env python3
"""Create UAT-only certification tree from the reviewed repository checkout."""
import shutil,sys
from pathlib import Path
root=Path(sys.argv[1]).resolve()
src=root/'ci/deploy/certification'; dst=root/'ci/deploy/certification-uat'
if dst.exists(): raise SystemExit('UAT certification tree already exists')
shutil.copytree(src,dst,ignore=shutil.ignore_patterns('__pycache__','tests'))
def edit(name,pairs):
    p=dst/name; t=p.read_text()
    for old,new in pairs:
        if old not in t: raise ValueError(f'Missing expected source in {name}: {old}')
        t=t.replace(old,new)
    p.write_text(t)
edit('run-certification.py', [('readiness_gate("test")','readiness_gate("uat")'),('check_frontend("test")','check_frontend("uat")')])
edit('check-infrastructure.py', [('environment == "test"','environment == "uat"'),('validate-readiness.sh','validate-uat-readiness.sh')])
edit('execute-probes.py', [('10.30.21.63','10.30.21.131'),('bank-test','bank-uat')])
edit('write-certification.py', [('"test"','"uat"')])
edit('certify-test.py', [('TESTUSD004','UATUSD001'),('TESTUSD005','UATUSD002'),('TEST customer','UAT customer'),('LIVE_TEST_CERTIFICATION_SUCCESS','LIVE_UAT_CERTIFICATION_SUCCESS')])
(dst/'certify-test.py').rename(dst/'certify-uat.py')
edit('publish-certification.py', [('args.environment != "test"','args.environment != "uat"'),('BankingTestCertifierRole','BankingUatCertifierRole')])
edit('check-banking-api.py', [('bank-test','bank-uat'),('TEST accounts','UAT accounts')])
edit('run-banking-checks.py', [('TESTUSD','UATUSD'),('TEST accounts','UAT accounts')])
edit('transaction-journal.py', [('"environment": "test"','"environment": "uat"')])
edit('check-infrastructure.py', [('Only TEST is currently enabled','Only UAT is currently enabled')])
edit('publish-certification.py', [('Live publication enabled only for TEST','Live publication enabled only for UAT'),('Dedicated TEST certifier role required','Dedicated UAT certifier role required')])

# Adapt Java certification helpers to the UAT environment.
edit('helpers/OracleProbe.java', [
    ('10.30.21.63', '10.30.21.131'),
    ('Unexpected TEST database configuration',
     'Unexpected UAT database configuration')
])

edit('helpers/KafkaProbe.java', [
    ('Unexpected TEST Kafka endpoint',
     'Unexpected UAT Kafka endpoint')
])

# Reject TEST-specific endpoint and identity leakage.
for path in dst.rglob('*'):
    if path.is_file() and path.suffix in (
        '.py', '.java', '.sh', '.json', '.yaml', '.yml'
    ):
        content = path.read_text()
        for forbidden in (
            '10.30.21.63',
            'bank-test',
            'TESTUSD',
            'BankingTestCertifierRole',
            'localhost:5173'
        ):
            if forbidden in content:
                raise ValueError(
                    f'TEST configuration leakage: {path}: {forbidden}'
                )

print('UAT_CERTIFICATION_TREE_CREATED')
