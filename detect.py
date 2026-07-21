# -*- coding: utf-8 -*-
"""
3단계: 영상에서 라운드 시작(FIGHT)/끝(K.O.) 시점을 자동 감지해서 라운드별 클립으로 잘라낸다.

사용법:
    python detect.py 경기영상.mp4                  ← 감지 + 클립 저장 (clips/)
    python detect.py 경기영상.mp4 --no-cut         ← 감지만 (타임스탬프 확인용)
    python detect.py 경기영상.mp4 --threshold 0.65 ← 매칭 민감도 조절 (기본 0.7)

전제: templates/ 폴더에 make_template.py로 만든 템플릿이 있어야 한다.
  - fight*.png → 라운드 시작 / ko*.png, end*.png → 라운드 끝
템플릿을 만든 영상과 같은 해상도의 영상에서 동작한다 (녹화 설정을 고정할 것).
"""

import glob
import json
import os
import subprocess
import sys

import cv2

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.join(BASE_DIR, "templates")
CLIP_DIR = os.path.join(BASE_DIR, "clips")

SAMPLE_INTERVAL = 0.5   # 초 단위 검사 간격
MIN_EVENT_GAP = 5.0     # 같은 이벤트로 묶을 최소 간격(초)
PAD_BEFORE = 2.0        # 클립 앞 여유(초)
PAD_AFTER = 5.0         # 클립 뒤 여유(초)
MAX_ROUND_LEN = 150.0   # 라운드 최대 길이(초) — KO를 못 찾았을 때 상한


def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return "ffmpeg"                              # 시스템 ffmpeg 폴백


def norm480(img):
    """높이 480 기준으로 정규화 — 템플릿과 대상 영상의 해상도가 달라도 매칭되게 함."""
    h, w = img.shape[:2]
    if h == 480:
        return img
    return cv2.resize(img, (int(w * 480 / h), 480))


def load_templates():
    starts, ends = [], []
    for path in sorted(glob.glob(os.path.join(TPL_DIR, "*.png"))):
        name = os.path.basename(path).lower()
        tpl = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        if tpl is None:
            continue
        if name.startswith("fight"):
            starts.append((name, tpl))
        elif name.startswith(("ko", "end")):
            ends.append((name, tpl))
    return starts, ends


def scan_video(video, starts, ends, threshold, progress=None):
    """영상을 훑으며 (시각, 종류) 이벤트 목록 반환. 종류는 'start'/'end'.
    progress(현재초, 전체초, 감지수)를 주면 콘솔 출력 대신 콜백으로 보고."""
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise SystemExit(f"[!] 영상을 열 수 없습니다: {video}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total / fps
    step = max(1, int(fps * SAMPLE_INTERVAL))

    events = []                                       # (sec, kind)
    for idx in range(0, total, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            break
        gray = norm480(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        sec = idx / fps

        for kind, tpls in (("start", starts), ("end", ends)):
            for _name, tpl in tpls:
                if tpl.shape[0] > gray.shape[0] or tpl.shape[1] > gray.shape[1]:
                    continue
                score = cv2.minMaxLoc(cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED))[1]
                if score >= threshold:
                    events.append((sec, kind))
                    break

        if idx % (step * 60) == 0:
            if progress:
                progress(sec, duration, len(events))
            else:
                print(f"  스캔 중... {sec:6.1f}s / {duration:.1f}s  (이벤트 {len(events)}개)", end="\r")
    cap.release()
    if not progress:
        print()

    # 연속 감지를 하나의 이벤트로 묶기
    merged = []
    for sec, kind in events:
        if merged and merged[-1][1] == kind and sec - merged[-1][0] < MIN_EVENT_GAP:
            continue
        merged.append((sec, kind))
    return merged, duration


def pair_rounds(events, duration):
    """start→end 순서로 짝지어 라운드 구간 목록 반환."""
    rounds = []
    current_start = None
    for sec, kind in events:
        if kind == "start":
            if current_start is not None:             # KO를 못 찾고 다음 라운드 시작
                rounds.append((current_start, min(sec - 1, current_start + MAX_ROUND_LEN)))
            current_start = sec
        elif kind == "end" and current_start is not None:
            rounds.append((current_start, sec))
            current_start = None
    if current_start is not None:                     # 마지막 라운드의 KO 미감지
        rounds.append((current_start, min(duration, current_start + MAX_ROUND_LEN)))
    return rounds


def cut_clips(video, rounds, duration, label="round", suffixes=None):
    os.makedirs(CLIP_DIR, exist_ok=True)
    base = os.path.splitext(os.path.basename(video))[0]
    exe = ffmpeg_exe()
    outputs = []
    for i, (s, e) in enumerate(rounds, 1):
        start = max(0, s - PAD_BEFORE)
        end = min(duration, e + PAD_AFTER)
        suffix = ""
        if suffixes and suffixes[i - 1]:
            import re as _re
            suffix = "_" + _re.sub(r"[^A-Za-z0-9_-]", "", suffixes[i - 1])
        out = os.path.join(CLIP_DIR, f"{base}_{label}{i:02d}{suffix}.mp4")
        cmd = [exe, "-y", "-loglevel", "error", "-ss", f"{start:.1f}", "-to", f"{end:.1f}",
               "-i", video, "-c", "copy", out]
        subprocess.run(cmd, check=True)
        outputs.append(out)
        print(f"  저장: {os.path.basename(out)}  ({start:.1f}s ~ {end:.1f}s)")
    return outputs


def fmt_ts(sec):
    return f"{int(sec // 60):02d}:{sec % 60:04.1f}"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    no_cut = "--no-cut" in sys.argv
    threshold = 0.7
    if "--threshold" in sys.argv:
        threshold = float(sys.argv[sys.argv.index("--threshold") + 1])

    if not args:
        print(__doc__)
        sys.exit(1)
    video = args[0]

    starts, ends = load_templates()
    if not starts:
        print("[!] templates/ 에 fight*.png 템플릿이 없습니다. make_template.py로 먼저 만들어주세요.")
        sys.exit(1)
    print(f"템플릿: 시작 {len(starts)}개, 끝 {len(ends)}개 | 임계값 {threshold}")

    events, duration = scan_video(video, starts, ends, threshold)
    rounds = pair_rounds(events, duration)

    if not rounds:
        print("라운드를 찾지 못했습니다. --threshold 0.6 처럼 낮춰서 다시 시도해보세요.")
        return
    print(f"\n감지된 라운드 {len(rounds)}개:")
    for i, (s, e) in enumerate(rounds, 1):
        print(f"  라운드 {i}: {fmt_ts(s)} ~ {fmt_ts(e)}  ({e - s:.1f}초)")

    report = os.path.join(BASE_DIR, "rounds.json")
    with open(report, "w", encoding="utf-8") as f:
        json.dump({"video": video, "rounds": [{"no": i, "start": s, "end": e}
                                              for i, (s, e) in enumerate(rounds, 1)]}, f, indent=2)
    print(f"타임스탬프 저장: {report}")

    if not no_cut:
        print("\n클립 잘라내는 중...")
        cut_clips(video, rounds, duration)
        print(f"완료 → {CLIP_DIR}")


if __name__ == "__main__":
    main()
