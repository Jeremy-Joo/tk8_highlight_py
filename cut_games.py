# -*- coding: utf-8 -*-
"""
장시간 녹화(예: 1시간)를 게임(매치) 단위로 잘라낸다.

라운드들을 감지한 뒤, 라운드 사이 간격이 짧으면(기본 45초 이하) 같은 게임으로 묶고
간격이 길면(캐릭터 선택·로딩·로비 화면) 다른 게임으로 나눈다.

사용법:
    python cut_games.py 녹화영상.mp4               ← 게임별 클립 저장 (clips/영상_game01.mp4 ...)
    python cut_games.py 녹화영상.mp4 --no-cut      ← 감지만 (게임 목록 확인)
    python cut_games.py 녹화영상.mp4 --gap 60      ← 게임 구분 간격 조절(초, 기본 45)

감지 방식은 자동 선택:
    templates/fight*.png 있으면 → 템플릿 매칭 (detect.py 방식, 정밀)
    없으면                     → HUD 잠정 방식 (detect_hud.py 방식)
"""

import json
import os
import sys

import cv2

import detect
import detect_hud

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_GAP = 35.0    # 라운드 간격(10~15초)과 게임 간격(30초+) 사이의 잠정값 — 로고 감지의 보조 수단

# "ROUND 1" 로고 감지 (게임의 첫 라운드 판별 — 유튜브 실측 기반, 2026-07-21)
# 1단계: 로고 전체 매칭 ≥ FULL_MIN (ROUND 2/3도 0.6대까지 올라옴)
# 2단계: 템플릿 오른쪽 숫자 '1' 부분만 재검증 ≥ DIGIT_MIN (ROUND 3은 0.115로 확실히 떨어짐)
ROUND1_FULL_MIN = 0.55
ROUND1_DIGIT_MIN = 0.50
DIGIT_X_FRAC = 0.77          # round1.png에서 숫자가 시작되는 가로 위치(비율)


def load_round1_template():
    path = os.path.join(detect.TPL_DIR, "round1.png")
    if not os.path.exists(path):
        return None
    return cv2.imread(path, cv2.IMREAD_GRAYSCALE)


def is_round1_frame(gray480, tpl):
    """정규화된 프레임에서 ROUND 1 로고 2단계 검증."""
    th, tw = tpl.shape
    if gray480.shape[0] < th or gray480.shape[1] < tw:
        return False
    res = cv2.matchTemplate(gray480, tpl, cv2.TM_CCOEFF_NORMED)
    _, full, _, (x, y) = cv2.minMaxLoc(res)
    if full < ROUND1_FULL_MIN:
        return False
    d0 = int(tw * DIGIT_X_FRAC)
    digit_tpl = tpl[:, d0:]
    patch = gray480[y:y + th, x + d0:x + tw]
    if patch.shape != digit_tpl.shape:
        return False
    dscore = cv2.minMaxLoc(cv2.matchTemplate(patch, digit_tpl, cv2.TM_CCOEFF_NORMED))[1]
    return dscore >= ROUND1_DIGIT_MIN


