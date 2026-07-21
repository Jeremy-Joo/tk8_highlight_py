# -*- coding: utf-8 -*-
"""템플릿 제작용 화면 캡처 도구 (ObjectDetection PR#1에서 통합 이동).

게임을 켠 상태에서 실행해 두고, 템플릿으로 쓸 화면(로딩/VS 화면 등)이 나오는
순간 F8을 누르면 captures/ 폴더에 전체 화면 스크린샷이 저장된다.
저장된 스크린샷은 make_template.py로 잘라 templates/에 넣는다.

사용법:
    python capture_tool.py        # F8 = 캡처, ESC = 종료
"""
import os
import time

import cv2
import keyboard
import mss
import numpy as np

CAPTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "captures")


def main():
    os.makedirs(CAPTURE_DIR, exist_ok=True)
    print("F8 = 화면 캡처, ESC = 종료")
    with mss.MSS() as sct:
        monitor = sct.monitors[1]
        while True:
            if keyboard.is_pressed("esc"):
                print("종료합니다.")
                break
            if keyboard.is_pressed("f8"):
                frame = np.array(sct.grab(monitor))
                path = os.path.join(CAPTURE_DIR, f"capture_{time.strftime('%H%M%S')}.png")
                cv2.imwrite(path, cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR))
                print(f"저장: {path}  (해상도 {frame.shape[1]}x{frame.shape[0]})")
                time.sleep(0.5)
            time.sleep(0.02)


if __name__ == "__main__":
    main()
