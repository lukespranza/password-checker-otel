#!/usr/bin/env bash
# Sends a steady mix of requests to the gateway so the dashboards have data.
# Usage: ./scripts/traffic.sh [gateway-url] [duration-seconds]
URL="${1:-http://44.41.4.200}"
DURATION="${2:-120}"

LONG=$(head -c 200 /dev/zero | tr '\0' 'A')
WEAK=("password123" "qwerty" "letmein" "Summer2024" "abc123")
end=$(( $(date +%s) + DURATION ))
ok=0
rejected=0
failed=0

echo "Sending traffic to $URL for ${DURATION}s (Ctrl+C to stop)"
while [ "$(date +%s)" -lt "$end" ]; do
  r=$((RANDOM % 10))
  if [ "$r" -eq 0 ]; then
    body='{"password":""}'                      # malformed: empty
  elif [ "$r" -eq 1 ]; then
    body="{\"password\":\"$LONG\"}"              # malformed: oversized
  elif [ "$r" -le 5 ]; then
    body="{\"password\":\"${WEAK[$((RANDOM % ${#WEAK[@]}))]}\"}"
  else
    body="{\"password\":\"$(head -c 12 /dev/urandom | base64 | tr -d '/+=')\"}"
  fi
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 5 -X POST "$URL/check" \
    -H 'Content-Type: application/json' -d "$body")
  case "$code" in
    200) ok=$((ok + 1)) ;;
    400) rejected=$((rejected + 1)) ;;
    *)   failed=$((failed + 1)) ;;
  esac
  sleep 0.2
done
echo "Done: $ok accepted (200), $rejected rejected (400), $failed other/failed"
