# -*- coding: utf-8 -*-
r"""자막(SRT) ↔ 목소리 정합성 한 번에 — 받아쓰기 · 글자 대조 · 강제 정렬 · 시각 고친 SRT.

    python .claude/skills/srt-align/scripts/srt_align.py <영상·음성> <자막.srt 또는 대본.txt> <출력 폴더>

대본(.srt 가 아닌 글 파일)을 넣으면 줄을 나눠 시각을 찾고, 말과 다른 곳·안 읽은 줄을 잡아낸 뒤 대본 글자로 SRT 를 만든다.

저장소 도구를 순서대로 부를 뿐이다(tools/transcribe_words.py · tools/auto/sub_diff.py · tools/auto/sub_timing.py).
자막 글은 절대 바꾸지 않는다. 고치는 건 «늦음·이름·먼저 꺼짐» 줄의 시각뿐이고, «글 확인»·정렬 실패 줄은 그대로 두고 보고한다.
"""
import difflib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE / "vendor" if (HERE / "vendor/tools").exists() else HERE.parents[3]   # 따로 받은 묶음 = vendor, 저장소 안 = 저장소 루트
PY = sys.executable
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
TIME = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
LEAD, TAIL = 0.03, 0.05          # 고친 줄: 말 시작 0.03초 앞 ~ 말 끝 0.05초 뒤 (sub_timing 판정 안쪽)
MAX_LINE = 24                    # 대본에서 자막 한 줄 최대 글자 수
UNREAD = 0.4                     # 들린 말과 맞는 글자가 이 비율 미만이면 안 읽은 줄
KEEP = re.compile(r"[0-9A-Za-z가-힣%]")


