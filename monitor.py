#!/usr/bin/env python3
"""
VM Change Monitor
Claude Code가 VM에서 웹사이트를 구축하는 동안 발생하는 변화를 실시간으로 확인합니다.

감시 항목:
  - 파일 시스템 변화 (생성 / 수정 / 삭제)
  - 새로운 프로세스
  - 네트워크 포트 변화
  - 시스템 리소스 (CPU / 메모리 / 디스크)

사용법:
  python3 monitor.py [감시할_디렉토리]   (기본값: 현재 디렉토리)
  python3 monitor.py /home/user/myproject
"""

import os
import sys
import time
import threading
import signal
from datetime import datetime
from pathlib import Path
from collections import defaultdict

import psutil
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

# ──────────────────────────────────────────────
# ANSI 색상 코드
# ──────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
RED    = "\033[91m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
BLUE   = "\033[94m"
MAGENTA= "\033[95m"
CYAN   = "\033[96m"
WHITE  = "\033[97m"
GRAY   = "\033[90m"

def ts():
    """현재 시각 문자열 반환 (HH:MM:SS)"""
    return datetime.now().strftime("%H:%M:%S")

def print_header(title: str):
    width = 70
    print(f"\n{BOLD}{CYAN}{'─' * width}{RESET}")
    print(f"{BOLD}{CYAN}  {title}{RESET}")
    print(f"{BOLD}{CYAN}{'─' * width}{RESET}\n")

def log(icon: str, color: str, category: str, message: str):
    print(f"{GRAY}{ts()}{RESET}  {color}{icon} [{category}]{RESET}  {message}")


# ──────────────────────────────────────────────
# 1. 파일 시스템 감시
# ──────────────────────────────────────────────
# 변화가 너무 많을 때 콘솔이 넘치지 않도록 무시할 패턴
IGNORE_PATTERNS = {
    ".git", "__pycache__", ".pyc", ".pyo",
    "node_modules/.cache", ".DS_Store",
}

def _should_ignore(path: str) -> bool:
    for pat in IGNORE_PATTERNS:
        if pat in path:
            return True
    return False


class ChangeHandler(FileSystemEventHandler):
    def on_created(self, event):
        if _should_ignore(event.src_path):
            return
        kind = "디렉토리" if event.is_directory else "파일"
        log("✚", GREEN, f"생성 {kind}", event.src_path)

    def on_modified(self, event):
        if event.is_directory or _should_ignore(event.src_path):
            return
        log("✎", YELLOW, "수정 파일", event.src_path)

    def on_deleted(self, event):
        if _should_ignore(event.src_path):
            return
        kind = "디렉토리" if event.is_directory else "파일"
        log("✖", RED, f"삭제 {kind}", event.src_path)

    def on_moved(self, event):
        if _should_ignore(event.src_path):
            return
        log("➜", BLUE, "이동/이름변경", f"{event.src_path}  →  {event.dest_path}")


# ──────────────────────────────────────────────
# 2. 프로세스 변화 감시
# ──────────────────────────────────────────────
def _proc_info(proc: psutil.Process) -> dict:
    try:
        return {
            "pid":  proc.pid,
            "name": proc.name(),
            "cmd":  " ".join(proc.cmdline())[:120],
        }
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return {}


def watch_processes(interval: float = 2.0, stop_event: threading.Event = None):
    known_pids = {p.pid for p in psutil.process_iter()}
    while not stop_event.is_set():
        time.sleep(interval)
        current = {p.pid: p for p in psutil.process_iter()}
        current_pids = set(current.keys())

        new_pids = current_pids - known_pids
        gone_pids = known_pids - current_pids

        for pid in new_pids:
            info = _proc_info(current[pid])
            if info:
                log("▶", GREEN, "새 프로세스",
                    f"PID {info['pid']:6d}  {BOLD}{info['name']}{RESET}  {GRAY}{info['cmd']}{RESET}")

        for pid in gone_pids:
            log("■", GRAY, "종료 프로세스", f"PID {pid:6d}")

        known_pids = current_pids


# ──────────────────────────────────────────────
# 3. 네트워크 포트 변화 감시
# ──────────────────────────────────────────────
def _get_open_ports() -> set:
    try:
        conns = psutil.net_connections(kind="inet")
        return {
            (c.laddr.ip, c.laddr.port, c.status)
            for c in conns
            if c.laddr and c.status in ("LISTEN", "ESTABLISHED")
        }
    except psutil.AccessDenied:
        return set()


