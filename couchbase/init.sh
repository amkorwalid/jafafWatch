#!/bin/sh
# Creates the Couchbase cluster, the `agri` bucket, scope `monitor`, its two
# collections and the indexes. Safe to run again. Runs inside the container:
#   docker compose exec couchbase sh /opt/queries/init.sh
# (in Git Bash on Windows, prefix the command with MSYS_NO_PATHCONV=1)
set -e

USER="${CB_USERNAME:-Administrator}"
PASS="${CB_PASSWORD:-password}"
BIN=/opt/couchbase/bin

run_sqlpp() {
  # cbq exits 0 even when a statement fails: look for errors in its output.
  out=$($BIN/cbq -e http://localhost:8093 -u "$USER" -p "$PASS" -q -f "$1" 2>&1)
  if echo "$out" | grep -q '"errors"'; then
    echo "$out"
    return 1
  fi
}

echo "== cluster"
if $BIN/couchbase-cli server-list -c localhost -u "$USER" -p "$PASS" >/dev/null 2>&1; then
  echo "already initialised"
else
  $BIN/couchbase-cli cluster-init -c localhost \
    --cluster-name agri --cluster-username "$USER" --cluster-password "$PASS" \
    --services data,index,query \
    --cluster-ramsize 1024 --cluster-index-ramsize 256 \
    --index-storage-setting default
fi

echo "== bucket agri"
if $BIN/couchbase-cli bucket-list -c localhost -u "$USER" -p "$PASS" | grep -qx 'agri'; then
  echo "already exists"
else
  # Community Edition: couchstore backend only; one node, so no replicas.
  $BIN/couchbase-cli bucket-create -c localhost -u "$USER" -p "$PASS" \
    --bucket agri --bucket-type couchbase --bucket-ramsize 256 \
    --storage-backend couchstore --bucket-replica 0 --wait
fi

echo "== scope and collections"
run_sqlpp /opt/queries/setup.sqlpp

echo "== indexes"
# Collections take a moment to reach the index service: retry a few times.
for attempt in 1 2 3 4 5 6; do
  if run_sqlpp /opt/queries/indexes.sqlpp >/tmp/indexes.log 2>&1; then
    break
  fi
  if [ "$attempt" = 6 ]; then cat /tmp/indexes.log; exit 1; fi
  sleep 5
done

echo "Couchbase ready: bucket agri, scope monitor, collections regions and seasons."
