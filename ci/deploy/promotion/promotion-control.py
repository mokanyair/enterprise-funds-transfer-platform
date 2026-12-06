#!/usr/bin/env python3
"""Derive promotion contracts from authoritative S3 evidence; bind independent approval."""
import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import tempfile
from pathlib import Path

BASE = 'jenkins-artifacts/banking-app'
BUCKET = 'eftabankingnvddatavdc'
ROLE = 'arn:aws:sts::866317130608:assumed-role/BankingReleaseApproverRole/'

def require(ok, message):
    if not ok:
        raise ValueError(message)

def aws(*args):
    return subprocess.check_output(['aws', *args, '--region', 'us-east-1', '--output', 'json'], text=True, timeout=60)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def get(key, path):
    aws('s3api', 'get-object', '--bucket', BUCKET, '--key', key, str(path))

def put(key, path):
    # Conditional creation; an existing identical object is safe to reuse.
    try:
        aws('s3api', 'put-object', '--bucket', BUCKET, '--key', key, '--body', str(path), '--if-none-match', '*', '--server-side-encryption', 'AES256', '--content-type', 'application/json')
    except subprocess.CalledProcessError:
        pass
    with tempfile.TemporaryDirectory() as tmp:
        check = Path(tmp)/'readback'
        get(key, check)
        require(check.read_bytes() == path.read_bytes(), 'Immutable object differs')

def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['generate','approve','verify'])
    p.add_argument('--commit', required=True)
    p.add_argument('--build', required=True, type=int)
    p.add_argument('--certification-id', required=True)
    p.add_argument('--change', required=True)
    p.add_argument('--output', required=True)
    a = p.parse_args()
    require(re.fullmatch('[0-9a-f]{40}', a.commit), 'Invalid commit')
    require(a.build > 0, 'Invalid build')
    require(re.fullmatch('[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', a.certification_id), 'Invalid certification ID')
    require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,79}', a.change), 'Invalid change reference')
    suffix = f'{a.commit}/build-{a.build}/{a.certification_id}'
    cert = f'{BASE}/certifications/test/{suffix}'
    release = f'{BASE}/releases/{a.commit}/build-{a.build}'
    contract_key = f'{BASE}/contracts/uat/{suffix}/contract.json'
    approval_key = f'{BASE}/approvals/uat/{suffix}/{a.change}.json'
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp); (d/'evidence').mkdir()
        get(release+'/manifest.json', d/'manifest.json')
        get(cert+'/certification.json', d/'certification.json')
        for n in range(1,15):
            name = f'TC{n:02}.json'; get(cert+'/evidence/'+name, d/'evidence'/name)
        subprocess.run(['python3', str(here/'generate-contract.py'), '--manifest', str(d/'manifest.json'), '--certification', str(d/'certification.json'), '--evidence-dir', str(d/'evidence'), '--target', str(here.parents[1]/'config/targets/uat.json'), '--output', str(d/'contract.json')], check=True)
        contract = json.loads((d/'contract.json').read_text())
        require(contract['release_commit']==a.commit and contract['release_build_number']==a.build and contract['test_certification_id']==a.certification_id, 'Release identity mismatch')
        if a.action == 'generate':
            put(contract_key, d/'contract.json')
        else:
            get(contract_key, d/'published.json')
            require((d/'published.json').read_bytes()==(d/'contract.json').read_bytes(), 'Published contract mismatch')
            expected = {'schema_version':1,'decision':'approved','target_environment':'uat','contract_sha256':digest(d/'contract.json'),'contract_key':contract_key,'change_reference':a.change}
            if a.action == 'approve':
                caller=json.loads(aws('sts','get-caller-identity'))['Arn']
                require(caller.startswith(ROLE), 'Independent approver role required')
                expected['approver']=caller
                (d/'approval.json').write_text(json.dumps(expected,sort_keys=True,indent=2)+'\n')
                put(approval_key,d/'approval.json')
            else:
                get(approval_key,d/'approval.json')
                actual=json.loads((d/'approval.json').read_text())
                caller=actual.pop('approver','')
                require(caller.startswith(ROLE) and actual==expected,'Approval mismatch')
        with Path(a.output).open('x') as f:
            json.dump(contract,f,indent=2); f.write('\n')
    print('PROMOTION_'+a.action.upper()+'_SUCCESS')

if __name__=='__main__':
    main()
