#!/usr/bin/env bash
set -euo pipefail

mode=${1:-yarn}
if [[ "$mode" != yarn && "$mode" != hdfs-local ]]; then
    echo "Usage: run-hadoop.sh [yarn|hdfs-local]" >&2
    exit 2
fi

run_dir=$(mktemp -d "/results/${mode}-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
chmod 755 "$run_dir"
export HADOOP_LOG_DIR="$run_dir/daemons"
export YARN_LOG_DIR="$HADOOP_LOG_DIR"
export HADOOP_HEAPSIZE_MAX=384m
mkdir -p "$HADOOP_LOG_DIR"
exec > >(tee "$run_dir/run.log") 2>&1
echo "Run directory: $run_dir"
echo "Mode: $mode"

cleanup() {
    local status=$?
    trap - EXIT
    set +e
    if [[ "$mode" == yarn ]]; then
        yarn --daemon stop nodemanager
        yarn --daemon stop resourcemanager
    fi
    hdfs --daemon stop datanode
    hdfs --daemon stop namenode
    exit "$status"
}
trap cleanup EXIT

retry() {
    local attempt
    for attempt in {1..45}; do
        if "$@"; then return 0; fi
        sleep 2
    done
    echo "Service did not become ready: $*" >&2
    return 1
}

has_datanode() {
    local report
    report=$(hdfs dfsadmin -report -live 2>/dev/null) &&
        grep -q 'Live datanodes (1)' <<< "$report"
}

has_nodemanager() {
    local report
    report=$(yarn node -list 2>/dev/null) &&
        grep -Eq 'Total Nodes:[[:space:]]+1|Total Nodes:1' <<< "$report"
}

python3 - <<'PY'
from pathlib import Path
from shutil import copyfile
from pipeline import TRIPS, ZONES, download

stage = Path("/tmp/taxi-input")
stage.mkdir(exist_ok=True)
for url in (TRIPS, ZONES):
    name = url.rsplit("/", 1)[-1]
    local = Path("/input") / name
    if local.is_file():
        copyfile(local, stage / name)
    else:
        download(url, stage / name)
PY

hdfs version
hdfs namenode -format -nonInteractive
hdfs --daemon start namenode
hdfs --daemon start datanode
retry has_datanode
timeout 90s hdfs dfsadmin -safemode wait
hdfs dfsadmin -report -live
hdfs dfs -mkdir -p /taxi/input "/user/$(id -un)"
hdfs dfs -put /tmp/taxi-input/yellow_tripdata_2024-01.parquet /taxi/input/
hdfs dfs -put /tmp/taxi-input/taxi_zone_lookup.csv /taxi/input/
hdfs dfs -ls /taxi/input

if [[ "$mode" == yarn ]]; then
    yarn --daemon start resourcemanager
    yarn --daemon start nodemanager
    retry has_nodemanager
    yarn node -list
    master=yarn
    spark_options=(--deploy-mode client --num-executors 2 --executor-cores 1
        --executor-memory 768m --conf spark.dynamicAllocation.enabled=false
        --conf spark.yarn.am.memory=512m)
else
    master='local[4]'
    spark_options=()
fi

spark-submit --master "$master" "${spark_options[@]}" pipeline.py \
    --master "$master" --hdfs-dir hdfs://127.0.0.1:9000/taxi/input \
    --output "$run_dir/dashboard-hadoop.html"
chmod 644 "$run_dir/dashboard-hadoop.html"
python3 verify.py dashboard-local.html "$run_dir/dashboard-hadoop.html" |
    tee "$run_dir/comparison.txt"
echo "Completed: $run_dir"
