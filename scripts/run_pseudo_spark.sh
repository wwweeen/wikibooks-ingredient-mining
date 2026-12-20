#!/usr/bin/env bash
# Run from the repository; this does not start, stop, or reconfigure services.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $(id -un) == hadoop && $(hostname -s) == master ]] || { echo 'Use hadoop on master.' >&2; exit 1; }
cd -- "$(dirname -- "$0")/.."
source "$HOME/cookbook-pseudo/env.sh"
export HADOOP_CONF_DIR="$HOME/cookbook-pseudo/conf" YARN_CONF_DIR="$HOME/cookbook-pseudo/conf"
H=/usr/local/hadoop/bin/hdfs
Y=/usr/local/hadoop/bin/yarn
S=/usr/local/spark/bin/spark-submit
[[ -x "$S" ]] || { echo "Spark not found: $S" >&2; exit 1; }
URI=$("$H" getconf -confKey fs.defaultFS)
[[ "$URI" == hdfs://127.0.0.1:19000 ]] || { echo 'Wrong HDFS instance.' >&2; exit 1; }
export SPARK_LOCAL_IP=127.0.0.1
export PYSPARK_PYTHON=/usr/bin/python3 PYSPARK_DRIVER_PYTHON=/usr/bin/python3
export SPARK_DIST_CLASSPATH="$(/usr/local/hadoop/bin/hadoop classpath)"
expected=$("$PYSPARK_PYTHON" -c 'import json; print(json.load(open("data/full_stats.json"))["recipes_sha256"])')
printf '%s  data/full_recipes.jsonl\n' "$expected" | sha256sum -c -
RUN="spark-$(date +%Y%m%d-%H%M%S)-$$"
LOG="$HOME/cookbook-pseudo/evidence/$RUN"
mkdir -p "$LOG"
trap 'echo "Run stopped. Logs: $LOG" >&2' ERR
"$Y" node -list | tee "$LOG/yarn-nodes.txt"
grep -Eq '^[[:space:]]*(localhost|127\.0\.0\.1):19410[[:space:]]+RUNNING' "$LOG/yarn-nodes.txt"
"$H" dfsadmin -report -live > "$LOG/hdfs-report.txt"
"$H" dfsadmin -safemode get > "$LOG/hdfs-safe-mode.txt"
grep -q 'Live datanodes (1)' "$LOG/hdfs-report.txt"
grep -q 'Safe mode is OFF' "$LOG/hdfs-safe-mode.txt"
"$S" --version 2>&1 | tee "$LOG/spark-version.txt"
"$PYSPARK_PYTHON" --version 2>&1 | tee "$LOG/python-version.txt"
opts=(--master yarn --deploy-mode client --driver-memory 512m --num-executors 1
      --executor-memory 512m --executor-cores 1
      --conf spark.hadoop.fs.defaultFS=hdfs://127.0.0.1:19000
      --conf spark.hadoop.yarn.resourcemanager.address=127.0.0.1:19403
      --conf spark.hadoop.yarn.resourcemanager.scheduler.address=127.0.0.1:19401
      --conf spark.dynamicAllocation.enabled=false
      --conf spark.driver.host=127.0.0.1 --conf spark.driver.bindAddress=127.0.0.1
      --conf spark.yarn.am.memory=384m --conf spark.yarn.am.memoryOverhead=128m
      --conf spark.executor.memoryOverhead=512m --conf spark.yarn.maxAppAttempts=1
      --conf spark.yarn.populateHadoopClasspath=true
      --conf spark.yarn.submit.file.replication=1
      --conf "spark.pyspark.python=$PYSPARK_PYTHON"
      --conf "spark.executorEnv.PYSPARK_PYTHON=$PYSPARK_PYTHON")
"$S" "${opts[@]}" spark_smoke.py 2>&1 | tee "$LOG/spark-preflight.log"
grep -F 'COOKBOOK_PREFLIGHT ' "$LOG/spark-preflight.log"
BASE="$URI/user/hadoop/cookbook-course/$RUN"
"$H" dfs -mkdir -p "$BASE/input" "$BASE/events"
"$H" dfs -put data/full_recipes.jsonl "$BASE/input/recipes.jsonl"
"$H" dfs -cat "$BASE/input/recipes.jsonl" | sha256sum | cut -d ' ' -f1 > "$LOG/recipes-sha256.txt"
echo "$expected" | diff - "$LOG/recipes-sha256.txt"
"$S" "${opts[@]}" --conf spark.eventLog.enabled=true --conf "spark.eventLog.dir=$BASE/events" \
  --py-files common.py spark_rules.py --input "$BASE/input/recipes.jsonl" --output "$BASE/results" \
  --provenance full --partitions 4 2>&1 | tee "$LOG/spark-rules.log"
for name in rules predictions summary; do
  "$H" dfs -test -e "$BASE/results/$name/_SUCCESS"
  "$H" dfs -cat "$BASE/results/$name/part-*" > "$LOG/$name.jsonl"
done
APP=$("$PYSPARK_PYTHON" -c 'import json,re,sys; x=json.load(open(sys.argv[1])); assert x["spark_master"]=="yarn" and x["train_recipes"]+x["test_recipes"]==514 and re.fullmatch(r"application_\d+_\d+",x["spark_app_id"]); print(x["spark_app_id"])' "$LOG/summary.jsonl")
"$Y" application -status "$APP" > "$LOG/spark-yarn.txt"
grep -Eq 'Final-State[[:space:]]*:[[:space:]]*SUCCEEDED' "$LOG/spark-yarn.txt"
"$H" dfs -ls "$BASE/events" > "$LOG/spark-events.txt"
printf '%s\n' "$BASE" > "$LOG/hdfs-run.txt"
cat "$LOG/summary.jsonl"
echo "SPARK_YARN_OK $APP"
echo "Evidence: $LOG"
