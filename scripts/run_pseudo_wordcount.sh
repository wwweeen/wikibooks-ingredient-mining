#!/usr/bin/env bash
# Hadoop 2.8.5 isolated single-host setup for the cookbook course.
# Run once as hadoop on master. Never sources the existing Hadoop site config.
set -euo pipefail
umask 077
export LC_ALL=C
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $(id -un) == hadoop && $(hostname -s) == master ]] || fail 'Use the hadoop login on master (not root or slave01).'
cd "$HOME"
[[ "$HOME" =~ ^/[A-Za-z0-9/_.-]+$ && -w "$HOME" ]] || fail 'The hadoop home directory must be writable and have a simple absolute path.'
export HADOOP_HOME=/usr/local/hadoop HADOOP_PREFIX=/usr/local/hadoop
export HADOOP_COMMON_HOME="$HADOOP_HOME" HADOOP_HDFS_HOME="$HADOOP_HOME" HADOOP_MAPRED_HOME="$HADOOP_HOME" HADOOP_YARN_HOME="$HADOOP_HOME" YARN_HOME="$HADOOP_HOME"
export JAVA_HOME="${JAVA_HOME:-/usr/lib/jvm/java-1.8.0-openjdk}"
[[ -x "$JAVA_HOME/bin/java" ]] || fail "Java not found at $JAVA_HOME"
export PATH="$JAVA_HOME/bin:$PATH"
unset HADOOP_CLASSPATH CLASSPATH HADOOP_OPTS YARN_OPTS HADOOP_CLIENT_OPTS YARN_CLIENT_OPTS HADOOP_NAMENODE_OPTS HADOOP_DATANODE_OPTS YARN_RESOURCEMANAGER_OPTS YARN_NODEMANAGER_OPTS HADOOP_ROOT_LOGGER YARN_ROOT_LOGGER HADOOP_USER_NAME JAVA_TOOL_OPTIONS _JAVA_OPTIONS
P="$HOME/cookbook-pseudo"
JAR="$HADOOP_HOME/share/hadoop/mapreduce/hadoop-mapreduce-examples-2.8.5.jar"
[[ -r "$JAR" ]] || fail "Missing Hadoop 2.8.5 examples jar: $JAR"
[[ ! -e "$P" && ! -L "$P" ]] || fail "$P already exists; do not rerun setup or format. Keep the logs."
for tool in ss timeout nohup; do command -v "$tool" >/dev/null || fail "Missing command: $tool"; done
awk '$1=="MemAvailable:" {ok=($2>=1740800)} END {exit !ok}' /proc/meminfo || fail 'Need about 1.7 GiB available to start this lab alongside the original services.'
for port in 19000 19010 19020 19064 19070 19401 19402 19403 19404 19408 19410 19411 19412 19413; do
  [[ -z "$(ss -H -lnt "sport = :$port")" ]] || fail "Port $port is already in use; original services have not been changed."
done
mkdir -m 700 -- "$P"
mkdir -p "$P"/{conf,logs,pids,hdfs/name,hdfs/data,nm/local,nm/logs,tmp,evidence}
trap 'printf "Stopped at line %s. Keep this directory; inspect %s/logs. Do not rerun setup.\n" "$LINENO" "$P" >&2' ERR
export HADOOP_CONF_DIR="$P/conf" YARN_CONF_DIR="$P/conf"
export HADOOP_LOG_DIR="$P/logs" YARN_LOG_DIR="$P/logs"
export HADOOP_PID_DIR="$P/pids" YARN_PID_DIR="$P/pids"
export HADOOP_HEAPSIZE=256 YARN_HEAPSIZE=256
export HADOOP_OPTS="-Dcookbook.pseudo.home=$P" YARN_OPTS="-Dcookbook.pseudo.home=$P"
HDFS="$HADOOP_HOME/bin/hdfs"; YARN="$HADOOP_HOME/bin/yarn"
if [[ -r "$HADOOP_HOME/etc/hadoop/log4j.properties" ]]; then
  cp "$HADOOP_HOME/etc/hadoop/log4j.properties" "$P/conf/"
