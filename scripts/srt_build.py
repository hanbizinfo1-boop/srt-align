# -*- coding: utf-8 -*-
r"""확정 글 + 편집본 목소리 + 컷 위치 → 컷에 0프레임으로 맞는 납품용 자막 SRT.

  · 글 = 사람이 확정한 글 파일. 보이는 글은 표준말 지시어로 바꾸고, 정렬은 들린 소리로 한다
  · 시각 = 강제 정렬 + 소리 세기 보정. 시작 = 말 시작 −0.05초, 줄 사이는 이어 붙임(틈 0),
    말 없는 시간이 0.5초를 넘을 때만 띄우고 그때 끝 = 말 끝 +0.1초
  · 컷 근처 경계는 V1 컷 프레임에 딱 붙인다(--seq)

글 파일(UTF-8) — 받아쓰기 구간 한 줄에 «구간 시작초 글»:
    0.00 하루 {3만 원|삼만 원} 정도로 / 시작하시면 됩니다
  {보이는 글|읽는 소리} = 숫자처럼 소리와 글자가 다른 곳 · « / » = 줄 나눔 · 시작초 앞 «+» = 앞 줄에 이어 붙임 · «#» = 메모
  « / » 도 «+» 도 하나도 없으면 말 덩어리 규칙(sub_rules)이 줄을 나눈다.

    python srt_build.py draft <words.json> <글.txt>                                  # 받아쓰기 → 글 파일 초안(숫자 읽기 자동)
    python srt_build.py build <글.txt> <words.json> <목소리16k.wav> <출력 폴더> [--seq <시퀀스.json>]
    python srt_build.py verify <글.txt> <words.json> <목소리16k.wav> <출력 폴더>      # 시각 검증
    python srt_build.py cutcheck <시퀀스.json> [자막.srt]                             # 자막 경계 ↔ V1 컷 대조
    python srt_build.py test <목소리16k.wav> <시작초> <끝초> "후보1" "후보2" …        # 들린 말 후보를 정렬 점수로 비교
    python srt_build.py stt <목소리16k.wav> <시작초> <끝초> …                         # 그 구간만 다시 받아쓰기
    옵션: --fps 29.97 (시퀀스 프레임 속도, 기본 59.94)
"""
import json
import re
import sys
from pathlib import Path

import soundfile as sf

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "vendor/tools/auto")]
import sub_rules  # noqa: E402

FD = 1001 / 60000                 # 프레임 한 칸(초). 기본 59.94, --fps 로 바꾼다
LEAD, TAIL, GAP, MIN_DUR = 0.05, 0.10, 0.5, 0.8
BLOCK_GAP = 0.40                  # 받아쓰기 구간 사이 쉼이 이보다 길면 줄을 거기서 반드시 끊는다
CORE = 22.0                       # 정렬 한 번에 맡는 길이(초) — 앞뒤로 구간 하나씩 문맥을 붙여 가장자리 흔들림을 버린다
READ = {"AI": "에이아이", "DB": "디비", "DB들": "디비들", "CPA": "씨피에이", "CS": "씨에스", "CRM": "씨알엠",
        "KPI": "케이피아이", "ERP": "이알피", "ROI": "로아이"}


def Aligner():
    from ko_align import Aligner as A             # cutcheck 는 torch 없이도 돌게 늦게 부른다
    return A()


def set_fps(v):
    """프레임 격자와 프레임 단위 허용치를 시퀀스에 맞춘다(허용치는 59.94 기준 값을 시간으로 맞춰 줄인다)."""
    global FD, SNAP_TOL, NEAR, REACH
    v = float(v)
    ntsc = abs(v * 1.001 - round(v * 1.001)) < 0.01 and abs(v - round(v)) > 0.005
    FD = 1001 / (round(v * 1.001) * 1000) if ntsc else 1 / v
    k = (1 / FD) / 59.94
    SNAP_TOL, NEAR, REACH = (max(1, round(n * k)) for n in (4, 6, 20))


