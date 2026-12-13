#!/usr/bin/env bash
# Prints every span of one recent password check, as recorded by the OTel Collector.
kubectl -n pwcheck logs deploy/otel-collector --since=60s |
  awk '/-> service.name:/ {s=$NF; gsub(/Str\(|\)/, "", s)}
       /^ +Trace ID +:/   {t=$NF}
       /^ +Name +:/       {sub(/^ +Name +: /, ""); print t, s, $0}' > /tmp/spans.txt
tid=$(awk '$3=="POST" && $4=="/breach" {print $1}' /tmp/spans.txt | tail -30 | head -1)
if [ -z "$tid" ]; then echo "No recent traces found - is the traffic script running?"; exit 1; fi
echo "Trace $tid"
awk -v id="$tid" '$1==id {svc=$2; $1=""; $2=""; sub(/^ +/, ""); printf "  %-18s %s\n", svc, $0}' /tmp/spans.txt
