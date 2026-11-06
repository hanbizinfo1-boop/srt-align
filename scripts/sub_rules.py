# -*- coding: utf-8 -*-
r"""자막 규칙 도구 — 잰다 · 나눈다 · 검사한다 (표준 라이브러리만 사용).

    python sub_rules.py measure <자막파일…>                 줄 길이·길이(초)·틈·문장부호 수치
    python sub_rules.py check <자막파일> [--세로]           규칙 검사(ERROR 가 있으면 종료 코드 1)
    python sub_rules.py split <글.txt> <출력.txt> [--세로]  띄어쓰기 된 글 → 자막 한 줄씩(시각 없음)
    python sub_rules.py test <자막파일…>                    사람 줄 나눔을 얼마나 재현하는지(F1)
    python sub_rules.py train <표.json> <자막파일…>         끊는 자리 표 다시 만들기

자막파일 = .srt · prproj 에서 뽑은 edit.json(track C1) · [{t0,t1,text}] json · «번호 분:초 - 분:초 글» 목록(.txt)
줄 시각은 이 도구가 만들지 않는다 — 강제 정렬(srt-align)이 맡는다. 이 도구는 글을 어디서 끊을지만 정한다.
"""
import json
import math
import re
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

TABLE = Path(__file__).resolve().parents[1] / "data/break_table.json"
TAIL = re.compile(r"[?!~,.…'\"]+$")
UNIT = r"(원|개|명|번|만|천|억|%|일|월|년|시간|초|건|배|차|세|대|가지|달)"
ADNOM = {"그", "이", "저", "한", "두", "세", "네", "몇", "어떤", "이런", "그런", "저런", "무슨", "첫", "새", "각", "모든", "약"}
BOUND = {"것", "것은", "것이", "것을", "것도", "거", "거는", "거를", "거예요", "거죠", "겁니다", "수", "줄", "듯", "뿐", "리", "바"}
AUX = {"주세요", "주시면", "주시고", "주시는", "주는", "드립니다", "드릴게요", "드려요", "드리면", "보세요", "봅니다", "봤어요", "놓고", "놓으면", "두고"}
MUST = {"할", "될", "합니다", "해요", "하고", "돼요", "됩니다"}
FILLER = {"자", "아", "어", "음", "네", "즉", "예"}
LONG = dict(target=16.0, weight=0.02, soft=26, hard=30, lam=1.3)
TALL = dict(target=12.0, weight=0.05, soft=18, hard=21, lam=1.3)


def clean(w):
    return TAIL.sub("", w)


def bad_break(a, b):
    """a 다음에서 끊으면 안 되는 자리면 이유를 돌려준다."""
    x, y = clean(a), clean(b)
    if a.endswith((",", "?", "!", ".")):
        return None
    if x in ADNOM:
        return "꾸미는 말 / 받는 말"
    if re.search(r"\d$", x) and re.match(UNIT, y):
        return "수 / 단위"
    if y in BOUND:
        return "앞말 / 의존명사"
    if y in AUX and re.search(r"[아어여워와줘해]$", x):
        return "본용언 / 보조용언"
    if re.search(r"[어아여]야$", x) and y in MUST:
        return "-야 / 할"
    return None


# ── 읽기
def tsec(s):
    h, m, r = s.strip().split(":")
    a, b = r.replace(".", ",").split(",")
    return int(h) * 3600 + int(m) * 60 + int(a) + int(b) / 1000


def read(p):
    p = Path(p)
    raw = p.read_bytes()
    try:
        s = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        s = raw.decode("cp949")
    if p.suffix.lower() == ".json":
        d = json.loads(s)
        if isinstance(d, dict) and "items" in d:
            d = sorted((i for i in d["items"] if i["track"] == "C1"), key=lambda i: i["t0"])
        elif isinstance(d, dict):
            d = d["captions"]
        return [(c["t0"], c["t1"], [(c.get("text") or "").strip()]) for c in d]
    if "-->" in s:
        out = []
        for b in re.split(r"\r?\n\s*\r?\n", s.strip()):
            L = b.splitlines()
            k = next((i for i, l in enumerate(L) if "-->" in l), None)
            if k is not None:
                a, c = L[k].split("-->")
                out.append((tsec(a), tsec(c), [x.strip() for x in L[k + 1:] if x.strip()]))
        return out
    out = []
    for l in s.splitlines():
        m = re.match(r"\d+\s+(\d+):([\d.]+) - (\d+):([\d.]+)\s+(.*)", l.strip())
        if m:
            out.append((int(m[1]) * 60 + float(m[2]), int(m[3]) * 60 + float(m[4]), [m[5].strip()]))
    return out


