# -*- coding: utf-8 -*-
"""
잠정 감지기 (템플릿 불필요 초안): 화면 상단 HUD(체력바 2개 + 타이머)가 보이는 구간을
라운드로 간주해서 시작/끝 시점을 잡는다. FIGHT/K.O. 템플릿이 아직 없을 때 사용.

사용법:
    python detect_hud.py 경기영상.mp4              ← 감지 + 클립 저장
    python detect_hud.py 경기영상.mp4 --no-cut     ← 감지만 (타임스탬프 확인)
    python detect_hud.py 경기영상.mp4 --debug      ← 10초마다 영역 박스를 그린 프레임을 debug/에 저장
                                                      (hud_config.json 좌표 보정용)

영역 좌표는 hud_config.json (없으면 철권8 기준 잠정값으로 자동 생성, 화면 비율 기준 0~1).
⚠️ 잠정값은 실제 녹화 영상으로 보정 전까지는 어긋날 수 있음 — --debug로 확인 후 조정.
"""

import json
import os
import sys

import cv2
import numpy as np

from detect import CLIP_DIR, PAD_AFTER, PAD_BEFORE, cut_clips, fmt_ts  # 공용 로직 재사용

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HUD_CONFIG = os.path.join(BASE_DIR, "hud_config.json")
DEBUG_DIR = os.path.join(BASE_DIR, "debug")

SAMPLE_INTERVAL = 0.5   # 초 단위 검사 간격
DEBOUNCE = 2            # 상태 전환에 필요한 연속 샘플 수 (0.5s × 2 = 1초 지속 시 인정)
MIN_ROUND_LEN = 10.0    # 이보다 짧은 구간은 라운드로 안 침(초)

# 철권8 HUD 좌표 — Steam 공식 1080p 대전 스크린샷 3장 실측 보정(2026-07-21)
# 판별은 '윤곽선(edge) 밀도': HUD의 UI 테두리·글자는 네 영역 모두에서 edge가 높고,
# 일반 연출/배경 장면은 네 영역이 동시에 높은 경우가 없음. (색 기반은 저체력 바에서 실패)
DEFAULT_CONFIG = {
    "_설명": "화면 비율(0~1) 기준 영역. --debug로 프레임 확인하며 보정할 것.",
    "version": 2,
    "left_bar":  [0.10, 0.060, 0.45, 0.100],
    "right_bar": [0.55, 0.060, 0.90, 0.100],
    "timer":     [0.465, 0.040, 0.535, 0.105],
    "left_name": [0.03, 0.098, 0.20, 0.135],
    "bar_edge_min": 0.085,    # 실측: HUD 최소 0.107 vs 비HUD 최대 0.066
    "name_edge_min": 0.07,    # 실측: HUD 최소 0.108 vs 비HUD 최대 0.045
    "timer_edge_min": 0.09,   # 실측: HUD 최소 0.121
    "bar_vivid_min": 0.30,    # 두 바 중 한쪽은 색이 살아있어야 함(무채색 메뉴 오탐 방지)
}


def load_hud_config():
    if os.path.exists(HUD_CONFIG):
        with open(HUD_CONFIG, encoding="utf-8") as f:
            cfg = json.load(f)
        if cfg.get("version") == DEFAULT_CONFIG["version"]:
            return cfg
        print("[i] 구버전 hud_config.json — 새 기본값으로 갱신합니다")
    with open(HUD_CONFIG, "w", encoding="utf-8") as f:
        json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
    return dict(DEFAULT_CONFIG)


def crop_rel(frame, rect):
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = rect
    return frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]


def vivid_ratio(region_bgr):
    """선명한(채도 높거나 밝은) 픽셀 비율."""
    hsv = cv2.cvtColor(region_bgr, cv2.COLOR_BGR2HSV)
    s, v = hsv[:, :, 1], hsv[:, :, 2]
    mask = ((s > 60) & (v > 80)) | (v > 170)
    return float(np.count_nonzero(mask)) / mask.size


def edge_ratio(region_bgr):
    """윤곽선 픽셀 비율 — HUD의 테두리·눈금·글자가 만드는 고대비 경계."""
    gray = cv2.cvtColor(region_bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 80, 160)
    return float(np.count_nonzero(edges)) / edges.size


