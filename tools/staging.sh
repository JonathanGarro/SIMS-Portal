#!/usr/bin/env bash
# Pause or resume staging (https://staging.rcrcsims.org), or see whether it is running.
#
#   AWS_PROFILE=sims tools/staging.sh down     # stop both tasks: no Fargate cost while paused
#   AWS_PROFILE=sims tools/staging.sh up       # start them again (about 2 minutes)
#   AWS_PROFILE=sims tools/staging.sh status
#
# Paused, the site answers 503 from the load balancer; the database, files and settings
# are kept. Only the staging services change; production is never touched.
set -euo pipefail

export AWS_REGION=${AWS_REGION:-us-east-2}
: "${AWS_PROFILE:?set AWS_PROFILE (e.g. sims)}"
export AWS_PROFILE

CLUSTER=simsportal
SERVICES=(SIMSPortal-staging SIMSPortal-staging-worker)

status() {
	aws ecs describe-services --cluster $CLUSTER --services "${SERVICES[@]}" \
		--query 'services[].[serviceName,desiredCount,runningCount]' --output text |
		awk '{ printf "  %-28s %s\n", $1, ($2 == 0 ? "paused" : $3 "/" $2 " running") }'
}

scale() {
	for service in "${SERVICES[@]}"; do
		aws ecs update-service --cluster $CLUSTER --service "$service" --desired-count "$1" \
			--query 'service.serviceName' --output text >/dev/null
	done
}

case "${1:-status}" in
	down)
		scale 0
		echo "staging paused"
		;;
	up)
		scale 1
		echo "starting staging..."
		aws ecs wait services-stable --cluster $CLUSTER --services "${SERVICES[@]}"
		echo "staging is up: https://staging.rcrcsims.org (health $(curl -s -o /dev/null -w '%{http_code}' https://staging.rcrcsims.org/health))"
		;;
	status)
		status
		;;
	*)
		echo "usage: $0 up|down|status" >&2
		exit 2
		;;
esac
