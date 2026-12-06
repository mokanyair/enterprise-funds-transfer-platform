#!/bin/bash
set -Eeuo pipefail
export AWS_DEFAULT_REGION=us-east-1 AWS_PAGER=""
rm -f uat-contract.json uat-result.json
args=(--commit "$RELEASE_COMMIT" --build "$RELEASE_BUILD_NUMBER" --certification-id "$CERTIFICATION_ID" --change "$CHANGE_REFERENCE" --output uat-contract.json)
if [[ "$ACTION" == generate ]]; then
    python3 ci/deploy/promotion/promotion-control.py generate "${args[@]}"
    exit 0
fi
[[ "$ACTION" == deploy ]]
python3 ci/deploy/promotion/promotion-control.py verify "${args[@]}"
parameters=$(python3 -c 'import json,os; print(json.dumps({k:[os.environ[v]] for k,v in {"Commit":"RELEASE_COMMIT","Build":"RELEASE_BUILD_NUMBER","CertificationId":"CERTIFICATION_ID","Change":"CHANGE_REFERENCE"}.items()}))')
# Switch to a role with only the restricted UAT document and target.
credentials=$(aws sts assume-role --role-arn arn:aws:iam::866317130608:role/BankingUatExecutionRole --role-session-name "uat-${BUILD_NUMBER:-manual}" --query Credentials --output json)
# Do not expose credentials through shell tracing.
set +x
AWS_ACCESS_KEY_ID=$(python3 -c 'import json,sys; v=json.load(sys.stdin)["AccessKeyId"]; assert isinstance(v,str) and v; print(v)' <<< "$credentials")
AWS_SECRET_ACCESS_KEY=$(python3 -c 'import json,sys; v=json.load(sys.stdin)["SecretAccessKey"]; assert isinstance(v,str) and v; print(v)' <<< "$credentials")
AWS_SESSION_TOKEN=$(python3 -c 'import json,sys; v=json.load(sys.stdin)["SessionToken"]; assert isinstance(v,str) and v; print(v)' <<< "$credentials")
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
unset credentials
caller=$(aws sts get-caller-identity --query Arn --output text)
[[ "$caller" == arn:aws:sts::866317130608:assumed-role/BankingUatExecutionRole/* ]]
id=$(aws ssm send-command --instance-ids i-0217f34a719d4595d --document-name BankingUatDeploy --document-version 1 --parameters "$parameters" --query Command.CommandId --output text)
echo "SSM command: $id"
for ((i=0;i<390;i++)); do
    if aws ssm get-command-invocation --command-id "$id" --instance-id i-0217f34a719d4595d > uat-result.json; then
        status=$(python3 -c 'import json; print(json.load(open("uat-result.json"))["Status"])')
        case "$status" in
            Success) python3 -c 'import json; assert json.load(open("uat-result.json"))["ResponseCode"] == 0'; exit 0;;
            Pending|InProgress|Delayed|Cancelling) ;;
            *) cat uat-result.json; exit 1;;
        esac
    fi
    sleep 5
done
echo "Inspect SSM command $id before retry" >&2
exit 1
