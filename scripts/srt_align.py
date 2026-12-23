# -*- coding: utf-8 -*-
r"""편집 영상 → 싱크 맞는 자동 자막. 영상만 · 영상 + 대본 · 영상 + 기존 SRT 세 가지로 돈다.

    python scripts/srt_align.py <편집 영상·음성> <출력 폴더>                       영상만 — 받아쓰기 글로 초안
    python scripts/srt_align.py <편집 영상·음성> <대본.txt> <출력 폴더>            대본 글자로 자막 생성
    python scripts/srt_align.py <편집 영상·음성> <자막.srt> <출력 폴더>            있는 자막의 시각만 고침
    옵션: --세로(세로 영상) · --사전 <파일>(용어 사전, SKILL.md 참고)

줄은 sub_rules.py 가 말 덩어리로 나누고, 시각은 강제 정렬이 잡는다. 받아쓰기는 글 후보와 대략 위치에만 쓴다.
«글 확인»·정렬 실패 줄은 시각을 건드리지 않고 자막검수.md 에 남긴다.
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
sys.path.insert(0, str(HERE))
import sub_rules as RULES  # noqa: E402

TIME = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
LEAD, TAIL = 0.05, 0.05          # 고친 줄: 말 시작 0.05초 앞 ~ 말 끝 0.05초 뒤 (사람 자막 중앙값 −0.05초)
JOIN = 0.5                       # 줄 사이 말 없는 시간이 이보다 짧으면 이어 붙인다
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


def script_words(text):
    """제목·메모 줄을 빼고 대본을 어절 목록으로."""
    W = []
    for raw in text.splitlines():
        t = raw.strip()
        if not t or t.startswith(("#", ">", "```", "---", "|")) or re.fullmatch(r"\[[^\]]*\]", t):
            continue
        W += re.sub(r"\[[^\]]*\]", " ", re.sub(r"^[-*]\s+", "", t)).replace("**", "").split()
    return W


def word_rows(words):
    return [w for s in json.loads(Path(words).read_text(encoding="utf-8")) for w in s["words"]]


def make_lines(W, tall=False, keep=(), comma=True):
    """어절 → 자막 줄(sub_rules: 말 덩어리 · 금지 자리 차단 · 줄 끝 부호 없음)."""
    m = json.loads(RULES.TABLE.read_text(encoding="utf-8"))
    return [t for t in (RULES.tidy(l, comma) for l in RULES.lines_of(W, RULES.split(W, m, RULES.TALL if tall else RULES.LONG, keep))) if t]


def locate(lines, words):
    """자막 줄 ↔ 받아쓰기를 글자로 맞춰 줄마다 대략 시각을 찾는다(정확한 시각은 뒤의 강제 정렬이 잡는다)."""
    A, owner = [], []
    for i, l in enumerate(lines):
        for ch in l:
            if KEEP.match(ch):
                A.append(ch)
                owner.append(i)
    B, who = [], []
    ws = word_rows(words)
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
    Path(p).write_text(body, encoding="utf-8-sig", newline="\r\n")   # 프리미어: BOM 이 없으면 한글이 깨지는 판이 있다


def run(*a):
    subprocess.run([str(x) for x in a], check=True, cwd=ROOT, env=ENV)


def transcribe(wav, words):
    """PyAV 가 막힌 PC 는 우회판으로 넘어간다."""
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
    """every = 새로 만든 자막: 시각이 받아쓰기 어림이라 믿을 수 있는 줄은 모두 강제 정렬 시각으로 옮기고 줄을 이어 붙인다."""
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
    for a, b in zip(new, new[1:]):          # 겹침 없음 · 새 자막은 짧은 틈을 이어 붙임
        a["t1"] = b["t0"] if every and b["t0"] - a["t1"] < JOIN else min(a["t1"], b["t0"])
    return new, moved


def main():
    a = sys.argv[1:]
    tall = "--세로" in a
    a = [x for x in a if x != "--세로"]
    rep_w, keep = {}, set()
    if "--사전" in a:
        k = a.index("--사전")
        rep_w, keep = RULES.load_dict(a[k + 1])
        del a[k:k + 2]
    if len(a) not in (2, 3):
        sys.exit(__doc__)
    media, srt, out = Path(a[0]).resolve(), (Path(a[1]).resolve() if len(a) == 3 else None), Path(a[-1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    is_srt = bool(srt) and srt.suffix.lower() == ".srt"
    wav, words = out / "a16k.wav", out / "words.json"
    if not wav.exists():
        run("ffmpeg", "-v", "error", "-y", "-i", media.resolve(), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav.resolve())
    transcribe(wav.resolve(), words.resolve())
    unread = []
    if is_srt:
        caps = read_srt(srt)
        kind, name = "자막", f"{srt.stem}_정렬.srt"
    elif srt:
        caps, unread = locate(make_lines(script_words(read_text(srt)), tall, keep, True), words)
        kind, name = "대본", f"{srt.stem}_자막.srt"
    else:
        W = [rep_w.get(RULES.clean(w), RULES.clean(w)) + w[len(RULES.clean(w)):] for w in (x for r in word_rows(words) for x in r["w"].split())]
        caps, _ = locate(make_lines(W, tall, keep, False), words)
        kind, name = "받아쓰기", f"{media.stem}_자막.srt"
    if not caps:
        sys.exit(f"자막 줄을 못 만듦: {srt or media}")

    edit = out / "edit.json"
    edit.write_text(json.dumps({"items": [dict(c, track="C1") for c in caps]}, ensure_ascii=False), encoding="utf-8")
    diff = subprocess.run([PY, ROOT / "tools/auto/sub_diff.py", edit.resolve(), words.resolve(), (out / "글자차이.md").resolve()],
                          cwd=ROOT, env=ENV, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()

    before = timing(caps, wav.resolve(), out.resolve(), "전")
    fixed, moved = fix(caps, before, every=not is_srt)
    fixed_srt = out / name
    write_srt(fixed_srt, fixed)
    if not is_srt:                       # 2차: 잡힌 시각으로 짧게 묶어 한 번 더 — 묶음 안에서 밀린 줄을 바로잡는다
        os.environ["SUB_CHUNK"] = ENV["SUB_CHUNK"] = "8"
        fixed, more = fix(fixed, timing(fixed, wav.resolve(), out.resolve(), "중"), every=True)
    write_srt(fixed_srt, fixed)
    os.environ["SUB_CHUNK"] = ENV["SUB_CHUNK"] = "25"     # 검수는 묶음을 달리해 다시 잰다
    after = timing(fixed, wav.resolve(), out.resolve(), "후")

    hold = [r for r in after if r.get("verdict", ["판단불가"]) != ["맞음"]]
    ok = sum(1 for r in after if r.get("verdict") == ["맞음"])
    rep = [f"# 자막 검수 — {name}", "",
           f"- 글 기준 {kind} · 자막 {len(caps)}줄 · 글자 대조: {diff} → `글자차이.md`",
           f"- 고치기 전 {dict(count(before))}", f"- 시각 고친 줄 {moved}", f"- 고친 뒤 {dict(count(after))} · 맞음 {ok}/{len(after)}",
           f"- 대본에 있는데 안 읽은 줄 {len(unread)}", "",
           *(["## 대본에 있는데 안 읽은 줄 — SRT 에서 뺐다", ""] + [f"- {l}" for l in unread] + [""] if unread else []),
           "## 아직 «맞음»이 아닌 줄 — 사람이 볼 것", "",
           "| 시각 | 판정 | lag | tail | 점수 | 자막 |", "|---|---|---|---|---|---|"]
    for r in hold:
        text = r["text"].replace("\n", " ").replace("|", "/")
        rep.append(f"| {r['t0']:.2f} | {', '.join(r.get('verdict', ['판단불가']))} | {r.get('lag')} | {r.get('tail')} | {r.get('score')} | {text} |")
    (out / "자막검수.md").write_text("\n".join(rep) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(rep[:8]))
    print("결과:", fixed_srt, "· 남은 줄", len(hold), "→", out / "자막검수.md")


if __name__ == "__main__":
    main()
