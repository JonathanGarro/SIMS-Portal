#!/usr/bin/env bash
# Deploy the current commit to staging (https://staging.rcrcsims.org).
#
#   AWS_PROFILE=sims tools/deploy_staging.sh
#
# Builds the image from a clean export of HEAD, pushes it as staging-<sha>, registers new
# revisions of the staging web and worker task definitions with that image (all other
# settings are kept), runs the migrations as a one-off task, rolls both services and
# smoke-tests the site. Production (service SIMSPortal) is never touched.
# See DEPLOYING.md, "Staging".
set -euo pipefail

export AWS_REGION=${AWS_REGION:-us-east-2}
: "${AWS_PROFILE:?set AWS_PROFILE (e.g. sims)}"
export AWS_PROFILE

CLUSTER=simsportal
WEB_SERVICE=SIMSPortal-staging WEB_FAMILY=simsportal-staging WEB_CONTAINER=flask
WORKER_SERVICE=SIMSPortal-staging-worker WORKER_FAMILY=simsportal-staging-worker WORKER_CONTAINER=worker
REPO=simsportal
URL=https://staging.rcrcsims.org

cd "$(git rev-parse --show-toplevel)"
if [ -n "$(git status --porcelain -- flask_app)" ]; then
	echo "flask_app has uncommitted changes; staging deploys a commit. Commit or stash first." >&2
	exit 1
fi
SHA=$(git rev-parse --short HEAD)
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY=$ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com
IMAGE=$REGISTRY/$REPO:staging-$SHA
echo "Deploying $SHA ($(git rev-parse --abbrev-ref HEAD)) to staging"

# 1. build and push
BUILD=$(mktemp -d)
git archive HEAD flask_app | tar -x -C "$BUILD"
docker build -q --platform linux/amd64 -t "$REPO:staging-$SHA" "$BUILD/flask_app" >/dev/null
rm -rf "$BUILD"
aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null
docker tag "$REPO:staging-$SHA" "$IMAGE"
docker push -q "$IMAGE" >/dev/null
echo "pushed $IMAGE"

# 2. new task definition revisions with the new image (settings stay as they are)
TMP=$(umask 077; mktemp -d)
trap 'rm -rf "$TMP"' EXIT
register() {  # family container -> new revision ARN
	aws ecs describe-task-definition --task-definition "$1" --include TAGS --output json > "$TMP/td.json"
	python3 - "$TMP/td.json" "$IMAGE" "$2" > "$TMP/new.json" <<'EOF'
import json, sys
src = json.load(open(sys.argv[1]))
td = src['taskDefinition']
for k in ('taskDefinitionArn', 'revision', 'status', 'requiresAttributes', 'compatibilities',
          'registeredAt', 'registeredBy', 'deregisteredAt'):
    td.pop(k, None)
if src.get('tags'):
    td['tags'] = src['tags']
next(c for c in td['containerDefinitions'] if c['name'] == sys.argv[3])['image'] = sys.argv[2]
print(json.dumps(td))
EOF
	aws ecs register-task-definition --cli-input-json "file://$TMP/new.json" --query 'taskDefinition.taskDefinitionArn' --output text
}
WEB_TD=$(register $WEB_FAMILY $WEB_CONTAINER)
WORKER_TD=$(register $WORKER_FAMILY $WORKER_CONTAINER)
echo "registered ${WEB_TD##*/} and ${WORKER_TD##*/}"

# 3. migrations, as a one-off task with the web service's network
NETWORK=$(aws ecs describe-services --cluster $CLUSTER --services $WEB_SERVICE --query 'services[0].networkConfiguration' --output json)
TASK=$(aws ecs run-task --cluster $CLUSTER --launch-type FARGATE --task-definition "$WEB_TD" \
	--network-configuration "$NETWORK" \
	--overrides "{\"containerOverrides\":[{\"name\":\"$WEB_CONTAINER\",\"command\":[\"flask\",\"db\",\"upgrade\"],\"environment\":[{\"name\":\"SCHEDULER_ENABLED\",\"value\":\"0\"}]}]}" \
	--query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --cluster $CLUSTER --tasks "$TASK"
CODE=$(aws ecs describe-tasks --cluster $CLUSTER --tasks "$TASK" --query 'tasks[0].containers[0].exitCode' --output text)
if [ "$CODE" != "0" ]; then
	echo "migration task exited with $CODE; services not updated. Logs: aws logs tail /ecs/simsportal-staging --since 15m" >&2
	exit 1
fi
echo "migrations done"

# 4. roll both services
aws ecs update-service --cluster $CLUSTER --service $WEB_SERVICE --task-definition "$WEB_TD" --query 'service.serviceName' --output text >/dev/null
aws ecs update-service --cluster $CLUSTER --service $WORKER_SERVICE --task-definition "$WORKER_TD" --query 'service.serviceName' --output text >/dev/null
aws ecs wait services-stable --cluster $CLUSTER --services $WEB_SERVICE $WORKER_SERVICE
echo "services stable"

# 5. smoke test
FAIL=0
for path in /health / /login /about /library /api/v1/docs; do
	code=$(curl -s -o /dev/null -w '%{http_code}' "$URL$path")
	printf '  %-14s %s\n' "$path" "$code"
	[ "$code" = 200 ] || FAIL=1
done
[ "$FAIL" = 0 ] && echo "staging is on $SHA" || { echo "smoke test failed" >&2; exit 1; }
