#!/usr/bin/env bash
# =============================================================================
# dev.sh — 开发环境进程管理器
# =============================================================================
#
# 管理三个应用层服务（数据库/Redis 由 docker-compose 单独管理）：
#   backend   FastAPI (uvicorn --reload, 端口 8000)
#   celery    Celery worker (concurrency = CPU 核数, loglevel=info, 无端口)
#   frontend  Vite 开发服务器 (端口 5173)
#
# 用法：
#   ./scripts/dev.sh <command> [service]
#
# 命令：
#   start   [backend|celery|frontend]   后台启动服务，不传 service 则启动全部
#   stop    [backend|celery|frontend]   发 SIGTERM，6 秒后仍存活则 SIGKILL，不传则停止全部
#   restart [backend|celery|frontend]   stop + start，不传则重启全部
#   status  [backend|celery|frontend]   显示运行状态 + URL，不传则显示全部
#   logs    backend|celery|frontend     tail -f 日志文件到控制台（Ctrl+C 退出）
#
# 典型工作流：
#   ./scripts/dev.sh start            # 启动全部
#   ./scripts/dev.sh status           # 确认状态及访问地址
#   ./scripts/dev.sh logs backend     # 实时查看后端日志
#   ./scripts/dev.sh restart backend  # 热重启单个服务
#   ./scripts/dev.sh stop             # 关闭全部
#
# 日志与 PID 文件位置：
#   backend/logs/uvicorn.{log,pid}
#   backend/logs/celery.{log,pid}
#   frontend/logs/vite.{log,pid}
#
# 边界说明：
#   - 本脚本不管理 PostgreSQL 和 Redis，启动前请确保 docker-compose 已运行
#   - 服务始终在后台运行；使用 logs 子命令查看实时输出
#   - start 前自动检测端口占用，冲突时报错并给出 kill 命令，不会静默失败
#   - start 后等待 1.5 秒确认进程存活，立即捕获启动崩溃
#   - 不传 service 时并行启动，不保证顺序，开发环境自行处理依赖就绪
#   - 日志文件追加写入，每次 start 插入时间戳分隔线；不做自动轮转
#
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

BACKEND_LOGS="$ROOT/backend/logs"
FRONTEND_LOGS="$ROOT/frontend/logs"

SERVICES=(backend celery frontend)

# ── Colors ────────────────────────────────────────────────────────────────────

if [[ -t 1 ]]; then
  RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
  BLUE='\033[0;34m'; BOLD='\033[1m'; RESET='\033[0m'
else
  RED=''; GREEN=''; YELLOW=''; BLUE=''; BOLD=''; RESET=''
fi

# ── Service config ─────────────────────────────────────────────────────────────

_log_file() {
  case "$1" in
    backend)  echo "$BACKEND_LOGS/uvicorn.log" ;;
    celery)   echo "$BACKEND_LOGS/celery.log"  ;;
    frontend) echo "$FRONTEND_LOGS/vite.log"   ;;
  esac
}

_pid_file() {
  case "$1" in
    backend)  echo "$BACKEND_LOGS/uvicorn.pid" ;;
    celery)   echo "$BACKEND_LOGS/celery.pid"  ;;
    frontend) echo "$FRONTEND_LOGS/vite.pid"   ;;
  esac
}

# 返回服务占用的端口，celery 无端口返回空
_port() {
  case "$1" in
    backend)  echo "8000" ;;
    celery)   echo ""     ;;
    frontend) echo "5173" ;;
  esac
}

# 返回 status 行显示的 URL，celery 无 URL
_urls() {
  case "$1" in
    backend)  echo "http://localhost:8000  docs: http://localhost:8000/docs" ;;
    celery)   echo "" ;;
    frontend) echo "http://localhost:5173" ;;
  esac
}

# ── Helpers ────────────────────────────────────────────────────────────────────

is_running() {
  local pid_file
  pid_file=$(_pid_file "$1")
  [[ -f "$pid_file" ]] || return 1
  kill -0 "$(cat "$pid_file")" 2>/dev/null
}

# 检测端口是否被占用，被占用时打印所有占用 PID 并返回 1
_check_port() {
  local svc="$1" port
  port=$(_port "$svc")
  [[ -z "$port" ]] && return 0

  local occupying_pids
  occupying_pids=$(lsof -ti :"$port" 2>/dev/null | tr '\n' ' ' | sed 's/ $//' || true)
  if [[ -n "$occupying_pids" ]]; then
    printf "${RED}[%-8s]${RESET} Error: port %s in use\n" "$svc" "$port"
    printf "         run: ${BOLD}kill %s${RESET}\n" "$occupying_pids"
    return 1
  fi
}

# ── Core ops ───────────────────────────────────────────────────────────────────