def reading(word):
    """글자 → 읽는 소리(정렬용). AI·DB 는 붙은 조사까지 바꾼다."""
    w = word
    for k, v in READ.items():
        if re.match(rf"^{k}(?![A-Za-z])", w):
            w = v + w[len(k):]
            break
    if re.search(r"\d", w):
        raise ValueError(f"숫자는 {{글|소리}} 로 적어야 한다: {word}")
    return w


def parse(path):
    """→ 구간 목록 [{t0, join, words:[(보이는, 읽는)], brk:{줄 끝 어절 번호}}]

    줄 확정 모드: 글에 « / » 가 있으면 그 자리와 구간 끝에서만 줄을 끊는다(자동 나누기 안 씀).
    시작초 앞 «+» 는 그 구간을 앞 줄에 이어 붙인다.
    """
    segs = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        t, body = s.split(" ", 1)
        join = t.startswith("+")
        words, brk = [], set()
        for m in re.finditer(r"\{([^|}]+)\|([^}]+)\}|(\S+)", body):
            if m.group(3) == "/":
                brk.add(len(words) - 1)
            elif m.group(3):
                words.append((standard(m.group(3)), reading(m.group(3))))   # 보이는 글은 표준말, 정렬은 들린 그대로
            else:
                d, r = m.group(1).split(), m.group(2).split()
                if len(d) == len(r):
                    words += list(zip(d, r))
                else:
                    words += [(d[0], " ".join(r))] + [(x, "") for x in d[1:]]
        segs.append(dict(t0=float(t.lstrip("+")), join=join, words=words, brk=brk))
    return segs


def seg_times(segs, wj):
    """받아쓰기 구간 끝 = words.json 에서 같은 시작의 구간 끝."""
    ref = json.loads(Path(wj).read_text(encoding="utf-8"))
    for s in segs:
        r = min(ref, key=lambda x: abs(x["t0"] - s["t0"]))
        assert abs(r["t0"] - s["t0"]) < 0.02, f"받아쓰기에 없는 구간 시작 {s['t0']}"
        s["t1"] = r["t1"]


def split_lines(segs, rules):
    """→ (어절 목록, 줄 [(어절 번호들)]). 줄 확정 모드면 « / »·구간 끝에서, 아니면 쉼(>BLOCK_GAP) 덩어리마다 sub_rules.split."""
    flat = [(si, d, r) for si, s in enumerate(segs) for d, r in s["words"]]
    explicit = any(s["brk"] or s["join"] for s in segs)
    if explicit:
        lines, cur = [], []
        for si, s in enumerate(segs):
            if cur and not s["join"]:
                lines.append(cur)
                cur = []
            base = len([1 for x in flat if x[0] < si])
            for wi in range(len(s["words"])):
                cur.append(base + wi)
                if wi in s["brk"]:
                    lines.append(cur)
                    cur = []
        if cur:
            lines.append(cur)
        return flat, lines
    m = json.loads(rules.TABLE.read_text(encoding="utf-8"))
    blocks, cur = [], []
    for k, (si, d, r) in enumerate(flat):
        if cur and flat[cur[-1]][0] != si and segs[si]["t0"] - segs[flat[cur[-1]][0]]["t1"] > BLOCK_GAP:
            blocks.append(cur)
            cur = []
        cur.append(k)
    blocks.append(cur)
    lines = []
    for b in blocks:
        W = [flat[k][1] for k in b]
        br = rules.split(W, m, rules.LONG)
        cur = []
        for k, x in zip(b, br):
            cur.append(k)
            if x:
                lines.append(cur)
                cur = []
        if cur:
            lines.append(cur)
    return flat, lines


