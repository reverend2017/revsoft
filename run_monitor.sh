#!/usr/bin/env bash
# VM Change Monitor 실행 스크립트
# 사용법: ./run_monitor.sh [감시할_디렉토리]
#
# 예시:
#   ./run_monitor.sh                          # 현재 디렉토리 감시
#   ./run_monitor.sh /home/user/myproject     # 특정 디렉토리 감시
#   ./run_monitor.sh /                        # VM 전체 감시 (느릴 수 있음)

set -e

WATCH_DIR="${1:-$(pwd)}"

# 의존성 확인 및 자동 설치
if ! python3 -c "import watchdog, psutil" 2>/dev/null; then
    echo "필요한 패키지 설치 중..."
    pip3 install -r "$(dirname "$0")/requirements.txt" --quiet
fi

echo "감시 시작: $WATCH_DIR"
python3 "$(dirname "$0")/monitor.py" "$WATCH_DIR"