def watch_ports(interval: float = 3.0, stop_event: threading.Event = None):
    known_ports = _get_open_ports()
    while not stop_event.is_set():
        time.sleep(interval)
        current_ports = _get_open_ports()

        opened = current_ports - known_ports
        closed = known_ports - current_ports

        for ip, port, status in sorted(opened):
            log("🔌", MAGENTA, "포트 열림",
                f"{BOLD}{ip}:{port}{RESET}  ({status})"
                + _port_hint(port))

        for ip, port, status in sorted(closed):
            log("🔒", GRAY, "포트 닫힘", f"{ip}:{port}  ({status})")

        known_ports = current_ports


def _port_hint(port: int) -> str:
    hints = {
        80: "  ← HTTP",
        443: "  ← HTTPS",
        3000: "  ← Node/React dev server",
        3001: "  ← Node dev server",
        4000: "  ← 개발 서버",
        5000: "  ← Flask / 개발 서버",
        5173: "  ← Vite dev server",
        8000: "  ← Django / HTTP server",
        8080: "  ← 웹 서버",
        8888: "  ← Jupyter",
        5432: "  ← PostgreSQL",
        3306: "  ← MySQL",
        6379: "  ← Redis",
        27017:"  ← MongoDB",
    }
    return hints.get(port, "")


# ──────────────────────────────────────────────
# 4. 시스템 리소스 요약 (주기적 출력)
# ──────────────────────────────────────────────
def watch_resources(interval: float = 15.0, stop_event: threading.Event = None):
    while not stop_event.is_set():
        time.sleep(interval)
        try:
            cpu  = psutil.cpu_percent(interval=1)
            mem  = psutil.virtual_memory()
            disk = psutil.disk_usage("/")

            cpu_color  = RED if cpu > 80 else YELLOW if cpu > 50 else GREEN
            mem_color  = RED if mem.percent > 85 else YELLOW if mem.percent > 60 else GREEN
            disk_color = RED if disk.percent > 90 else YELLOW if disk.percent > 70 else GREEN

            summary = (
                f"CPU {cpu_color}{cpu:5.1f}%{RESET}  |  "
                f"메모리 {mem_color}{mem.percent:5.1f}%{RESET} "
                f"({mem.used // 1024**2:,}MB / {mem.total // 1024**2:,}MB)  |  "
                f"디스크 {disk_color}{disk.percent:5.1f}%{RESET} "
                f"({disk.used // 1024**3:.1f}GB / {disk.total // 1024**3:.1f}GB)"
            )
            log("📊", CYAN, "리소스", summary)
        except Exception:
            pass


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────
def main():
    watch_dir = sys.argv[1] if len(sys.argv) > 1 else os.getcwd()
    watch_path = Path(watch_dir).resolve()

    if not watch_path.exists():
        print(f"{RED}오류: 경로를 찾을 수 없습니다 → {watch_path}{RESET}")
        sys.exit(1)

    print_header(f"VM Change Monitor  —  감시 디렉토리: {watch_path}")
    print(f"  {GREEN}✚ 생성{RESET}   {YELLOW}✎ 수정{RESET}   {RED}✖ 삭제{RESET}   "
          f"{BLUE}➜ 이동{RESET}   {MAGENTA}🔌 포트{RESET}   {CYAN}📊 리소스{RESET}\n")
    print(f"  {GRAY}중지: Ctrl+C{RESET}\n")

    stop_event = threading.Event()

    # 파일 시스템 옵저버
    observer = Observer()
    observer.schedule(ChangeHandler(), str(watch_path), recursive=True)
    observer.start()

    # 백그라운드 스레드들
    threads = [
        threading.Thread(target=watch_processes,
                         kwargs={"stop_event": stop_event}, daemon=True),
        threading.Thread(target=watch_ports,
                         kwargs={"stop_event": stop_event}, daemon=True),
        threading.Thread(target=watch_resources,
                         kwargs={"stop_event": stop_event}, daemon=True),
    ]
    for t in threads:
        t.start()

    # 초기 리소스 스냅샷 출력
    try:
        cpu  = psutil.cpu_percent(interval=1)
        mem  = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        ports = _get_open_ports()
        print(f"  {BOLD}초기 상태{RESET}")
        print(f"  CPU: {cpu:.1f}%  |  메모리: {mem.percent:.1f}%  |  디스크: {disk.percent:.1f}%")
        if ports:
            listen = sorted({p for _, p, s in ports if s == "LISTEN"})
            print(f"  현재 열린 LISTEN 포트: {', '.join(str(p) for p in listen)}")
        print()
    except Exception:
        pass

    # Ctrl+C 처리
    def handle_signal(sig, frame):
        print(f"\n{YELLOW}모니터링 종료 중...{RESET}")
        stop_event.set()
        observer.stop()
        observer.join()
        print(f"{GREEN}종료 완료.{RESET}")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    # 메인 스레드 대기
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        handle_signal(None, None)


if __name__ == "__main__":
    main()