def align_all(segs, flat, x, sr, al):
    """구간을 CORE 초씩 묶어 앞뒤 구간 하나를 문맥으로 붙여 정렬하고, 가운데 구간 어절 시각만 쓴다."""
    by_seg = {}
    for k, (si, d, r) in enumerate(flat):
        by_seg.setdefault(si, []).append(k)
    span = [None] * len(flat)
    dur = len(x) / sr
    i = 0
    while i < len(segs):
        j = i
        while j + 1 < len(segs) and segs[j + 1]["t1"] - segs[i]["t0"] < CORE:
            j += 1
        a_i, b_j = max(0, i - 1), min(len(segs) - 1, j + 1)
        a = max(0.0, segs[a_i]["t0"] - 0.4)
        b = min(dur, segs[b_j]["t1"] + 0.4)
        ks, toks = [], []
        for si in range(a_i, b_j + 1):
            for k in by_seg.get(si, []):
                for part in flat[k][2].split():
                    ks.append(k)
                    toks.append(part)
        res = al.align(x[int(a * sr):int(b * sr)], toks)
        for k, rr in zip(ks, res):
            if rr is None or not (i <= flat[k][0] <= j):
                continue
            t0, t1, sc = a + rr[0], a + rr[1], rr[2]
            if span[k] is None:
                span[k] = [t0, t1, [sc]]
            else:
                span[k][1] = t1
                span[k][2].append(sc)
        i = j + 1
    return [None if s is None else (s[0], s[1], sum(s[2]) / len(s[2])) for s in span]


def snap(t):
    return round(t / FD) * FD


def fr(t):
    return int(round(t / FD))


def ts(t):
    """프레임 격자 시각 → SRT 시각. 그 프레임 시작 +1ms 안쪽으로 적는다 —
    59.94 한 칸은 16.683ms 라 ms 반올림만 하면 프리미어가 옆 프레임으로 넣을 수 있다. 버림·반올림 어느 쪽으로 읽어도 같은 프레임."""
    n = fr(max(0.0, t))
    ms = int(n * FD * 1000) + 1 if n else 0
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


# ── 컷 프레임에 딱 붙이기
SNAP_TOL = 4      # 정렬 흔들림 허용(프레임). 컷이 «앞 줄 말 끝 −4 ~ 다음 줄 말 시작 +4» 안에 있으면 그 컷이 두 줄의 경계
NEAR = 6          # 점검: 컷에서 1~6프레임(0.1초) 옆에 남은 경계 = 어긋남
REACH = 20        # 컷이 말 시각에서 이만큼(프레임) 넘게 떨어지면 옮기지 않는다(긴 낱말을 크게 자르지 않게)


def load_cuts(seq):
    """read_prproj JSON → V1 컷 프레임 번호(0 과 끝 포함)."""
    it = json.loads(Path(seq).read_text(encoding="utf-8"))["items"]
    v = [i for i in it if i["track"] == "V1"]
    return sorted({fr(i["t0"]) for i in v} | {fr(i["t1"]) for i in v})


