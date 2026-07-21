# 철권 하이라이트 자동 편집기 (tk8_highlight)

경기 녹화 영상에서 라운드 시작(FIGHT!)/끝(K.O.) 화면을 템플릿 매칭으로 감지해서 라운드별 클립을 자동으로 잘라내는 도구.

## 상태
v1 완성(2026-07-20). **합성 테스트 영상으로 파이프라인 전체 검증 완료**(FIGHT 5s/25s, KO 15s/35s → 라운드 2개 정확 감지, 클립 저장 확인). **실제 철권 녹화 영상으로는 아직 미테스트** — 사용자 녹화본이 아직 없음. 실영상 오면 템플릿 만들고 임계값(기본 0.7) 튜닝 필요.

## 사용 흐름 (3단계)
```
python extract_frames.py 경기영상.mp4        # 1) 2초 간격 프레임 덤프 → frames/
python make_template.py frames/xxx.png fight # 2) FIGHT 문구를 마우스 드래그로 크롭 → templates/
python make_template.py frames/yyy.png ko    #    K.O.도 동일 (PERFECT 화면 등은 ko2, end1처럼 추가)
python detect.py 경기영상.mp4                # 3) 감지 + rounds.json + clips/에 라운드별 mp4
python detect.py 경기영상.mp4 --no-cut       #    감지만 (타임스탬프 확인)
python detect.py 경기영상.mp4 --threshold 0.6#    민감도 조절
```

## 구현 노트
- 의존성: `python -m pip install opencv-python imageio-ffmpeg` (시스템 python 3.14에 설치됨. opencv 5.0). ffmpeg는 imageio-ffmpeg 내장 바이너리 사용 — 시스템 설치 불필요.
- `detect.py`: 0.5초 간격 샘플링 → 그레이스케일 matchTemplate(TM_CCOEFF_NORMED) → 임계값 이상을 이벤트로, 5초 내 연속 감지는 하나로 병합 → start/end 짝지어 라운드 구간 → ffmpeg `-c copy`로 무손실 컷(앞 2초/뒤 5초 패딩, 키프레임 컷 오차는 패딩이 흡수).
- 템플릿 이름 규칙: `fight*.png`=시작, `ko*.png`/`end*.png`=끝. 여러 개 두면 전부 검사.
- KO 미감지 시 다음 FIGHT 직전(또는 최대 150초)까지를 라운드로 처리 — TIME OVER 같은 끝화면은 end 템플릿 추가로 보완.
- **해상도 고정 전제**: 템플릿을 만든 영상과 대상 영상의 해상도가 같아야 함(멀티스케일 미구현). 녹화 설정을 고정할 것.
- 리플레이/연습 모드는 UI가 달라 템플릿 별도 필요할 수 있음.

## 확장 아이디어 (미구현)
- 연속 라운드를 매치 단위로 묶기(간격 30초 이내 병합)
- 체력바 픽셀 검사로 보조 검증(오탐 감소) / 멀티스케일 매칭
- Web_Rank(전적 사이트)에 클립 연동

## 배경
사용자: C# 개발자, 철권 유저(Web_Rank 전적 사이트 운영). 파이썬/영상처리 학습 겸 취미 도구.