def sec(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000


def ts(t):
    ms = round(max(0.0, t) * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def read_text(p):
    raw = Path(p).read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp949")


def wrap(text):
    out, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > MAX_LINE:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return out + [cur] if cur else out


def split_script(text):
    """제목·메모 줄을 빼고 문장 → 자막 길이로 나눈다."""
    lines = []
    for raw in text.splitlines():
        t = raw.strip()
        if not t or t.startswith(("#", ">", "```", "---", "|")) or re.fullmatch(r"\[[^\]]*\]", t):
            continue
        t = re.sub(r"\[[^\]]*\]", " ", re.sub(r"^[-*]\s+", "", t)).replace("**", "").strip()
        for sent in re.split(r"(?<=[.?!…])\s+", t):
            lines += wrap(sent)
    return lines


def from_script(text, words):
    """대본 줄 ↔ 받아쓰기를 글자로 맞춰 줄마다 대략 시각을 찾는다(정확한 시각은 뒤의 강제 정렬이 잡는다)."""
    lines = split_script(text)
    A, owner = [], []
    for i, l in enumerate(lines):
        for ch in l:
            if KEEP.match(ch):
                A.append(ch)
                owner.append(i)
    B, who = [], []
    ws = [w for s in json.loads(Path(words).read_text(encoding="utf-8")) for w in s["words"]]
    for k, w in enumerate(ws):
        for ch in w["w"]:
            if KEEP.match(ch):
                B.append(ch)
                who.append(k)
    hit = [[] for _ in lines]
    for m in difflib.SequenceMatcher(None, A, B, autojunk=False).get_matching_blocks():
        for n in range(m.size):
            hit[owner[m.a + n]].append(who[m.b + n])
    caps, unread = [], []
    for i, l in enumerate(lines):
        size = sum(1 for ch in l if KEEP.match(ch))
        if not size:
            continue
        if len(hit[i]) / size < UNREAD:
            unread.append(l)
        else:
            caps.append(dict(t0=ws[min(hit[i])]["t0"], t1=ws[max(hit[i])]["t1"], text=l))
    return caps, unread


def read_srt(p):
    s = read_text(p)
    caps = []
    for block in re.split(r"\r?\n\s*\r?\n", s.strip()):
        lines = block.splitlines()
        k = next((i for i, l in enumerate(lines) if TIME.search(l)), None)
        if k is None:
            continue
        m = TIME.search(lines[k]).groups()
        text = "\n".join(lines[k + 1:]).strip()
        if text:
            caps.append(dict(t0=sec(*m[:4]), t1=sec(*m[4:]), text=text))
    caps.sort(key=lambda c: c["t0"])
    return caps


def write_srt(p, caps):
    body = "\n".join(f"{i}\n{ts(c['t0'])} --> {ts(c['t1'])}\n{c['text']}\n" for i, c in enumerate(caps, 1))
    Path(p).write_text(body, encoding="utf-8", newline="\n")


def run(*a):
    subprocess.run([str(x) for x in a], check=True, cwd=ROOT, env=ENV)


def transcribe(wav, words):
    """제작 PC 처럼 PyAV 가 막힌 곳은 3편에서 만든 우회판으로 넘어간다."""
    if words.exists():
        print("받아쓰기 재사용:", words)
        return
    r = subprocess.run([PY, ROOT / "tools/transcribe_words.py", wav, words], cwd=ROOT, env=ENV)
    if r.returncode:
        print("기본 받아쓰기 실패 — PyAV 우회판으로 다시 시도")
        run(PY, ROOT / "tools/scenes/sjk03/transcribe.py", wav, words)


def timing(caps, wav, tmp, name):
    src, out = tmp / f"{name}_captions.json", tmp / f"{name}_timing.json"
    src.write_text(json.dumps({"captions": caps}, ensure_ascii=False), encoding="utf-8")
    run(PY, ROOT / "tools/auto/sub_timing.py", src, wav, out)
    return json.loads(out.read_text(encoding="utf-8"))


def count(rows):
    return Counter(v for r in rows for v in r.get("verdict", ["판단불가"]))


def fix(caps, rows, every=False):
    """every = 대본 모드: 시각이 받아쓰기 어림이라 믿을 수 있는 줄은 모두 강제 정렬 시각으로 옮긴다."""
    new, moved = [dict(c) for c in caps], 0
    for k, (c, r) in enumerate(zip(new, rows)):
        v = r.get("verdict", [])
        if not v or "글 확인" in v or not (every or {"늦음", "이름", "먼저 꺼짐"} & set(v)):
            continue
        prev = rows[k - 1].get("offset") if k else None
        nxt = rows[k + 1].get("onset") if k + 1 < len(rows) else None
        if (prev and r["onset"] < prev - TAIL) or (nxt and r["offset"] > nxt + TAIL):
            continue                        # 이웃 줄과 정렬이 겹침 = 믿을 수 없는 시각 → 그대로 두고 보고만
        if every or "늦음" in v or "이름" in v:
            c["t0"] = r["onset"] - LEAD
        if every or "먼저 꺼짐" in v:
            c["t1"] = r["offset"] + TAIL
        moved += 1
    for a, b in zip(new, new[1:]):          # 앞 줄 끝이 다음 줄 시작을 넘지 않게
        a["t1"] = min(a["t1"], b["t0"])
    return new, moved


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    media, srt, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    is_srt = srt.suffix.lower() == ".srt"
    wav, words = out / "a16k.wav", out / "words.json"
    if not wav.exists():
        run("ffmpeg", "-v", "error", "-y", "-i", media.resolve(), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav.resolve())
    transcribe(wav.resolve(), words.resolve())
    unread = []
    if is_srt:
        caps = read_srt(srt)
    else:
        caps, unread = from_script(read_text(srt), words)
    if not caps:
        sys.exit(f"자막 줄을 못 읽음: {srt}")

    edit = out / "edit.json"
    edit.write_text(json.dumps({"items": [dict(c, track="C1") for c in caps]}, ensure_ascii=False), encoding="utf-8")
    diff = subprocess.run([PY, ROOT / "tools/auto/sub_diff.py", edit.resolve(), words.resolve(), (out / "글자차이.md").resolve()],
                          cwd=ROOT, env=ENV, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()

    before = timing(caps, wav.resolve(), out.resolve(), "전")
    fixed, moved = fix(caps, before, every=not is_srt)
    fixed_srt = out / f"{srt.stem}_정렬.srt"
    write_srt(fixed_srt, fixed)
    after = timing(fixed, wav.resolve(), out.resolve(), "후")

    hold = [r for r in after if r.get("verdict", ["판단불가"]) != ["맞음"]]
    rep = [f"# 자막 정합성 — {srt.name}", "",
           f"- 자막 {len(caps)}줄 · 글자 대조: {diff} → `글자차이.md`",
           f"- 고치기 전 {dict(count(before))}", f"- 시각 고친 줄 {moved}", f"- 고친 뒤 {dict(count(after))}",
           f"- 결과 SRT: `{fixed_srt.name}`(글자는 {'자막' if is_srt else '대본'} 그대로)", f"- 대본에 있는데 안 읽은 줄 {len(unread)}", "",
           *(["## 대본에 있는데 안 읽은 줄 — SRT 에서 뺐다", ""] + [f"- {l}" for l in unread] + [""] if unread else []),
           "## 아직 «맞음»이 아닌 줄 — 사람이 볼 것", "",
           "| 시각 | 판정 | lag | tail | 점수 | 자막 |", "|---|---|---|---|---|---|"]
    for r in hold:
        text = r["text"].replace("\n", " ").replace("|", "/")
        rep.append(f"| {r['t0']:.2f} | {', '.join(r.get('verdict', ['판단불가']))} | {r.get('lag')} | {r.get('tail')} | {r.get('score')} | {text} |")
    (out / "자막검수.md").write_text("\n".join(rep) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(rep[:8]))
    print("남은 줄", len(hold), "→", out / "자막검수.md")


if __name__ == "__main__":
    main()