do_start() {
  local svc="$1"
  local log_file pid_file
  log_file=$(_log_file "$svc")
  pid_file=$(_pid_file "$svc")

  if is_running "$svc"; then
    printf "${YELLOW}[%-8s]${RESET} already running (PID %s)\n" "$svc" "$(cat "$pid_file")"
    return 0
  fi

  _check_port "$svc" || return 1

  mkdir -p "$(dirname "$log_file")"
  printf '\n=== %s start ===\n' "$(date '+%Y-%m-%d %H:%M:%S')" >> "$log_file"

  case "$svc" in
    backend)
      (cd "$ROOT/backend" && exec uv run uvicorn app.main:app --reload --port 8000) \
        >> "$log_file" 2>&1 &
      ;;
    celery)
      (cd "$ROOT/backend" && exec uv run celery -A app.tasks.celery_app worker --loglevel=info) \
        >> "$log_file" 2>&1 &
      ;;
    frontend)
      (cd "$ROOT/frontend" && exec npm run dev) \
        >> "$log_file" 2>&1 &
      ;;
  esac

  local pid=$!
  echo "$pid" > "$pid_file"

  # 存活检测：等 1.5 秒后确认进程未立即退出
  sleep 1.5
  if ! kill -0 "$pid" 2>/dev/null; then
    rm -f "$pid_file"
    printf "${RED}[%-8s]${RESET} exited immediately — check: %s logs %s\n" \
      "$svc" "$(basename "$0")" "$svc"
    return 1
  fi

  printf "${BLUE}[%-8s]${RESET} log: %s\n" "$svc" "$log_file"
  do_status "$svc"
}

do_stop() {
  local svc="$1"
  local pid_file pid
  pid_file=$(_pid_file "$svc")

  if ! is_running "$svc"; then
    [[ -f "$pid_file" ]] && rm -f "$pid_file"
    printf "${YELLOW}[%-8s]${RESET} not running\n" "$svc"
    return 0
  fi

  pid=$(cat "$pid_file")
  kill "$pid" 2>/dev/null

  # 等待最多 6 秒优雅退出
  local i=0
  while kill -0 "$pid" 2>/dev/null && [[ $i -lt 20 ]]; do
    sleep 0.3
    i=$((i + 1))
  done

  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid" 2>/dev/null
    printf "${RED}[%-8s]${RESET} force killed (PID %s)\n" "$svc" "$pid"
  else
    printf "${RED}[%-8s]${RESET} stopped  (PID %s)\n" "$svc" "$pid"
  fi
  rm -f "$pid_file"
}

do_restart() {
  local svc="$1"
  do_stop "$svc"
  sleep 0.5
  do_start "$svc"
}

do_status() {
  local svc="$1"
  local pid_file urls
  pid_file=$(_pid_file "$svc")
  urls=$(_urls "$svc")

  if is_running "$svc"; then
    if [[ -n "$urls" ]]; then
      printf "${GREEN}[%-8s]${RESET} running  (PID %s)  %s\n" "$svc" "$(cat "$pid_file")" "$urls"
    else
      printf "${GREEN}[%-8s]${RESET} running  (PID %s)\n" "$svc" "$(cat "$pid_file")"
    fi
  elif [[ -f "$pid_file" ]]; then
    rm -f "$pid_file"
    printf "${RED}[%-8s]${RESET} dead     (stale PID removed)\n" "$svc"
  else
    printf "${YELLOW}[%-8s]${RESET} stopped\n" "$svc"
  fi
}

do_logs() {
  local svc="$1"
  local log_file
  log_file=$(_log_file "$svc")

  if [[ ! -f "$log_file" ]]; then
    printf "${RED}Error:${RESET} no log file for %s (%s)\n" "$svc" "$log_file"
    return 1
  fi

  printf "${BLUE}[%-8s]${RESET} %s › Ctrl+C to exit\n\n" "$svc" "$log_file"
  tail -f "$log_file"
}

# ── Dispatch ───────────────────────────────────────────────────────────────────

usage() {
  printf "${BOLD}Usage:${RESET} %s <command> [service]\n\n" "$(basename "$0")"
  printf "${BOLD}Commands:${RESET}\n"
  printf "  start    [backend|celery|frontend]   Start service(s)   (default: all)\n"
  printf "  stop     [backend|celery|frontend]   Stop service(s)    (default: all)\n"
  printf "  restart  [backend|celery|frontend]   Restart service(s) (default: all)\n"
  printf "  status   [backend|celery|frontend]   Show status + URL  (default: all)\n"
  printf "  logs      backend|celery|frontend    Follow log (Ctrl+C to exit)\n"
}

validate_service() {
  case "$1" in
    backend|celery|frontend|"") ;;
    *)
      printf "${RED}Error:${RESET} unknown service '%s'\n\n" "$1"
      usage
      exit 1
      ;;
  esac
}

run_for() {
  local fn="$1" svc="$2"
  if [[ -z "$svc" ]]; then
    for s in "${SERVICES[@]}"; do "$fn" "$s" || true; done
  else
    "$fn" "$svc"
  fi
}

CMD="${1:-}"
SVC="${2:-}"

[[ -z "$CMD" ]] && { usage; exit 0; }
validate_service "$SVC"

case "$CMD" in
  start)   run_for do_start   "$SVC" ;;
  stop)    run_for do_stop    "$SVC" ;;
  restart) run_for do_restart "$SVC" ;;
  status)  run_for do_status  "$SVC" ;;
  logs)
    if [[ -z "$SVC" ]]; then
      printf "${RED}Error:${RESET} 'logs' requires a specific service\n"
      exit 1
    fi
    do_logs "$SVC"
    ;;
  *)
    printf "${RED}Error:${RESET} unknown command '%s'\n\n" "$CMD"
    usage
    exit 1
    ;;
esac