def stream(paths):
    W, B = [], []
    for p in paths:
        for _, _, t in read(p):
            x = " ".join(t).split()
            if x:
                W += x
                B += [0] * (len(x) - 1) + [1]
    return W, B


# ── 끊는 자리 표
def train(out, paths, alpha=3.0, keep_word=8):
    W, B = stream(paths)
    base = sum(B) / len(B)
    tabs = {"after": defaultdict(lambda: [0, 0]), "before": defaultdict(lambda: [0, 0]), "word": defaultdict(lambda: [0, 0])}
    for i in range(len(W) - 1):
        tabs["after"][clean(W[i])[-2:]][B[i]] += 1
        tabs["before"][clean(W[i + 1])][B[i]] += 1
        tabs["word"][clean(W[i])][B[i]] += 1

    def odds(t, need):
        return {k: round(math.log((v[1] + alpha * base) / (v[0] + alpha * (1 - base))) - math.log(base / (1 - base)), 3)
                for k, v in sorted(t.items()) if sum(v) >= need}

    m = dict(base=round(math.log(base / (1 - base)), 3), after=odds(tabs["after"], 4), before=odds(tabs["before"], keep_word), word=odds(tabs["word"], keep_word))
    Path(out).write_text(json.dumps(m, ensure_ascii=False, indent=0), encoding="utf-8", newline="\n")
    print("표", out, {k: len(v) for k, v in m.items() if k != "base"})


def score(m, a, b):
    s = m["base"] + m["after"].get(clean(a)[-2:], 0) + 0.8 * m["before"].get(clean(b), 0) + 0.5 * m["word"].get(clean(a), 0)
    if a.endswith("?"):
        s += 3
    if a.endswith((".", "!")):
        s += 6
    if a.endswith(","):
        s += 1
    return s


def tidy(line, keep_comma=False):
    """화면 글 다듬기 — 어절 끝 마침표를 빼고, 숫자·단위 띄어쓰기를 맞춘다. 받아쓰기 쉼표는 감탄어 뒤만 남긴다."""
    out = []
    for w in line.split():
        if w.endswith(".") and not w.endswith(".."):
            w = w[:-1]
        if w.endswith(",") and not keep_comma and clean(w) not in FILLER:
            w = w[:-1]
        if w:
            out.append(w)
    s = " ".join(out)
    s = re.sub(r"(\d)(만|천|억)원", r"\1\2 원", s)
    return re.sub(r"(\d) (개|명|번|%|시간|초|건)(?![가-힣])", r"\1\2", s).rstrip(",")


def load_dict(p):
    """용어 사전 — «틀린말=바른말» 은 글을 바꾸고, «인스턴트 양식» 처럼 = 없는 줄은 끊지 않고 묶는다."""
    rep, keep = {}, set()
    for l in Path(p).read_text(encoding="utf-8-sig").splitlines():
        l = l.split("#")[0].strip()
        if "=" in l:
            a, b = l.split("=", 1)
            rep[a.strip()] = b.strip()
        elif l:
            w = l.split()
            keep |= {(clean(x), clean(y)) for x, y in zip(w, w[1:])}
    return rep, keep


def split(W, m, c=LONG, keep=()):
    """말 덩어리 나누기 — 길이 벌점 + 끊는 자리 점수의 합이 가장 좋은 나눔(동적 계획)."""
    n, INF = len(W), 1e18
    L = [0]
    for w in W:
        L.append(L[-1] + len(w) + 1)
    s = [None if bad_break(W[i], W[i + 1]) or (clean(W[i]), clean(W[i + 1])) in keep else score(m, W[i], W[i + 1]) for i in range(n - 1)]
    d, p = [INF] * (n + 1), [0] * (n + 1)
    d[0] = 0
    for j in range(1, n + 1):
        for i in range(max(0, j - 14), j):
            l = L[j] - L[i] - 1
            if l > c["hard"] and j - i > 1:
                continue
            br = 0 if j == n else (1e6 if s[j - 1] is None else -c["lam"] * s[j - 1])
            v = d[i] + c["weight"] * (l - c["target"]) ** 2 + (2.5 if l > c["soft"] else 0) + (1.2 if l < 5 else 0) + br
            if v < d[j]:
                d[j], p[j] = v, i
    b = [0] * n
    j = n
    while j > 0:
        if j < n:
            b[j - 1] = 1
        j = p[j]
    return b


def cap_text(s):
    """줄 끝 마침표·쉼표 하나만 뺀다. 물음표·말줄임표는 그대로."""
    return re.sub(r"(?<!\.)[.,]\s*$", "", s.strip())


def lines_of(W, b):
    out, cur = [], []
    for w, x in zip(W, b):
        cur.append(w)
        if x:
            out.append(cap_text(" ".join(cur)))
            cur = []
    if cur:
        out.append(cap_text(" ".join(cur)))
    return out