def snap_cuts(caps, cuts):
    """두 줄 말 사이 쉼에 컷이 있으면 경계를 그 컷 프레임으로 옮긴다. 말 도중에 있는 컷(줄 안쪽)은 건드리지 않는다.
    쉼 안에 컷이 여럿이면(말 없는 짧은 클립) 다음 줄 말이 시작하는 클립의 첫 프레임(마지막 컷) — 틈 0 을 지킨다."""
    import bisect
    gap_f = fr(GAP)
    note = []
    # 무음 컷은 낱말 한가운데를 자르지 않는다 → 정렬상 컷에 걸친 낱말(앞 줄 마지막 · 다음 줄 첫 낱말)은 정렬 오차로 본다.
    # 실측: 정렬이 다음 줄 «그래서»를 컷보다 9 · 17프레임 앞에 잡았고, 편집자는 경계를 컷에 두었다.

    def words_of(c):
        return [w for w in (c or {}).get("words", []) if w[1] is not None]

    for k in range(len(caps) + 1):
        p = caps[k - 1] if k else None
        n = caps[k] if k < len(caps) else None
        pw, nw = words_of(p), words_of(n)
        if p:
            lo = min(fr(pw[-1][1]) + 1 if pw else fr(p["off"]), fr(p["off"]) - SNAP_TOL)
            lo = max(lo, fr(p["off"]) - REACH)
        else:
            lo = 0
        if n:
            hi = max(fr(nw[0][2]) - 1 if nw else fr(n["on"]), fr(n["on"]) + SNAP_TOL)
            hi = min(hi, fr(n["on"]) + REACH)
        else:
            hi = cuts[-1]
        inside = cuts[bisect.bisect_left(cuts, lo):bisect.bisect_right(cuts, hi)]
        if not inside:
            continue
        c = inside[-1] if n else inside[0]
        if len(inside) > 1:
            note.append(f"쉼 안 컷 {len(inside)}개 — {c * FD:.2f}초 컷에 맞춤 «{(n or p)['text']}»")
        if n is not None and fr(n["on"]) - c <= gap_f:
            n["t0"] = c * FD
        if p is not None:
            if c - fr(p["off"]) <= gap_f:
                p["t1"] = c * FD
            else:
                p["t1"] = min(p["t1"], c * FD)
                # 말 없는 틈이 긴데 컷이 여럿이면 앞 줄 끝은 첫 컷에(빈칸 · 배속 구간 앞에서 1~5프레임 모자라던 것)
                if fr(p["off"]) <= inside[0] <= fr(p["off"]) + gap_f:
                    p["t1"] = inside[0] * FD
    for k in range(len(caps) - 1):                # 옮긴 뒤 겹침 없게 · 0.5초 안 되는 틈은 이어 붙임(틈 0 규칙, 사이에 컷이 있으면 그 컷에서)
        p, n = caps[k], caps[k + 1]
        if p["t1"] > n["t0"]:
            p["t1"] = n["t0"]
        a, b = fr(p["t1"]), fr(n["t0"])
        if 0 < b - a < gap_f:
            inner = cuts[bisect.bisect_right(cuts, a):bisect.bisect_left(cuts, b)]
            if inner:
                p["t1"] = n["t0"] = inner[0] * FD
            else:
                p["t1"] = n["t0"]
    return note


def cut_report(bounds, cuts):
    """경계(프레임) 목록 → (컷에 딱, 컷 1~NEAR 옆 목록)."""
    import bisect
    exact, near = 0, []
    for b, label in bounds:
        i = bisect.bisect_left(cuts, b)
        d = min((cuts[j] - b for j in (i - 1, i) if 0 <= j < len(cuts)), key=abs)
        if d == 0:
            exact += 1
        elif abs(d) <= NEAR:
            near.append((b, d, label))
    return exact, near


def refine(caps, x, sr, loud=12.0, min_shift=0.08):
    """자막이 말보다 늦게 뜨거나 먼저 꺼지지 않게 소리 세기로 보정한다.

    강제 정렬은 모음으로 시작하는 말·컷 바로 뒤 첫 음절을 짧게 눌러 시작을 늦게 잡을 때가 있다(실측 최대 0.55초).
    정렬 시작에서 뒤로, 바닥 소음 +loud dB 넘는 소리가 끊기지 않고 이어지는 만큼 시작을 당긴다(앞 줄 말 끝 +0.05초까지).
    끝도 같은 방식으로 이어지는 소리만큼 늘린다(다음 줄 시작 −0.05초까지). min_shift 보다 작은 차이는 그대로 둔다.
    """
    import numpy as np
    hop = int(sr * 0.01)
    rms = np.sqrt(np.convolve(x ** 2, np.ones(hop) / hop, "same")[::hop] + 1e-12)
    db = 20 * np.log10(rms)
    th = np.percentile(db, 10) + loud
    for k, c in enumerate(caps):
        lo = (caps[k - 1]["off"] + 0.05) if k else 0.0
        i = int(round(c["on"] * 100))
        while i - 1 > lo * 100 and db[i - 1] > th:
            i -= 1
        if c["on"] - i / 100 > min_shift and i / 100 > lo + 0.01:
            c["on_align"], c["on"] = c["on"], i / 100
        else:
            # 정렬이 첫 어절을 눌렀다(«이» 0.02초 · 2음절 이상 초당 13음절 넘음 · 점수 0.4 미만) + 바로 앞(0.3초 안)에
            # 따로 떨어진 소리 덩어리(0.08초 이상, 바닥 +15dB)가 있으면 그 덩어리가 첫 어절이다
            w0 = c["words"][0]
            n0 = max(1, len(re.findall(r"[가-힣]", w0[0])))
            squeezed = w0[1] is not None and ((w0[2] - w0[1]) <= 0.04 or (n0 >= 2 and n0 / max(w0[2] - w0[1], 0.01) > 13) or w0[3] < 0.4)
            if squeezed:
                on_i = i                                     # 정렬 시작이 든 소리 덩어리의 시작(위에서 찾은 i)
                j = on_i - 1
                while j > lo * 100 and db[j] <= th:
                    j -= 1                                   # 정렬 시작 바로 앞 조용한 틈
                end_b = j
                while j - 1 > lo * 100 and db[j - 1] > th:
                    j -= 1                                   # 그 앞 소리 덩어리
                if (end_b - j) >= 8 and db[j:end_b + 1].max() > th + 3 and (on_i - end_b) <= 30 and j / 100 > lo + 0.01:
                    c["on_align"], c["on"] = c["on"], j / 100
        hi =(caps[k + 1]["on"] - 0.05) if k + 1 < len(caps) else len(db) / 100
        j = int(round(c["off"] * 100))
        while j + 1 < min(hi * 100, len(db)) and db[j + 1] > th:
            j += 1
        if j / 100 - c["off"] > min_shift and j / 100 < hi - 0.01:
            c["off_align"], c["off"] = c["off"], j / 100


