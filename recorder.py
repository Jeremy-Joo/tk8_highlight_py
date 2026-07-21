# -*- coding: utf-8 -*-
"""
철권8 자동 녹화 (세션 단위)

화면에서 ROUND 1 로고가 감지되면 ShadowPlay 수동 녹화 단축키(기본 Alt+F9)를 눌러
녹화를 시작하고, 철권 프로세스가 종료되거나 장시간 경기가 없으면 녹화를 정지한다.
정지 후에는 cut_games.py를 자동 실행해 게임별 클립으로 분할한다.

세션 전체를 한 파일로 녹화하는 이유(사용자 결정):
- 매치마다 녹화를 껐다 켜면 토글 단축키가 한 번만 어긋나도 이후 전부 반전됨
- 세션당 토글 2번이면 어긋날 기회가 거의 없고, 분할은 cut_games가 더 정확하게 함

사용법:
    python recorder.py            # 상주 감시 시작 (관리자 권한 PowerShell 권장)
    python recorder.py --debug    # 감지 상태 로그 출력
종료: Ctrl+C

사전 준비: NVIDIA 앱 → 인게임 오버레이 켜기, 수동 녹화 단축키가 Alt+F9인지 확인.
필요 패키지: pip install mss keyboard opencv-python
"""

import glob
import json
import os
import subprocess
import sys
import time

import cv2
import keyboard
import mss
import numpy as np

import cut_games
import detect

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DEFAULT_RECORDER_CFG = {
    "monitor": 1,
    "fps": 5,
    "record_hotkey": ["alt", "f9"],
    "process_name": "Polaris-Win64-Shipping.exe",
    "start_confirm_frames": 2,
    "idle_stop_min": 15,
    "video_dir": "%USERPROFILE%\\Videos\\TEKKEN 8",
    "auto_split": True,
    "cooldown_sec": 30,
}


def load_recorder_config():
    """config.json의 recorder 섹션 (없으면 기본값을 써넣음)."""
    cfg_all = cut_games.load_config()
    if "recorder" not in cfg_all:
        cfg_all["recorder"] = DEFAULT_RECORDER_CFG
        try:
            with open(cut_games.CONFIG_PATH, encoding="utf-8") as f:
                on_disk = json.load(f)
        except (OSError, json.JSONDecodeError):
            on_disk = {}
        on_disk["recorder"] = DEFAULT_RECORDER_CFG
        with open(cut_games.CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(on_disk, f, ensure_ascii=False, indent=2)
        print("[i] config.json에 recorder 기본 설정을 추가했습니다.")
    merged = dict(DEFAULT_RECORDER_CFG)
    merged.update(cfg_all["recorder"])
    return merged


def process_alive(name):
    r = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}"],
                       capture_output=True, text=True, errors="replace")
    return name.lower() in r.stdout.lower()


def send_hotkey(keys):
    for k in keys:
        keyboard.press(k)
    time.sleep(0.05)
    for k in reversed(keys):
        keyboard.release(k)


def newest_video(video_dir, after_ts):
    files = [p for p in glob.glob(os.path.join(video_dir, "**", "*.mp4"), recursive=True)
             if os.path.getmtime(p) >= after_ts - 5]
    return max(files, key=os.path.getmtime) if files else None


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main():
    debug = "--debug" in sys.argv
    cfg = load_recorder_config()

    r1_tpl = cut_games.load_round1_template()
    if r1_tpl is None:
        print("[!] templates/round1.png 이 없습니다 (저장소에 포함되어 있어야 정상).")
        sys.exit(1)

    hotkey = cfg["record_hotkey"]
    proc = cfg["process_name"]
    interval = 1.0 / cfg["fps"]
    idle_stop = cfg["idle_stop_min"] * 60
    video_dir = os.path.expandvars(cfg["video_dir"])

    log(f"감시 시작 — 프로세스: {proc}, 단축키: {'+'.join(hotkey)}, "
        f"무활동 정지: {cfg['idle_stop_min']}분, 자동 분할: {cfg['auto_split']}")
    log("ROUND 1 로고가 감지되면 녹화를 시작합니다. 종료는 Ctrl+C")

    state = "IDLE"
    confirm = 0
    session_start = last_activity = 0.0
    cooldown_until = 0.0
    proc_alive = False
    last_proc_check = 0.0

    with mss.MSS() as sct:
        monitor = sct.monitors[cfg["monitor"]]
        while True:
            t0 = time.time()

            if t0 - last_proc_check >= 5.0:
                was = proc_alive
                proc_alive = process_alive(proc)
                last_proc_check = t0
                if debug and was != proc_alive:
                    log(f"철권 프로세스: {'실행 중' if proc_alive else '없음'}")

            if state == "IDLE":
                if not proc_alive:
                    confirm = 0
                    time.sleep(2.0)          # 게임이 없으면 화면 캡처도 쉬어서 부하 최소화
                    continue
                frame = np.array(sct.grab(monitor))
                gray = detect.norm480(cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY))
                hit = cut_games.is_round1_frame(gray, r1_tpl)   # 2단계(로고+숫자) 검증
                confirm = confirm + 1 if hit else 0
                if debug and hit:
                    log(f"ROUND 1 감지 ({confirm}/{cfg['start_confirm_frames']})")
                if confirm >= cfg["start_confirm_frames"] and t0 >= cooldown_until:
                    send_hotkey(hotkey)
                    state, confirm = "RECORDING", 0
                    session_start = last_activity = t0
                    log("녹화 시작 (첫 게임 ROUND 1 감지)")

            else:  # RECORDING
                if proc_alive:
                    frame = np.array(sct.grab(monitor))
                    gray = detect.norm480(cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY))
                    if cut_games.is_round1_frame(gray, r1_tpl):
                        last_activity = t0   # 새 게임이 계속되는 중
                        if debug:
                            log("경기 진행 확인 (ROUND 1)")

                stop_reason = None
                if not proc_alive:
                    stop_reason = "철권 종료"
                elif t0 - last_activity >= idle_stop:
                    stop_reason = f"{cfg['idle_stop_min']}분간 경기 없음"

                if stop_reason:
                    send_hotkey(hotkey)
                    log(f"녹화 정지 ({stop_reason}, 세션 {(t0 - session_start) / 60:.1f}분)")
                    state = "IDLE"
                    cooldown_until = time.time() + cfg["cooldown_sec"]

                    if cfg["auto_split"]:
                        time.sleep(5.0)      # ShadowPlay 파일 저장 대기
                        video = newest_video(video_dir, session_start)
                        if video:
                            log(f"자동 분할 시작: {video}")
                            subprocess.run([sys.executable, os.path.join(BASE_DIR, "cut_games.py"),
                                            video], cwd=BASE_DIR)
                            log("자동 분할 완료 — clips/ 폴더 확인")
                        else:
                            log(f"[!] {video_dir} 에서 새 녹화 파일을 찾지 못했습니다. "
                                "config.json의 recorder.video_dir 확인 필요")

            time.sleep(max(0.0, interval - (time.time() - t0)))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n종료합니다.")
