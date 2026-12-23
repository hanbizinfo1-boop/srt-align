# -*- coding: utf-8 -*-
r"""컷편집 시퀀스(read_prproj JSON)의 오디오 트랙을 시퀀스 시간축 그대로 이어 붙인 목소리 wav 를 만든다.

자막 SRT 를 편집본 시간축으로 뽑으려면 받아쓰기·강제 정렬에 «시퀀스 초 = wav 초» 인 소리가 있어야 한다.
조각마다 샘플 수 = round(t1·sr) − round(t0·sr) 로 딱 잘라 이어 붙여 조각이 많아도 시각이 밀리지 않는다.
빈칸은 무음, 배속 클립(소스 길이 ≠ 타임라인 길이)은 ffmpeg atempo 로 줄여 넣는다(음높이 유지).

    python seq_audio.py <seq.json> <소스 영상·음성> <출력.wav> [--track A1] [--sr 16000]

소스가 한 파일인 시퀀스용이다. 소스가 여럿이면 프리미어에서 목소리만 wav 로 내보내 쓴다.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf


def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def decode(src, sr, a=None, b=None, tempo=None):
    """소스(또는 그 구간)를 mono float32 로 푼다."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "a.wav"
        cmd = ["ffmpeg", "-v", "error", "-y"]
        if a is not None:
            cmd += ["-ss", f"{a:.6f}", "-to", f"{b:.6f}"]
        cmd += ["-i", str(src), "-vn", "-ac", "1"]
        if tempo:
            cmd += ["-af", f"atempo={tempo:.6f}"]
        cmd += ["-ar", str(sr), "-c:a", "pcm_f32le", str(out)]
        subprocess.run(cmd, check=True)
        x, _ = sf.read(out, dtype="float32")
    return x


def main():
    seq, src, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    track, sr = arg("--track", "A1"), int(arg("--sr", "16000"))
    items = sorted((i for i in json.loads(seq.read_text(encoding="utf-8"))["items"] if i["track"] == track),
                   key=lambda i: i["t0"])
    whole = decode(src, sr)
    S = lambda t: int(round(t * sr))
    total = S(items[-1]["t1"])
    y = np.zeros(total, dtype=np.float32)
    log = []
    for c in items:
        a, n = S(c["t0"]), S(c["t1"]) - S(c["t0"])
        if n <= 0:
            continue
        speed = (c["s1"] - c["s0"]) / (c["t1"] - c["t0"])
        if abs(speed - 1) > 0.01:          # 0.4초 짧은 조각은 반올림으로 0.998·1.003 이 나온다 — 1배
            seg = decode(src, sr, c["s0"], c["s1"], tempo=speed)
            log.append(f"배속 {speed:.3f}배 시퀀스 {c['t0']:.3f}~{c['t1']:.3f} (소스 {c['s0']:.3f}~{c['s1']:.3f})")
        else:
            seg = whole[S(c["s0"]):S(c["s0"]) + n]
        seg = seg[:n]
        y[a:a + len(seg)] = seg
    gaps, t = [], 0.0
    for c in items:
        if c["t0"] - t > 0.02:
            gaps.append(f"빈칸 {t:.3f}~{c['t0']:.3f}")
        t = max(t, c["t1"])
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(out, y, sr, subtype="PCM_16")
    print(f"{out}  {total / sr:.3f}초 · 조각 {len(items)}개")
    for l in log + gaps:
        print(" ", l)


if __name__ == "__main__":
    main()