def find_round1_starts(video, rounds, tpl, progress=None):
    """각 라운드 시작 부근 프레임에서 ROUND 1 로고 여부 → 라운드별 True/False 목록."""
    flags = [False] * len(rounds)
    if tpl is None or not rounds:
        return flags
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    for i, (start, _end) in enumerate(rounds):
        if progress:
            progress(f"게임 경계 확인 중... 라운드 {i + 1}/{len(rounds)}")
        for dt in (-1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5):
            t = max(0.0, start + dt)
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
            ok, frame = cap.read()
            if not ok:
                continue
            gray = detect.norm480(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
            if is_round1_frame(gray, tpl):
                flags[i] = True
                break
    cap.release()
    return flags


def detect_rounds(video, threshold, progress=None):
    """템플릿이 있으면 템플릿 방식, 없으면 HUD 방식으로 라운드 감지."""
    starts, ends = detect.load_templates()
    if starts:
        print(f"감지 방식: 템플릿 매칭 (시작 {len(starts)}개, 끝 {len(ends)}개, 임계값 {threshold})")
        events, duration = detect.scan_video(video, starts, ends, threshold, progress=progress)
        return detect.pair_rounds(events, duration), duration
    print("감지 방식: HUD 잠정 (templates/ 에 템플릿이 없음)")
    cfg = detect_hud.load_hud_config()
    return detect_hud.scan(video, cfg, progress=progress)


def group_games(rounds, gap, round1_flags=None):
    """라운드 목록 → 게임 목록. 각 게임은 라운드 (시작,끝) 리스트.

    새 게임 판정: ROUND 1 로고가 감지된 라운드(round1_flags) 또는 이전 라운드와의
    간격이 gap 초과. 로고 감지가 안 되는 상황(템플릿 없음)에서는 간격만으로 동작."""
    games = []
    for i, r in enumerate(rounds):
        is_round1 = bool(round1_flags[i]) if round1_flags else False
        if games and not is_round1 and r[0] - games[-1][-1][1] <= gap:
            games[-1].append(r)
        else:
            games.append([r])
    return games


def group_games_smart(video, rounds, gap, progress=None):
    """ROUND 1 로고 감지 + 간격 규칙을 결합한 게임 묶기. (games, round1_flags) 반환."""
    tpl = load_round1_template()
    flags = find_round1_starts(video, rounds, tpl, progress=progress)
    return group_games(rounds, gap, flags), flags


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        sys.exit(1)
    video = args[0]
    gap = DEFAULT_GAP
    if "--gap" in sys.argv:
        gap = float(sys.argv[sys.argv.index("--gap") + 1])
    threshold = 0.7
    if "--threshold" in sys.argv:
        threshold = float(sys.argv[sys.argv.index("--threshold") + 1])

    rounds, duration = detect_rounds(video, threshold)
    if not rounds:
        print("라운드를 찾지 못했습니다. (HUD 방식이면 detect_hud.py --debug 로 좌표 확인)")
        return

    games, flags = group_games_smart(video, rounds, gap,
                                     progress=lambda m: print(f"  {m}", end="\r"))
    n_logo = sum(flags)
    print(f"\n라운드 {len(rounds)}개 → 게임 {len(games)}개 "
          f"(ROUND1 로고 감지 {n_logo}개, 보조 간격 {gap:.0f}초):")
    intervals = []
    for i, g in enumerate(games, 1):
        s, e = g[0][0], g[-1][1]
        intervals.append((s, e))
        mark = ""
        if len(g) >= 6:
            mark = "  ⚠ 라운드가 너무 많음 — 게임 여러 판이 붙었을 수 있음"
        print(f"  게임 {i}: {detect.fmt_ts(s)} ~ {detect.fmt_ts(e)}  ({e - s:.1f}초, {len(g)}라운드){mark}")

    # 묶음 품질 자가진단 — 예상 게임 수와 다르면 gap 조정 힌트
    many = sum(1 for g in games if len(g) >= 6)
    single = sum(1 for g in games if len(g) == 1)
    if many:
        print(f"[힌트] 6라운드 이상인 게임이 {many}개 있습니다. 리매치가 빨라 게임이 붙은 것 같으면"
              f" --gap {gap - 10:.0f} 처럼 낮춰서 다시 시도해보세요.")
    if single > len(games) / 3:
        print(f"[힌트] 1라운드짜리 게임이 {single}개로 많습니다. 라운드가 게임으로 쪼개진 것 같으면"
              f" --gap {gap + 10:.0f} 처럼 올려서 다시 시도해보세요.")

    report = os.path.join(BASE_DIR, "games.json")
    with open(report, "w", encoding="utf-8") as f:
        json.dump({"video": video, "gap": gap,
                   "games": [{"no": i, "start": s, "end": e,
                              "rounds": [{"start": rs, "end": re_} for rs, re_ in g]}
                             for i, ((s, e), g) in enumerate(zip(intervals, games), 1)]},
                  f, indent=2)
    print(f"게임 목록 저장: {report}")

    if "--no-cut" not in sys.argv:
        print("\n클립 잘라내는 중...")
        detect.cut_clips(video, intervals, duration, label="game")
        print(f"완료 → {detect.CLIP_DIR}")


if __name__ == "__main__":
    main()
