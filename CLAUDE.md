# 철권 하이라이트 자동 편집기 (tk8_highlight)

경기 녹화 영상에서 라운드 시작/끝을 감지해서 **라운드별**(detect.py/detect_hud.py) 또는 **게임(매치)별**(cut_games.py) 클립으로 자동으로 잘라내는 도구. 장시간(1시간) 녹화를 게임 단위로 나누는 게 주 용도.

## GUI (주 진입점)
```
python gui.py
```
영상 선택 → 게임별/라운드별 라디오 + 간격 스핀박스 → [분석](백그라운드 스레드, 진행률 상태줄) → 결과 Treeview(6라운드 이상이면 ⚠ 표시) → [클립 자르기] → [클립 폴더 열기]. tkinter라 추가 설치 없음. 감지 로직은 cut_games/detect/detect_hud를 그대로 import — scan 함수들의 `progress` 콜백 파라미터로 진행률 보고(없으면 기존 콘솔 출력).

## 게임 단위 자르기 (콘솔)
```
python cut_games.py 녹화영상.mp4            # 게임별 클립 → clips/영상_game01.mp4 ...
python cut_games.py 녹화영상.mp4 --no-cut   # 게임 목록만 확인 (games.json)
python cut_games.py 녹화영상.mp4 --gap 60   # 게임 구분 간격(초, 기본 35)
```
6라운드 이상 게임/1라운드 게임 과다 시 gap 조정 힌트 자동 출력.
라운드 감지 후 라운드 간격 ≤ gap이면 같은 게임으로 병합. 감지 방식은 자동 선택(템플릿 있으면 템플릿, 없으면 HUD). 합성 영상(3라운드 게임 + 55초 휴식 + 2라운드 게임)으로 검증 완료.

## 상태
v1 완성(2026-07-20) + HUD 잠정 감지기 추가. **합성 테스트 영상으로 두 방식 모두 검증 완료**(라운드 2개 정확 감지). **실제 철권 녹화 영상으로는 아직 미테스트** — 사용자 녹화본이 없어서 detect_hud.py를 잠정 진입점으로 사용. 실영상 확보 시: ① `detect_hud.py --debug`로 hud_config.json 좌표 보정 → ② 템플릿(fight/ko) 만들어 detect.py로 정밀화.

## 두 가지 감지 방식
- `detect_hud.py` — **템플릿 불필요판 (실측 보정 완료)**. 라운드 중 상단 HUD(체력바 2개+타이머+이름표)가 항상 보이는 점을 이용. 판정 기준은 **edge(Canny 윤곽선) 밀도 — 네 영역 모두 높아야 in-round** + 두 바 중 한쪽 vivid(무채색 메뉴 오탐 방지). 색 기반이 아닌 이유: 저체력 바는 어두워서 색 검사가 실패(실측 확인). 좌표·임계값은 **Steam 공식 1080p 대전 스크린샷 3장 + 비대전 3장 실측으로 보정(2026-07-21), 6/6 판별 성공** — 근거 수치는 hud_config.json 주석과 detect_hud.py DEFAULT_CONFIG 참고. 참고 스크린샷은 ref_ss/(gitignore, Steam 상점에서 받은 공식 이미지). 1초 디바운스, 10초 미만 구간 무시. `--debug`는 10초마다 영역 박스 그린 프레임을 debug/에 저장. config는 version 필드로 구버전 자동 갱신.
  - **유튜브 실전 영상 추가 검증(2026-07-21): 16/16 성공.** CBM vs KEISUKE 랭크전 리플레이 영상(8분, 480p)에서 30초 간격 16프레임을 브라우저 캔버스 캡처로 추출(다운로드 아님) → 라운드 중 15장 전부 통과 + YOU WIN 승리 화면 정확히 거부. 시즌2 HUD 변형 + 리플레이 모드 오버레이 + 스트리머 자막 + 480p 저해상도/JPEG 압축에서도 동작 확인 → 해상도·HUD 버전에 꽤 강인함. in-round 프레임 최저치 lb=0.130(임계 0.085)로 여유 있음. 참고 프레임은 ref_yt/(gitignore).
  - K.O. 연출 순간 프레임(ref_yt/t375.jpg)도 확보 — 거대한 분홍 'K.O.' 글자가 화면 중앙을 덮는 디자인. HUD는 그 순간에도 보여서 in-round 판정 유지됨(라운드 끝 시점은 HUD 사라짐으로 잡히므로 문제없음).
  - ⚠ 남은 리스크: 비라운드 표본이 아직 적음(연출 3 + 승리화면 1) — 캐릭터 선택/로비 화면은 미검증. UI가 많은 화면 오탐 가능성은 사용자 실녹화 1회로 최종 확인.
- `detect.py` — 템플릿 매칭 정밀판(FIGHT/K.O. 화면). 템플릿 확보 후 이쪽이 본선.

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