fi
for var in HADOOP_HOME HADOOP_PREFIX HADOOP_COMMON_HOME HADOOP_HDFS_HOME HADOOP_MAPRED_HOME HADOOP_YARN_HOME YARN_HOME JAVA_HOME HADOOP_CONF_DIR YARN_CONF_DIR HADOOP_LOG_DIR YARN_LOG_DIR HADOOP_PID_DIR YARN_PID_DIR HADOOP_HEAPSIZE YARN_HEAPSIZE HADOOP_OPTS YARN_OPTS; do
  printf 'export %s=%q\n' "$var" "${!var}"
done > "$P/env.sh"

# Simplified XML emitter; only fixed values or the checked path above are used.
xml() {
  local kv
  printf '<configuration>\n'
  for kv; do printf '  <property><name>%s</name><value>%s</value></property>\n' "${kv%%=*}" "${kv#*=}"; done
  printf '</configuration>\n'
}
URI=hdfs://127.0.0.1:19000
xml "fs.defaultFS=$URI" "hadoop.tmp.dir=$P/tmp" > "$P/conf/core-site.xml"
xml "dfs.namenode.name.dir=file://$P/hdfs/name" "dfs.datanode.data.dir=file://$P/hdfs/data" \
  dfs.replication=1 dfs.namenode.http-address=127.0.0.1:19070 \
  dfs.datanode.address=127.0.0.1:19010 dfs.datanode.ipc.address=127.0.0.1:19020 \
  dfs.datanode.http.address=127.0.0.1:19064 dfs.datanode.hostname=127.0.0.1 > "$P/conf/hdfs-site.xml"
xml yarn.resourcemanager.hostname=127.0.0.1 \
  yarn.resourcemanager.scheduler.address=127.0.0.1:19401 yarn.resourcemanager.resource-tracker.address=127.0.0.1:19402 \
  yarn.resourcemanager.address=127.0.0.1:19403 yarn.resourcemanager.admin.address=127.0.0.1:19404 \
  yarn.resourcemanager.webapp.address=127.0.0.1:19408 yarn.resourcemanager.recovery.enabled=false \
  yarn.nodemanager.hostname=127.0.0.1 yarn.nodemanager.address=127.0.0.1:19410 \
  yarn.nodemanager.localizer.address=127.0.0.1:19411 yarn.nodemanager.webapp.address=127.0.0.1:19412 \
  "yarn.nodemanager.local-dirs=$P/nm/local" "yarn.nodemanager.log-dirs=$P/nm/logs" \
  yarn.nodemanager.aux-services=mapreduce_shuffle mapreduce.shuffle.port=19413 \
  yarn.nodemanager.resource.memory-mb=1536 yarn.nodemanager.resource.cpu-vcores=2 \
  yarn.scheduler.minimum-allocation-mb=256 yarn.scheduler.maximum-allocation-mb=1536 \
  yarn.nodemanager.vmem-check-enabled=false yarn.nodemanager.pmem-check-enabled=true > "$P/conf/yarn-site.xml"
xml yarn.scheduler.capacity.root.queues=default yarn.scheduler.capacity.root.default.capacity=100 \
  yarn.scheduler.capacity.maximum-am-resource-percent=0.5 > "$P/conf/capacity-scheduler.xml"
xml mapreduce.framework.name=yarn mapreduce.job.ubertask.enable=false \
  yarn.app.mapreduce.am.resource.mb=512 yarn.app.mapreduce.am.command-opts=-Xmx256m \
  mapreduce.map.memory.mb=512 mapreduce.map.java.opts=-Xmx256m \
  mapreduce.reduce.memory.mb=512 mapreduce.reduce.java.opts=-Xmx256m \
  mapreduce.task.io.sort.mb=32 > "$P/conf/mapred-site.xml"

# Explicitly verify the effective configuration before the sole format command.
[[ $("$HDFS" --config "$HADOOP_CONF_DIR" getconf -confKey fs.defaultFS) == "$URI" ]] || fail 'Unexpected HDFS URI; refusing to format.'
[[ $("$HDFS" --config "$HADOOP_CONF_DIR" getconf -confKey dfs.namenode.name.dir) == "file://$P/hdfs/name" ]] || fail 'Unexpected NameNode path; refusing to format.'
[[ -z $(ls -A -- "$P/hdfs/name") ]] || fail 'NameNode directory is not empty; refusing to format.'
"$HDFS" --config "$HADOOP_CONF_DIR" namenode -format -nonInteractive > "$P/logs/format.log" 2>&1

