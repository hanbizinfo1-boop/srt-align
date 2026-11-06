# 편집 자막 자동 만들기 (srt-align)

컷 편집이 끝난 한국어 영상을 넣으면 싱크를 맞춘 자막 SRT 를 만드는 Claude Code 스킬이다. 싱크 목표는 100%이고, 자동 단계의 실측은 **시작 ±0.1초 안 약 95% · ±0.2초 안 약 99%** 다. 나머지는 함께 나오는 검수표로 사람이 확인한다.

- **영상만** 넣으면 받아쓰기로 자막을 만든다(글자 일치 약 98%)
- **대본**을 같이 넣으면 대본 글자로 만들고, 다르게 말한 곳과 안 읽은 줄을 표로 뽑는다
- **기존 SRT** 를 넣으면 글자는 그대로 두고 어긋난 시각만 고친다
- 줄은 글자 수가 아니라 **말 덩어리**로 나눈다. `해 / 주세요`, `3 / 개` 처럼 끊으면 안 되는 자리를 막는다

## 설치

Claude Code 에 이 저장소 주소를 주고 설치해 달라고 하거나 직접 받는다.

```
git clone https://github.com/hanbizinfo1-boop/srt-align ~/.claude/skills/srt-align
pip install -r ~/.claude/skills/srt-align/requirements.txt
```

Claude Code 를 다시 켜면 스킬이 보인다. 이미 받았다면 폴더에서 `git pull` 하면 된다.

## 준비물

- 엔비디아 GPU (CUDA) — 시험한 PC: RTX 3050 6GB
- 파이썬 3.11, ffmpeg
- `torch` · `torchaudio` 는 GPU 판으로 설치한다
- 모델은 첫 실행 때 자동으로 내려받는다(약 4GB)

## 쓰는 법

Claude Code 에 «이 영상 자막 만들어줘» 라고 말하고 편집 영상 경로를 알려 준다. 대본이 있으면 같이 알려 준다. 직접 돌리려면:

```
python ~/.claude/skills/srt-align/scripts/srt_align.py "<편집 영상>" "<출력 폴더>"
python ~/.claude/skills/srt-align/scripts/srt_align.py "<편집 영상>" "<대본.txt>" "<출력 폴더>"
python ~/.claude/skills/srt-align/scripts/srt_align.py "<편집 영상>" "<자막.srt>" "<출력 폴더>"
```

세로 영상은 `--세로`, 용어 사전은 `--사전 용어.txt` 를 붙인다. 형식은 `SKILL.md` 에 있다.

| 결과 | 내용 |
|---|---|
| `<이름>_자막.srt` | 완성 자막. 프리미어에 바로 가져온다 |
| `자막검수.md` | 전후 판정 수, 사람이 볼 줄 |
| `글자차이.md` | 대본·자막과 들린 말이 다른 곳 |

**납품 전에** `자막검수.md` 의 줄을 듣고, 영상만 넣었으면 고유명사·숫자를 읽어서 고친다. 15분 영상 기준 받아쓰기와 정렬에 몇 분 걸린다.

## 규칙 검사만 돌리기

GPU 없이 파이썬만 있으면 된다.

```
python ~/.claude/skills/srt-align/scripts/sub_rules.py check "<자막.srt>"
python ~/.claude/skills/srt-align/scripts/sub_rules.py measure "<자막.srt>"
```

규칙 전문과 실측 수치는 [`references/rules.md`](references/rules.md) 에 있다.
