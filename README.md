# srt-align — 자막(SRT) 싱크 맞추기 Claude Code 스킬

**대본 + 음성으로 자막 SRT 를 만들고**, 대본과 다르게 말한 곳과 안 읽은 줄을 잡아낸다. 이미 있는 SRT 는 말과 어긋난 줄의 시각만 고친다. 글자는 대본·자막 그대로 둔다. 한국어 전용.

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

Claude Code 에 «대본으로 SRT 만들어줘» 또는 «SRT 맞춰줘» 라고 말하고 영상·음성 파일과 대본(또는 자막) 파일을 알려 준다. 직접 돌리려면:

```
python ~/.claude/skills/srt-align/scripts/srt_align.py "<영상·음성>" "<대본.txt 또는 자막.srt>" "<출력 폴더>"
```

| 결과 | 내용 |
|---|---|
| `<파일이름>_정렬.srt` | 완성된 SRT(글자는 대본·자막 그대로) |
| `자막검수.md` | 고치기 전후 판정 수, 사람이 볼 줄 |
| `글자차이.md` | 대본·자막과 들린 말이 다른 곳 |
