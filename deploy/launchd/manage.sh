#!/bin/bash
# CGV Watcher launchd 관리 스크립트 (macOS 사용자 에이전트: 로그인 상태에서 실행, sudo 불필요)
#
#   deploy/launchd/manage.sh install            worker·api·bot·caffeinate 설치 후 시작 (이미 있으면 다시 설치)
#   deploy/launchd/manage.sh uninstall          전부 중지하고 제거
#   deploy/launchd/manage.sh restart [이름]     다시 시작 (이름: worker|api|bot|caffeinate, 없으면 전부)
#   deploy/launchd/manage.sh status             실행 상태, PID, 마지막 종료 코드, 잠자기 방지 상태
#   deploy/launchd/manage.sh logs <이름> [-f]   로그 마지막 50줄 (-f: 계속 보기)
#
# caffeinate 에이전트는 "전원 어댑터에 연결된 동안" 시스템 잠자기를 막는다(caffeinate -s). 화면은 꺼질 수 있다.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$REPO/backend/.venv/bin/python"
LOGDIR="$REPO/data/logs"
AGENTS="$HOME/Library/LaunchAgents"
TEMPLATE="$REPO/deploy/launchd/service.plist.template"
DOMAIN="gui/$(id -u)"
ALL="worker api bot caffeinate"

label() { echo "com.cgvwatcher.$1"; }
plist() { echo "$AGENTS/$(label "$1").plist"; }

args_for() {
  local a
  case "$1" in
    worker) a="$PY -m backend.worker" ;;
    api) a="$PY -m backend.api" ;;
    bot) a="$PY -m backend.bot" ;;
    caffeinate) a="/usr/bin/caffeinate -s" ;;
    *) echo "알 수 없는 이름: $1 (worker|api|bot|caffeinate)" >&2; exit 2 ;;
  esac
  for x in $a; do printf '        <string>%s</string>\n' "$x"; done
}

check() {
  [ -x "$PY" ] || { echo "가상환경이 없습니다: $PY (backend/README.md 설치 참고)" >&2; exit 1; }
  [ -f "$REPO/.env" ] || { echo ".env가 없습니다. .env.example을 복사해 값을 채우세요." >&2; exit 1; }
  (cd "$REPO" && "$PY" -c "
from backend.core.config import load_settings
s = load_settings()
assert s.telegram_bot_token, 'TELEGRAM_BOT_TOKEN이 비어 있습니다'
if not s.admin_telegram_ids:
    print('주의: ADMIN_TELEGRAM_IDS가 비어 있어 관리자 경고는 로그에만 남습니다. 넣은 뒤 restart 하세요.')
") || exit 1
}

install_one() {
  local n="$1" p; p="$(plist "$n")"
  mkdir -p "$AGENTS" "$LOGDIR"
  local args; args="$(args_for "$n")"
  # 템플릿 채우기 (__ARGS__는 여러 줄이라 python으로 치환)
  NAME="$n" REPO_="$REPO" LOGDIR_="$LOGDIR" ARGS_="$args" "$PY" - "$TEMPLATE" "$p" <<'PYEOF'
import os, sys
t = open(sys.argv[1]).read()
for k, v in (("__NAME__", os.environ["NAME"]), ("__REPO__", os.environ["REPO_"]),
             ("__LOGDIR__", os.environ["LOGDIR_"]), ("__ARGS__", os.environ["ARGS_"])):
    t = t.replace(k, v)
open(sys.argv[2], "w").write(t)
PYEOF
  plutil -lint "$p" >/dev/null
  launchctl bootout "$DOMAIN/$(label "$n")" 2>/dev/null || true
  launchctl bootstrap "$DOMAIN" "$p"
  launchctl enable "$DOMAIN/$(label "$n")"
  echo "설치·시작: $(label "$n")"
}

uninstall_one() {
  local n="$1"
  launchctl bootout "$DOMAIN/$(label "$n")" 2>/dev/null && echo "중지: $(label "$n")" || true
  rm -f "$(plist "$n")"
}

status_one() {
  local n="$1" out
  if out="$(launchctl print "$DOMAIN/$(label "$n")" 2>/dev/null)"; then
    local state pid code
    state="$(echo "$out" | awk -F'= ' '/^\tstate = /{print $2; exit}')"
    pid="$(echo "$out" | awk -F'= ' '/^\tpid = /{print $2; exit}')"
    code="$(echo "$out" | awk -F'= ' '/last exit code = /{print $2; exit}')"
    printf '%-11s %-10s pid=%-7s 마지막 종료 코드=%s\n' "$n" "${state:-?}" "${pid:--}" "${code:--}"
  else
    printf '%-11s 설치 안 됨\n' "$n"
  fi
}

cmd="${1:-}"
case "$cmd" in
  install)
    check
    for n in $ALL; do install_one "$n"; done
    echo "로그: $LOGDIR  (상태: $0 status)"
    ;;
  uninstall)
    for n in $ALL; do uninstall_one "$n"; done
    ;;
  restart)
    for n in ${2:-$ALL}; do launchctl kickstart -k "$DOMAIN/$(label "$n")" && echo "다시 시작: $n"; done
    ;;
  status)
    for n in $ALL; do status_one "$n"; done
    echo "--- 잠자기 방지"
    pmset -g assertions | grep -E "PreventSystemSleep|caffeinate" | sed 's/^ */  /' || true
    pmset -g batt | head -1 | sed 's/^/  전원: /'
    ;;
  logs)
    n="${2:?이름: worker|api|bot}"
    f="$LOGDIR/$n.log"
    [ -f "$f" ] || f="$LOGDIR/$n.stderr.log"
    if [ "${3:-}" = "-f" ]; then tail -n 50 -f "$f"; else tail -n 50 "$f"; fi
    ;;
  *)
    sed -n '2,10p' "$0"; exit 2 ;;
esac
