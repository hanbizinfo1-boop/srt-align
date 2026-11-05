# srt-align — 자막(SRT) 싱크 맞추기 Claude Code 스킬

영상·음성과 SRT 를 넣으면 말과 어긋난 자막 줄을 찾아 **글자는 그대로 두고 시각만** 고친다. 한국어 전용.

- 받아쓰기(faster-whisper large-v3)와 자막 글자를 대조해 다른 곳을 표로 뽑는다
- 한국어 강제 정렬로 줄마다 늦음·먼저 꺼짐을 잰다
- 고친 SRT 와 검수표를 만들고, 고치기 전후 수치를 남긴다

## 설치

Claude Code 에 이 저장소 주소를 주고 설치해 달라고 하거나 직접 받는다.

```
git clone https://github.com/hanbizinfo1-boop/srt-align ~/.claude/skills/srt-align
```

Claude Code 를 다시 켜면 스킬이 보인다.

## 준비물

- 엔비디아 GPU (CUDA)
- 파이썬 3.11, ffmpeg
- `pip install faster-whisper torch torchaudio soundfile numpy`
- 모델은 첫 실행 때 자동으로 내려받는다(약 4GB)

## 쓰는 법

Claude Code 에 «SRT 맞춰줘» 라고 말하고 영상·음성 파일과 자막 파일을 알려 준다. 직접 돌리려면:

```
python ~/.claude/skills/srt-align/scripts/srt_align.py "<영상·음성>" "<자막.srt>" "<출력 폴더>"
```

| 결과 | 내용 |
|---|---|
| `<자막이름>_정렬.srt` | 어긋난 줄의 시각만 고친 SRT |
| `자막검수.md` | 고치기 전후 판정 수, 사람이 볼 줄 |
| `글자차이.md` | 자막과 들린 말이 다른 곳 |
