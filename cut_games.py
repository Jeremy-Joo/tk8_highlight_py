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

import detect
import detect_hud

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_GAP = 35.0    # 라운드 간격(10~15초)과 게임 간격(30초+) 사이의 잠정값 — 실영상으로 튜닝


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


def group_games(rounds, gap):
    """라운드 목록 → 게임 목록. 각 게임은 라운드 (시작,끝) 리스트."""
    games = []
    for r in rounds:
        if games and r[0] - games[-1][-1][1] <= gap:
            games[-1].append(r)
        else:
            games.append([r])
    return games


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

    games = group_games(rounds, gap)
    print(f"\n라운드 {len(rounds)}개 → 게임 {len(games)}개 (구분 간격 {gap:.0f}초):")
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