# ── 명령
def q(v, p):
    return sorted(v)[min(len(v) - 1, int(len(v) * p))]


def measure(paths):
    for p in paths:
        R = [r for r in read(p) if r[2] and r[2][0]]
        tx = [" ".join(r[2]) for r in R]
        ln = [len(x) for x in tx]
        d = [r[1] - r[0] for r in R]
        g = [R[i + 1][0] - R[i][1] for i in range(len(R) - 1)]
        dots = sum(1 for x in tx if re.search(r"(?<!\.)\.$", x))
        print(f"{Path(p).name}: {len(R)}줄 · 두 줄 {sum(1 for r in R if len(r[2]) > 1)} · 글자 중앙 {st.median(ln)} p90 {q(ln, .9)} p99 {q(ln, .99)} 최대 {max(ln)}"
              f" · 초 중앙 {st.median(d):.2f} p5 {q(d, .05):.2f} p95 {q(d, .95):.2f} · 틈0 {sum(1 for x in g if abs(x) < .04) / max(1, len(g)):.1%}"
              f" · 초당 {sum(ln) / sum(d):.1f}자 · 끝 마침표 {dots} · 쉼표 {sum(x.count(',') for x in tx)} · 물음표 {sum(x.count('?') for x in tx)}")


def check(p, tall=False):
    c = TALL if tall else LONG
    R = read(p)
    E, W = [], []
    for i, (a, b, t) in enumerate(R):
        x = " ".join(t)
        tag = f"{i + 1}번 {a:.2f}초 «{x}»"
        if not x:
            E.append(f"{tag} 빈 자막")
            continue
        if len(t) > 1:
            E.append(f"{tag} 두 줄")
        if len(x) > c["hard"]:
            E.append(f"{tag} {len(x)}자 — 상한 {c['hard']}")
        elif len(x) > c["soft"] + 1:
            W.append(f"{tag} {len(x)}자 — 권장 상한 {c['soft'] + 1}")
        if re.search(r"(?<!\.)\.$", x) or x.endswith(","):
            E.append(f"{tag} 줄 끝 마침표·쉼표")
        if "  " in x:
            E.append(f"{tag} 이중 공백")
        if re.search(r"\d (원|개|명|번|%|일|월|년|시간|초|건)(?![가-힣])", x) or re.search(r"\d(만|천|억)원", x):
            E.append(f"{tag} 숫자·단위 띄어쓰기")
        if b - a < 0.45:
            W.append(f"{tag} {b - a:.2f}초 — 짧음")
        elif b - a > 5.0:
            W.append(f"{tag} {b - a:.2f}초 — 김")
        if i + 1 < len(R):
            a2, _, t2 = R[i + 1]
            y = " ".join(t2)
            if a2 < b - 0.01:
                E.append(f"{tag} 다음 줄과 겹침")
            elif 0.04 < a2 - b < 0.5:
                W.append(f"{tag} 틈 {a2 - b:.2f}초 — 이어 붙이기")
            if y:
                r = bad_break(x.split()[-1], y.split()[0])
                if r:
                    E.append(f"{tag} / «{y}» {r}")
    for s in E:
        print("ERROR", s)
    for s in W:
        print("WARN", s)
    print(f"{len(R)}줄 · ERROR {len(E)} · WARN {len(W)}")
    return 1 if E else 0


def test(paths, m):
    for p in paths:
        W, B = stream([p])
        b = split(W, m)
        tp = sum(1 for x, y in zip(b, B) if x and y)
        pr, rc = tp / sum(b), tp / sum(B)
        print(f"{Path(p).name}: 사람 {sum(B)}줄 · 규칙 {sum(b)}줄 · 맞은 끊김 {pr:.1%} · 찾은 끊김 {rc:.1%} · F1 {2 * pr * rc / (pr + rc):.3f}")


def main():
    a = [x for x in sys.argv[1:] if x != "--세로"]
    tall = "--세로" in sys.argv
    if len(a) < 2:
        sys.exit(__doc__)
    cmd, rest = a[0], a[1:]
    if cmd == "measure":
        measure(rest)
    elif cmd == "check":
        sys.exit(check(rest[0], tall))
    elif cmd == "train":
        train(rest[0], rest[1:])
    else:
        m = json.loads(TABLE.read_text(encoding="utf-8"))
        if cmd == "test":
            test(rest, m)
        elif cmd == "split":
            raw = Path(rest[0]).read_bytes()
            try:
                s = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                s = raw.decode("cp949")
            W = s.split()
            Path(rest[1]).write_text("\n".join(lines_of(W, split(W, m, TALL if tall else LONG))) + "\n", encoding="utf-8", newline="\n")
        else:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