def is_in_round(frame, cfg):
    lb, rb = crop_rel(frame, cfg["left_bar"]), crop_rel(frame, cfg["right_bar"])
    return (edge_ratio(lb) >= cfg["bar_edge_min"]
            and edge_ratio(rb) >= cfg["bar_edge_min"]
            and edge_ratio(crop_rel(frame, cfg["left_name"])) >= cfg["name_edge_min"]
            and edge_ratio(crop_rel(frame, cfg["timer"])) >= cfg["timer_edge_min"]
            and max(vivid_ratio(lb), vivid_ratio(rb)) >= cfg["bar_vivid_min"])


def draw_debug(frame, cfg, sec, in_round):
    h, w = frame.shape[:2]
    out = frame.copy()
    for name in ("left_bar", "right_bar", "timer", "left_name"):
        x1, y1, x2, y2 = cfg[name]
        cv2.rectangle(out, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)),
                      (0, 255, 0) if in_round else (0, 0, 255), 2)
    cv2.putText(out, f"{sec:.1f}s in_round={in_round}", (10, h - 15),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    os.makedirs(DEBUG_DIR, exist_ok=True)
    cv2.imwrite(os.path.join(DEBUG_DIR, f"t{sec:07.1f}s.png"), out)


def scan(video, cfg, debug=False, progress=None):
    """HUD 보임/안 보임 상태 전환으로 (시작, 끝) 구간 목록 반환.
    progress(현재초, 전체초, 감지수)를 주면 콘솔 출력 대신 콜백으로 보고."""
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise SystemExit(f"[!] 영상을 열 수 없습니다: {video}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total / fps
    step = max(1, int(fps * SAMPLE_INTERVAL))

    rounds = []
    state = False               # 현재 라운드 중인가
    streak = 0                  # 반대 상태가 연속된 샘플 수
    start_sec = None
    for idx in range(0, total, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            break
        sec = idx / fps
        now = is_in_round(frame, cfg)

        if debug and int(sec * 10) % 100 == 0:       # 10초마다
            draw_debug(frame, cfg, sec, now)

        if now != state:
            streak += 1
            if streak >= DEBOUNCE:                   # 전환 확정 (시점은 전환이 시작된 샘플)
                flip_sec = sec - SAMPLE_INTERVAL * (DEBOUNCE - 1)
                state = now
                streak = 0
                if state:
                    start_sec = flip_sec
                elif start_sec is not None:
                    rounds.append((start_sec, flip_sec))
                    start_sec = None
        else:
            streak = 0

        if idx % (step * 60) == 0:
            if progress:
                progress(sec, duration, len(rounds))
            else:
                print(f"  스캔 중... {sec:6.1f}s / {duration:.1f}s  (라운드 {len(rounds)}개)", end="\r")
    cap.release()
    if not progress:
        print()

    if start_sec is not None:                        # 영상이 라운드 중에 끝남
        rounds.append((start_sec, duration))
    return [(s, e) for s, e in rounds if e - s >= MIN_ROUND_LEN], duration


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        sys.exit(1)
    video = args[0]
    cfg = load_hud_config()

    rounds, duration = scan(video, cfg, debug="--debug" in sys.argv)

    if not rounds:
        print("라운드를 찾지 못했습니다. --debug로 영역 좌표(hud_config.json)를 확인해보세요.")
        return
    print(f"\n감지된 라운드 {len(rounds)}개 (HUD 잠정 방식):")
    for i, (s, e) in enumerate(rounds, 1):
        print(f"  라운드 {i}: {fmt_ts(s)} ~ {fmt_ts(e)}  ({e - s:.1f}초)")

    report = os.path.join(BASE_DIR, "rounds.json")
    with open(report, "w", encoding="utf-8") as f:
        json.dump({"video": video, "method": "hud", "rounds": [{"no": i, "start": s, "end": e}
                                                               for i, (s, e) in enumerate(rounds, 1)]}, f, indent=2)
    print(f"타임스탬프 저장: {report}")

    if "--no-cut" not in sys.argv:
        print("\n클립 잘라내는 중...")
        cut_clips(video, rounds, duration)
        print(f"완료 → {CLIP_DIR}")


if __name__ == "__main__":
    main()
