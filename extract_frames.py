# -*- coding: utf-8 -*-
"""
1단계: 영상에서 프레임을 일정 간격으로 뽑아 이미지로 저장한다.
저장된 프레임 중에서 "FIGHT!" 장면과 "K.O." 장면을 찾아 2단계(make_template.py)에 쓴다.

사용법:
    python extract_frames.py 경기영상.mp4          ← 2초 간격 (기본)
    python extract_frames.py 경기영상.mp4 0.5      ← 0.5초 간격
"""

import os
import sys

import cv2

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE_DIR, "frames")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    video = sys.argv[1]
    interval = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0

    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        print(f"[!] 영상을 열 수 없습니다: {video}")
        sys.exit(1)

    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    step = max(1, int(fps * interval))

    os.makedirs(OUT_DIR, exist_ok=True)
    saved = 0
    for idx in range(0, total, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            break
        sec = idx / fps
        name = f"t{int(sec // 60):02d}m{sec % 60:04.1f}s.png"
        cv2.imwrite(os.path.join(OUT_DIR, name), frame)
        saved += 1
    cap.release()

    print(f"프레임 {saved}장 저장 완료 → {OUT_DIR}")
    print("이 중 FIGHT! 장면과 K.O. 장면 파일명을 찾아 다음 단계로:")
    print("  python make_template.py frames/파일명.png fight")
    print("  python make_template.py frames/파일명.png ko")


if __name__ == "__main__":
    main()