start() {
  local name=$1 command=$2
  nohup "$command" --config "$HADOOP_CONF_DIR" "$name" </dev/null >"$P/logs/$name.console.log" 2>&1 &
  printf '%s\n' "$!" > "$P/pids/$name.pid"
}
port_ready() {
  local name=$1 port=$2 i pid
  pid=$(cat "$P/pids/$name.pid")
  for i in $(seq 1 20); do
    kill -0 "$pid" 2>/dev/null || fail "$name exited; see $P/logs/$name.console.log"
    if timeout 1 bash -c 'true > "/dev/tcp/127.0.0.1/$1"' _ "$port" 2>/dev/null; then return 0; fi
    sleep 1
  done
  fail "$name did not open port $port; see $P/logs/$name.console.log"
}
start namenode "$HDFS"
port_ready namenode 19000
start datanode "$HDFS"
start resourcemanager "$YARN"
port_ready resourcemanager 19403
start nodemanager "$YARN"
port_ready nodemanager 19410
for i in $(seq 1 12); do
  timeout 6 "$HDFS" dfsadmin -report > "$P/evidence/hdfs-report.txt" 2>&1 || true
  timeout 6 "$HDFS" dfsadmin -safemode get > "$P/evidence/hdfs-safe-mode.txt" 2>&1 || true
  timeout 6 "$YARN" node -list > "$P/evidence/yarn-nodes.txt" 2>&1 || true
  if grep -q 'Live datanodes (1)' "$P/evidence/hdfs-report.txt" && grep -q 'Safe mode is OFF' "$P/evidence/hdfs-safe-mode.txt" &&
    grep -Eq '^[[:space:]]*(localhost|127\.0\.0\.1):19410[[:space:]]+RUNNING' "$P/evidence/yarn-nodes.txt"; then break; fi
  sleep 2
done
cat "$P/evidence/hdfs-report.txt" "$P/evidence/hdfs-safe-mode.txt" "$P/evidence/yarn-nodes.txt"
grep -q 'Live datanodes (1)' "$P/evidence/hdfs-report.txt" || fail 'Local DataNode did not register.'
grep -q 'Safe mode is OFF' "$P/evidence/hdfs-safe-mode.txt" || fail 'HDFS is still in safe mode; do not force it off.'
grep -Eq '^[[:space:]]*(localhost|127\.0\.0\.1):19410[[:space:]]+RUNNING' "$P/evidence/yarn-nodes.txt" || fail 'Local NodeManager did not register. Check the isolated logs.'

"$HDFS" dfs -mkdir -p "$URI/user/hadoop/course-wordcount/input"
printf 'spark hadoop spark\nhadoop cookbook\n' | "$HDFS" dfs -put - "$URI/user/hadoop/course-wordcount/input/words.txt"
timeout 180 "$HADOOP_HOME/bin/hadoop" jar "$JAR" wordcount -Dmapreduce.framework.name=yarn \
  "$URI/user/hadoop/course-wordcount/input" "$URI/user/hadoop/course-wordcount/output" 2>&1 | tee "$P/evidence/wordcount.log"
"$HDFS" dfs -test -e "$URI/user/hadoop/course-wordcount/output/_SUCCESS"
"$HDFS" dfs -cat "$URI/user/hadoop/course-wordcount/output/part-r-00000" | tee "$P/evidence/wordcount-output.tsv"
printf 'cookbook\t1\nhadoop\t2\nspark\t2\n' | diff -u - "$P/evidence/wordcount-output.tsv"
JOB=$(grep -oE 'job_[0-9]+_[0-9]+' "$P/evidence/wordcount.log" | tail -n 1)
"$YARN" application -status "application_${JOB#job_}" | tee "$P/evidence/wordcount-yarn.txt"
grep -Eq 'Final-State[[:space:]]*:[[:space:]]*SUCCEEDED' "$P/evidence/wordcount-yarn.txt" || fail 'YARN has not confirmed SUCCEEDED.'
printf '\nWORDCOUNT_YARN_OK %s\nEvidence: %s/evidence\nFor a new shell: source %s/env.sh\n' "$JOB" "$P" "$P"
