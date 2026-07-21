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

import difflib
import glob
import json
import os
import subprocess
import sys
import tempfile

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


# 로딩(VS) 화면 템플릿 — 선택사항. 사용자가 실녹화에서 templates/loading*.png 를 만들면
# 게임 시작 신호로 함께 사용되고, 감지 시 클립이 로딩 화면부터 시작된다.
LOADING_MIN = 0.70

# 라운드 점등(동그라미 LED) 교차 검증 — '소등 원' 템플릿(templates/pip_unlit.png) 매칭.
# 발광 감지는 배경색 간섭으로 실패했지만, 소등 원은 생김새가 일정해서 안정적으로 검출됨.
# 양쪽 모두 소등 3개 = 아무도 라운드를 못 딴 상태 = 게임 첫 라운드 (실측 12/13, 오검출 0).
PIP_STRIP_L = [0.350, 0.022, 0.450, 0.068]
PIP_STRIP_R = [0.550, 0.022, 0.650, 0.068]
PIP_UNLIT_MIN = 0.60

# 캐릭터 이름 OCR (tesseract 필요 — 없으면 이름 없이 동작)
ROSTER = ["JIN", "KAZUYA", "JUN", "PAUL", "LAW", "KING", "LARS", "JACK-8", "ASUKA",
          "DEVIL JIN", "YOSHIMITSU", "NINA", "HWOARANG", "XIAOYU", "CLAUDIO", "AZUCENA",
          "RAVEN", "LEO", "STEVE", "KUMA", "PANDA", "LEE", "ALISA", "ZAFINA", "DRAGUNOV",
          "FENG", "LILI", "LEROY", "SHAHEEN", "BRYAN", "REINA", "VICTOR", "EDDY", "LIDIA",
          "HEIHACHI", "CLIVE", "ANNA", "FAHKUMRAM", "ARMOR KING", "MIHARU"]
# HUD 버전에 따라 이름 위치가 다름: [모서리(온라인/리플레이), 바 아래 명판(오프라인)]
NAME_REGIONS = {
    "left":  [[0.010, 0.065, 0.130, 0.115], [0.030, 0.100, 0.170, 0.140]],
    "right": [[0.870, 0.065, 0.990, 0.115], [0.830, 0.100, 0.970, 0.140]],
}
# 플레이어 닉네임 위치: [체력바 위 이름, 초상화 아래 태그(클랜명 포함 가능)]
NICK_REGIONS = {
    "left":  [[0.09, 0.022, 0.34, 0.062], [0.02, 0.108, 0.16, 0.138]],
    "right": [[0.66, 0.022, 0.91, 0.062], [0.84, 0.108, 0.98, 0.138]],
}
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_config():
    """config.json — my_characters(내가 쓰는 캐릭터 목록, 주 판별 수단),
    my_nickname/my_user_id(선택 옵션 — 미러전 등 캐릭터로 판별 안 될 때 보조)."""
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {"my_characters": [], "my_nickname": "", "my_user_id": ""}


def _identity_score(texts, identities):
    """OCR 텍스트들에서 닉네임/ID 후보들과의 최고 유사도 (부분포함=1.0)."""
    best = 0.0
    for t in texts:
        t = t.strip().upper()
        if not t:
            continue
        for ident in identities:
            if ident in t:
                return 1.0
            for token in t.split():
                best = max(best, difflib.SequenceMatcher(None, ident, token).ratio())
    return best


def load_round1_template():
    path = os.path.join(detect.TPL_DIR, "round1.png")
    if not os.path.exists(path):
        return None
    return cv2.imread(path, cv2.IMREAD_GRAYSCALE)


def load_loading_templates():
    tpls = []
    for path in sorted(glob.glob(os.path.join(detect.TPL_DIR, "loading*.png"))):
        t = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        if t is not None:
            tpls.append(t)
    return tpls


def load_pip_template():
    path = os.path.join(detect.TPL_DIR, "pip_unlit.png")
    if not os.path.exists(path):
        return None
    return cv2.imread(path, cv2.IMREAD_GRAYSCALE)


