# -*- coding: utf-8 -*-
"""
2단계: 프레임 이미지에서 템플릿(FIGHT!/K.O. 문구 부분)을 마우스로 잘라 저장한다.

사용법:
    python make_template.py frames/t01m23.0s.png fight   ← 라운드 시작 템플릿
    python make_template.py frames/t02m10.0s.png ko      ← 라운드 끝 템플릿

창이 뜨면 문구 부분을 마우스로 드래그한 뒤 Enter (취소는 c).
같은 종류를 여러 개 만들려면 fight2, ko2 처럼 이름을 바꿔 저장하면 된다
(detect.py는 fight*.png 전부를 시작, ko*.png/end*.png 전부를 끝 템플릿으로 사용).
"""

import os
import sys

import cv2

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.join(BASE_DIR, "templates")


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    image_path, name = sys.argv[1], sys.argv[2]

    img = cv2.imread(image_path)
    if img is None:
        print(f"[!] 이미지를 열 수 없습니다: {image_path}")
        sys.exit(1)

    from detect import norm480
    img = norm480(img)     # 높이 480 기준으로 정규화 — detect.py 매칭과 같은 스케일

    print("문구 부분을 마우스로 드래그한 뒤 Enter를 누르세요 (취소: c)")
    x, y, w, h = cv2.selectROI("템플릿 영역 선택 (드래그 후 Enter)", img, showCrosshair=True)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        print("취소되었습니다.")
        sys.exit(0)

    os.makedirs(TPL_DIR, exist_ok=True)
    out = os.path.join(TPL_DIR, f"{name}.png")
    cv2.imwrite(out, img[y:y + h, x:x + w])
    print(f"저장 완료: {out}  ({w}x{h})")


if __name__ == "__main__":
    main()