# ── 표준말 — 지시어 사투리·구어 꼴만 바꾼다. 실제로 한 말버릇(«하면은» «뭐» «엄청»)은 그대로 둔다.
# 뜻이 둘인 꼴(고기 · 조기 · 일로 · 글로)은 자동으로 바꾸지 않고 글 파일에서 사람이 고친다.
STD = [
    (r"^요거", "이거"), (r"^요것", "이것"), (r"^요기(?!요)", "여기"), (r"^요렇", "이렇"), (r"^요런", "이런"),
    (r"^요번", "이번"), (r"^요쪽", "이쪽"), (r"^요짝", "이쪽"), (r"^이짝", "이쪽"), (r"^이까지", "여기까지"),
    (r"^고거", "그거"), (r"^고것", "그것"), (r"^고렇", "그렇"), (r"^고런", "그런"), (r"^조거", "저거"), (r"^조렇", "저렇"), (r"^조런", "저런"),
    (r"^애지간", "어지간"), (r"^애당시", "애당초"),
]


def standard(word):
    for a, b in STD:
        if re.match(a, word):
            return re.sub(a, b, word, count=1)
    return word


def build(txt, wj, wav, out, seq=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rules = sub_rules
    segs = parse(txt)
    seg_times(segs, wj)
    flat, lines = split_lines(segs, rules)
    x, sr = sf.read(wav, dtype="float32")
    al = Aligner()
    span = align_all(segs, flat, x, sr, al)
    caps = []
    for ln in lines:
        sp = [span[k] for k in ln if span[k] is not None]
        text = re.sub(r"(?<=[가-힣])\.(?=\s)", "", rules.cap_text(" ".join(flat[k][1] for k in ln)))   # 줄 가운데 마침표도 뺀다
        caps.append(dict(text=text, on=sp[0][0], off=sp[-1][1], score=min(s[2] for s in sp),
                         words=[(flat[k][1], *(span[k] or (None, None, None))) for k in ln]))
    refine(caps, x, sr)
    for k, c in enumerate(caps):
        c["t0"] = snap(c["on"] - LEAD)
        if k and c["t0"] < caps[k - 1]["off"] - 0.02:        # 말이 바짝 붙은 곳 — 앞 줄 마지막 소리를 0.02초 넘게 자르지 않게
            c["t0"] = min(snap(caps[k - 1]["off"] - 0.02 + FD / 2), snap(c["on"]))
    for k, c in enumerate(caps):
        n = caps[k + 1] if k + 1 < len(caps) else None
        if n is not None and n["t0"] - snap(c["off"] + TAIL) < GAP:      # 자막 사이 틈이 0.5초 안 되면 이어 붙임(규칙 검사와 같은 기준)
            c["t1"] = n["t0"]
        else:
            c["t1"] = snap(c["off"] + TAIL)
            if c["t1"] - c["t0"] < MIN_DUR:
                c["t1"] = snap(min(c["t0"] + MIN_DUR, n["t0"] if n else c["t0"] + MIN_DUR))
    if seq:
        cuts = load_cuts(seq)
        note = snap_cuts(caps, cuts)
        bounds = [(fr(c["t0"]), f"시작 «{c['text']}»") for c in caps] + [(fr(c["t1"]), f"끝 «{c['text']}»") for c in caps]
        exact, near = cut_report(bounds, cuts)
        rep = [f"컷 맞춤: 경계 {len(bounds)} 중 컷에 딱 {exact} · 컷 1~{NEAR}프레임 옆 {len(near)}"]
        rep += [f"   {b * FD:9.3f}초 컷까지 {d:+d}프레임 {lab}" for b, d, lab in near]
        rep += [f"   {x}" for x in note]
        (out / "컷맞춤.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")
        print("\n".join(rep[:40]))
    std = sorted({(r, d) for s in parse(txt) for d, r in s["words"] if d != r and re.sub(r"[^가-힣A-Za-z0-9]", "", d) != re.sub(r"[^가-힣A-Za-z0-9]", "", r) and standard(r) == d})
    if std:
        print("표준말로 바꾼 낱말:", " · ".join(f"{r}→{d}" for r, d in std))
    srt = "".join(f"{i}\n{ts(c['t0'])} --> {ts(c['t1'])}\n{c['text']}\n\n" for i, c in enumerate(caps, 1))
    # 프리미어용 SRT 는 UTF-8 BOM + CRLF — BOM 이 없으면 한글이 깨지는 판이 있다
    (out / "자막.srt").write_text(srt, encoding="utf-8-sig", newline="\r\n")
    (out / "정렬.json").write_text(json.dumps(caps, ensure_ascii=False, indent=1), encoding="utf-8")
    low = sorted((w for c in caps for w in c["words"] if w[3] is not None), key=lambda w: w[3])[:40]
    short = [c for c in caps if c["t1"] - c["t0"] < MIN_DUR - 1e-6]
    print(f"줄 {len(caps)} · 짧은 줄(<{MIN_DUR}초) {len(short)} · 최장 {max(len(c['text']) for c in caps)}자"
          f" · 소리 세기로 시작 당김 {sum('on_align' in c for c in caps)}줄 · 끝 늘림 {sum('off_align' in c for c in caps)}줄")
    print("정렬 점수 낮은 어절:", " ".join(f"{w[0]}({w[1]:.2f}:{w[3]:.2f})" for w in low[:25]))


def test(wav, t0, t1, cands):
    x, sr = sf.read(wav, dtype="float32")
    al = Aligner()
    seg = x[int(float(t0) * sr):int(float(t1) * sr)]
    for c in cands:
        toks = [reading(w) for w in c.split()]
        res = al.align(seg, toks)
        r = [v for v in res if v]
        print(f"{sum(v[2] for v in r) / len(r):.3f}  " + " ".join(f"{w}({v[2]:.2f})" if v else w for w, v in zip(c.split(), res)))


def verify(txt, wj, wav, out):
    """① 정렬 묶음 길이(CORE)를 12·40초로 바꿔 다시 정렬 → 줄 시작이 흔들리는지
    ② 앞이 0.2초 넘게 조용한 줄은 소리 세기(10ms RMS)로 말 시작을 따로 재서 정렬 시작과 비교"""
    import numpy as np
    global CORE
    caps = json.loads((Path(out) / "정렬.json").read_text(encoding="utf-8"))
    rules = sub_rules
    segs = parse(txt)
    seg_times(segs, wj)
    flat, lines = split_lines(segs, rules)
    x, sr = sf.read(wav, dtype="float32")
    al = Aligner()
    rep = []
    base = [c["on"] for c in caps]
    for core in (12.0, 40.0):
        CORE = core
        span = align_all(segs, flat, x, sr, al)
        on = [next(span[k][0] for k in ln if span[k] is not None) for ln in lines]
        d = np.abs(np.array(on) - np.array(base))
        bad = [(round(base[i], 2), round(on[i] - base[i], 3), caps[i]["text"]) for i in np.argsort(-d)[:8] if d[i] > 0.03]
        rep.append(f"묶음 {core:.0f}초: 줄 시작 차이 ≤0.02초 {np.mean(d <= 0.02) * 100:.1f}% · ≤0.05초 {np.mean(d <= 0.05) * 100:.1f}% · 최대 {d.max():.3f}초")
        rep += [f"   {b}" for b in bad]
    hop = int(sr * 0.01)
    rms = np.sqrt(np.convolve(x ** 2, np.ones(hop) / hop, "same")[::hop] + 1e-12)
    db = 20 * np.log10(rms)
    floor = np.percentile(db, 10)
    diffs, rows = [], []
    for k, c in enumerate(caps):
        prev_off = caps[k - 1]["off"] if k else 0.0
        if c["on"] - prev_off < 0.2:
            continue
        a, b = int((prev_off + 0.05) * 100), int((c["on"] + 0.4) * 100)
        hit = next((i for i in range(a, b) if (db[i:i + 2] > floor + 12).all()), None)
        if hit is None:
            continue
        e = hit / 100
        diffs.append(c["on"] - e)
        rows.append((round(c["on"], 2), round(c["on"] - e, 3), c["text"]))
    d = np.array(diffs)
    rep.append(f"소리 세기 말 시작 비교 {len(d)}줄(앞이 0.2초 넘게 조용한 줄): 정렬 − 세기 중앙 {np.median(d):+.3f}초 · |차이|≤0.05초 {np.mean(np.abs(d) <= 0.05) * 100:.1f}% · ≤0.1초 {np.mean(np.abs(d) <= 0.1) * 100:.1f}%")
    rep += [f"   {r}" for r in sorted(rows, key=lambda r: -abs(r[1]))[:10]]
    import types
    sys.modules.setdefault("av", types.ModuleType("av"))      # PyAV 가 막힌 PC 대비 — 여기선 안 쓴다
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    ts_ = get_speech_timestamps(x, VadOptions(threshold=0.5, min_silence_duration_ms=120, speech_pad_ms=0, min_speech_duration_ms=80))
    starts = np.array([t["start"] / sr for t in ts_])
    vd, vrows = [], []
    for k, c in enumerate(caps):
        prev_off = caps[k - 1]["off"] if k else 0.0
        if c["on"] - prev_off < 0.2:
            continue
        near = starts[(starts > prev_off + 0.03) & (starts < c["on"] + 0.4)]
        if not len(near):
            continue
        v = near[np.argmin(np.abs(near - c["on"]))]
        vd.append(c["on"] - v)
        vrows.append((round(c["on"], 2), round(c["on"] - v, 3), c["text"]))
    vd = np.array(vd)
    rep.append(f"음성 감지(silero VAD) 말 시작 비교 {len(vd)}줄: 정렬 − VAD 중앙 {np.median(vd):+.3f}초 · |차이|≤0.05초 {np.mean(np.abs(vd) <= 0.05) * 100:.1f}% · ≤0.1초 {np.mean(np.abs(vd) <= 0.1) * 100:.1f}% · 자막이 말보다 늦음(정렬−VAD>+0.1) {int(np.sum(vd > 0.1))}줄")
    rep += [f"   {r}" for r in sorted(vrows, key=lambda r: -abs(r[1]))[:12]]
    sub = [c["t0"] - c["on"] for c in caps]
    rep.append(f"자막 시작 − 말 시작: 최소 {min(sub):+.3f} · 최대 {max(sub):+.3f}초(규칙 −0.1~0)")
    (Path(out) / "시각검증.txt").write_text("\n".join(rep) + "\n", encoding="utf-8")
    print("\n".join(rep))


def draft(wj, txt):
    """받아쓰기 → 글 파일 초안. 숫자는 {보이는 글|읽는 소리} 로 적는다 — 사람이 글·줄 나눔을 고친 뒤 build."""
    from ko_align import spoken
    out = ["# 받아쓰기 초안 — 고유명사 · 숫자 읽기 · 띄어쓰기를 고치고 « / » 로 줄을 나눈다"]
    for s in json.loads(Path(wj).read_text(encoding="utf-8")):
        ws = [f"{{{x}|{spoken(x)}}}" if re.search(r"\d", x) else x for w in s["words"] for x in w["w"].split()]
        if ws:
            out.append(f"{s['t0']} " + " ".join(ws))
    p = Path(txt)
    if p.exists():
        sys.exit(f"이미 있음(덮어쓰지 않음): {p}")
    p.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print(f"글 초안 {len(out) - 1}구간 → {p}")


def stt(wav, spans):
    import torch  # noqa: F401  cuBLAS DLL 이 torch 안에 있다
    import types
    sys.modules.setdefault("av", types.ModuleType("av"))      # PyAV 가 막힌 PC 대비 — 소리는 numpy 로 넘긴다
    from faster_whisper import WhisperModel
    x, sr = sf.read(wav, dtype="float32")
    model = WhisperModel("large-v3", device="cuda", compute_type="int8_float16")
    for a, b in zip(spans[::2], spans[1::2]):
        seg = x[int(float(a) * sr):int(float(b) * sr)]
        for beam, temp in ((5, 0.0), (1, 0.4)):
            r, _ = model.transcribe(seg, language="ko", beam_size=beam, temperature=temp, vad_filter=False,
                                    condition_on_previous_text=False, word_timestamps=True)
            print(f"{a}~{b} beam{beam} t{temp}: " + " ".join(f"{w.word.strip()}@{float(a) + w.start:.2f}" for s_ in r for w in s_.words))


if __name__ == "__main__":
    if "--fps" in sys.argv:
        i = sys.argv.index("--fps")
        set_fps(sys.argv[i + 1])
        del sys.argv[i:i + 2]
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    if sys.argv[1] == "draft":
        draft(sys.argv[2], sys.argv[3])
    elif sys.argv[1] == "build":
        build(*sys.argv[2:6], seq=sys.argv[sys.argv.index("--seq") + 1] if "--seq" in sys.argv else None)
    elif sys.argv[1] == "cutcheck":
        # 넣은 뒤 대조: python srt_build.py cutcheck <최신 저장본 read_prproj JSON> [자막.srt]
        # SRT 를 안 주면 그 JSON 의 자막 트랙(C1)을 본다 — 프리미어에 들어간 그대로
        cuts = load_cuts(sys.argv[2])
        if len(sys.argv) > 3:
            raw = Path(sys.argv[3]).read_text(encoding="utf-8-sig").replace("\r", "")
            caps = []
            for b in raw.strip().split("\n\n"):
                L = b.split("\n")
                t = [int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000 for h, m, s, ms in re.findall(r"(\d+):(\d+):(\d+),(\d+)", L[1])]
                caps.append(dict(t0=t[0], t1=t[1], text=" ".join(L[2:])))
        else:
            it = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["items"]
            caps = sorted([i for i in it if i["track"].startswith("C")], key=lambda i: i["t0"])
        bounds = [(int(c["t0"] / FD + 0.5), f"시작 «{c['text']}»") for c in caps] + [(int(c["t1"] / FD + 0.5), f"끝 «{c['text']}»") for c in caps]
        exact, near = cut_report(bounds, cuts)
        print(f"자막 {len(caps)}줄 · 경계 {len(bounds)} 중 컷에 딱 {exact} · 컷 1~{NEAR}프레임 옆 {len(near)}")
        for b, d, lab in sorted(near):
            print(f"   {b * FD:9.3f}초 컷까지 {d:+d}프레임 {lab}")
    elif sys.argv[1] == "verify":
        verify(*sys.argv[2:6])
    elif sys.argv[1] == "stt":
        stt(sys.argv[2], sys.argv[3:])
    elif sys.argv[1] == "test":
        test(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:])
    else:
        sys.exit(__doc__)