def unlit_count(gray480, rect, tpl):
    """스트립에서 소등 원 개수(0~3) — 소등 템플릿 피크 카운트(NMS)."""
    hh, ww = gray480.shape[:2]
    x1, y1, x2, y2 = rect
    strip = gray480[int(y1 * hh):int(y2 * hh), int(x1 * ww):int(x2 * ww)]
    if strip.shape[0] < tpl.shape[0] or strip.shape[1] < tpl.shape[1]:
        return 0
    res = cv2.matchTemplate(strip, tpl, cv2.TM_CCOEFF_NORMED)
    count = 0
    for _ in range(4):
        _, mx, _, (px, _py) = cv2.minMaxLoc(res)
        if mx < PIP_UNLIT_MIN:
            break
        count += 1
        x0 = max(0, px - tpl.shape[1] * 2 // 3)
        res[:, x0:px + tpl.shape[1] * 2 // 3] = -1
    return min(count, 3)


def _tesseract_ok():
    try:
        subprocess.run(["tesseract", "--version"], capture_output=True, timeout=10)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def _ocr_texts(crop_bgr):
    """크롭 이미지를 확대해 (이진화/원본) × (줄/단어 모드) 조합으로 OCR — 텍스트 후보들 반환."""
    up = cv2.resize(crop_bgr, None, fx=5, fy=5, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(up, cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(gray, 165, 255, cv2.THRESH_BINARY_INV)
    texts = []
    with tempfile.TemporaryDirectory() as td:
        for i, variant in enumerate((bw, gray)):
            p = os.path.join(td, f"n{i}.png")
            cv2.imwrite(p, variant)
            for psm in ("7", "8"):
                r = subprocess.run(["tesseract", p, "stdout", "--psm", psm, "-c",
                                    "tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ-8 "],
                                   capture_output=True, text=True)
                texts.append(r.stdout.strip().upper())
    return texts


def _roster_scores(texts):
    """OCR 후보들 → {캐릭터명: 점수}. 부분일치는 3점, 퍼지매칭은 1점씩 누적.
    한 텍스트가 애매하게 읽혀도('NN'→ANNA) 여러 변형의 표('INN'→JIN×2)가 정답을 이기게 함."""
    scores = {}
    for t in texts:
        t = t.strip()
        if len(t) < 2:
            continue
        hit = None
        for name in ROSTER:                      # 정확/부분 일치 우선
            if name in t:
                hit, w = name, 3
                break
        if hit is None:
            # 짧은 조각일수록 높은 유사도 요구: 'IN'→JIN(0.8) 통과, 'NN'→NINA(0.667) 차단
            cutoff = 0.8 if len(t) < 3 else 0.62
            m = difflib.get_close_matches(t, ROSTER, n=1, cutoff=cutoff)
            if m:
                hit, w = m[0], 1
        if hit:
            scores[hit] = scores.get(hit, 0) + w
    return scores


def extract_game_names(video, games, progress=None):
    """게임별 (왼쪽 캐릭터, 오른쪽 캐릭터, 내쪽 'left'/'right'/None) 추출.

    내쪽 판별: ①my_characters(내가 쓰는 캐릭터 목록)와 캐릭터명 대조 — 주 판별 수단.
    ②(옵션) my_nickname/my_user_id를 화면 플레이어 표시 OCR과 대조 — 미러전 등 보조."""
    if not _tesseract_ok():
        print("[i] tesseract가 없어 캐릭터 이름 추출은 건너뜁니다.")
        return [(None, None, None)] * len(games)

    cfg = load_config()
    my_chars = {c.strip().upper() for c in cfg.get("my_characters", []) if c.strip()}
    identities = [s.strip().upper() for s in (cfg.get("my_nickname", ""), cfg.get("my_user_id", ""))
                  if s and s.strip()]

    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    results = []
    for gi, g in enumerate(games):
        if progress:
            progress(f"캐릭터 이름 인식 중... 게임 {gi + 1}/{len(games)}")
        # 라운드 중반쪽 프레임 3개 샘플 (인트로·연출 프레임 회피, 1라운드 게임도 서로 다른 시각)
        r0, rmid, rlast = g[0], g[len(g) // 2], g[-1]
        sample_ts = [min(r0[0] + 3.0, (r0[0] + r0[1]) / 2),
                     min(rmid[0] + 6.0, (rmid[0] + rmid[1]) / 2),
                     min(rlast[0] + 9.0, (rlast[0] + rlast[1]) / 2)]
        scores = {"left": {}, "right": {}}
        nick_scores = {"left": 0.0, "right": 0.0}
        for t in dict.fromkeys(sample_ts):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
            ok, frame = cap.read()
            if not ok:
                continue
            h, w = frame.shape[:2]

            def region_texts(rects):
                texts = []
                for x1, y1, x2, y2 in rects:
                    texts += _ocr_texts(frame[int(y1*h):int(y2*h), int(x1*w):int(x2*w)])
                return texts

            for side in ("left", "right"):
                for name, sc in _roster_scores(region_texts(NAME_REGIONS[side])).items():
                    scores[side][name] = scores[side].get(name, 0) + sc
                if identities:
                    nick_scores[side] = max(nick_scores[side],
                                            _identity_score(region_texts(NICK_REGIONS[side]), identities))

        def top(d):
            return max(d, key=d.get) if d else None
        cl, cr = top(scores["left"]), top(scores["right"])

        # 내쪽 판별: ①사용한 캐릭터(주 수단) ②플레이어네임/ID 옵션(미러전 등 보조)
        my_side = None
        if my_chars and cl and cr and cl != cr:
            l_mine, r_mine = cl.upper() in my_chars, cr.upper() in my_chars
            if l_mine != r_mine:
                my_side = "left" if l_mine else "right"
        if my_side is None and identities and max(nick_scores.values()) >= 0.75:
            if nick_scores["left"] >= nick_scores["right"] + 0.15:
                my_side = "left"
            elif nick_scores["right"] >= nick_scores["left"] + 0.15:
                my_side = "right"
        results.append((cl, cr, my_side))
    cap.release()
    return results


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


def find_game_starts(video, rounds, progress=None):
    """각 라운드가 게임의 첫 라운드인지 판정.

    신호(OR 결합, 어느 하나면 게임 시작): ①ROUND 1 로고(시작 ±1~2.5초),
    ②로딩 화면 템플릿(시작 전 1~8초, 있을 때만), ③라운드 점등 LED 양쪽 모두 소등 3개(시작 +2~3초).
    반환: (라운드별 True/False, 클립 시작 재정의(로딩 시각) 또는 None, 라운드별 감지 신호 set)"""
    flags = [False] * len(rounds)
    overrides = [None] * len(rounds)
    signals = [set() for _ in rounds]
    r1_tpl = load_round1_template()
    loading_tpls = load_loading_templates()
    pip_tpl = load_pip_template()
    if (r1_tpl is None and not loading_tpls and pip_tpl is None) or not rounds:
        return flags, overrides, signals

    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30

    def gray_at(t):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(max(0.0, t) * fps))
        ok, frame = cap.read()
        if not ok:
            return None
        return detect.norm480(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))

    for i, (start, _end) in enumerate(rounds):
        if progress:
            progress(f"게임 경계 확인 중... 라운드 {i + 1}/{len(rounds)}")
        if r1_tpl is not None:
            for dt in (-1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5):
                g = gray_at(start + dt)
                if g is not None and is_round1_frame(g, r1_tpl):
                    flags[i] = True
                    signals[i].add("로고")
                    break
        if pip_tpl is not None:
            for dt in (2.0, 3.0, 4.0, 5.0):      # 점등 UI는 라운드 시작 후 페이드인 (로고 연출 중엔 없음)
                g = gray_at(start + dt)
                if g is None:
                    continue
                if (unlit_count(g, PIP_STRIP_L, pip_tpl) == 3
                        and unlit_count(g, PIP_STRIP_R, pip_tpl) == 3):
                    flags[i] = True
                    signals[i].add("점등0")
                    break
        if loading_tpls:
            prev_end = rounds[i - 1][1] if i > 0 else 0.0
            # 게임 진행 순서: 로딩화면 → 캐릭터 인트로(수 초~15초) → ROUND 1 표시.
            # 인트로가 로딩과 라운드 시작 사이에 끼므로 시작 전 26초까지 넓게(2초 간격) 탐색.
            for dt in range(26, 2, -2):
                t = start - dt
                if t <= prev_end:
                    continue
                g = gray_at(t)
                if g is None:
                    continue
                for lt in loading_tpls:
                    if (g.shape[0] >= lt.shape[0] and g.shape[1] >= lt.shape[1] and
                            cv2.minMaxLoc(cv2.matchTemplate(g, lt, cv2.TM_CCOEFF_NORMED))[1] >= LOADING_MIN):
                        flags[i] = True
                        signals[i].add("로딩")
                        if overrides[i] is None:
                            overrides[i] = t             # 클립을 로딩 화면부터 시작
                        break
                if overrides[i] is not None:
                    break
    cap.release()
    return flags, overrides, signals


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
    """로고/점등/로딩 감지 + 간격 규칙을 결합한 게임 묶기.
    (games, flags, 게임별 시작재정의, 게임별 감지신호 문자열) 반환."""
    flags, overrides, signals = find_game_starts(video, rounds, progress=progress)
    games = group_games(rounds, gap, flags)
    game_starts, game_signals = [], []
    idx = 0
    for g in games:
        game_starts.append(overrides[idx])               # 첫 라운드의 로딩 시각(없으면 None)
        game_signals.append("+".join(sorted(signals[idx])) if signals[idx] else "간격")
        idx += len(g)
    return games, flags, game_starts, game_signals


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

    games, flags, game_starts, game_signals = group_games_smart(
        video, rounds, gap, progress=lambda m: print(f"  {m}", end="\r"))
    names = extract_game_names(video, games, progress=lambda m: print(f"  {m}", end="\r"))

    print(f"\n라운드 {len(rounds)}개 → 게임 {len(games)}개 "
          f"(게임시작 신호 감지 {sum(flags)}개, 보조 간격 {gap:.0f}초):")
    intervals, labels = [], []
    for i, g in enumerate(games, 1):
        s = game_starts[i - 1] if game_starts[i - 1] is not None else g[0][0]
        e = g[-1][1]
        intervals.append((s, e))
        cl, cr, my_side = names[i - 1]
        if my_side == "left":
            disp = f"{cl or '?'}(나) vs {cr or '?'}"
            label = f"{cl}_vs_{cr}" if cl and cr else None       # 내 캐릭터를 앞에
        elif my_side == "right":
            disp = f"{cr or '?'}(나) vs {cl or '?'}"
            label = f"{cr}_vs_{cl}" if cl and cr else None
        else:
            disp = f"{cl or '?'} vs {cr or '?'}"
            label = f"{cl}_vs_{cr}" if cl and cr else None
        vs = f"  {disp}" if (cl or cr) else ""
        labels.append(label)
        mark = ""
        if len(g) >= 6:
            mark = "  ⚠ 라운드가 너무 많음 — 게임 여러 판이 붙었을 수 있음"
        print(f"  게임 {i}: {detect.fmt_ts(s)} ~ {detect.fmt_ts(e)}  ({e - s:.1f}초, {len(g)}라운드)"
              f"  [{game_signals[i - 1]}]{vs}{mark}")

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
                              "char_left": names[i - 1][0], "char_right": names[i - 1][1],
                              "my_side": names[i - 1][2],
                              "rounds": [{"start": rs, "end": re_} for rs, re_ in g]}
                             for i, ((s, e), g) in enumerate(zip(intervals, games), 1)]},
                  f, ensure_ascii=False, indent=2)
    print(f"게임 목록 저장: {report}")

    if "--no-cut" not in sys.argv:
        print("\n클립 잘라내는 중...")
        detect.cut_clips(video, intervals, duration, label="game", suffixes=labels)
        print(f"완료 → {detect.CLIP_DIR}")


if __name__ == "__main__":
    main()
