"""collect_reward_states.py の出力から、tests/test_encode.py が読む fixtures を作る。
キャラクターごとに、集めた順に先頭から n 件の局面を、エンジンのフレームと mod と同じコードで作った payload の組にする。
複数のフォルダを渡すと、フォルダの順に足す。
使い方: python -I build_fixtures.py <出力ファイル名の後ろ (frames か ancient.frames)> <件数> <集めたフォルダ>...
"""
import base64
import gzip
import json
import struct
import sys
from pathlib import Path

suffix, n = sys.argv[1], int(sys.argv[2])
out_dir = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
rows: dict[str, list[dict]] = {}
for d in map(Path, sys.argv[3:]):
    for bin_path in sorted(d.glob("*.bin")):
        ch = bin_path.stem
        data = bin_path.read_bytes()
        facts = [json.loads(l) for l in (d / f"{ch}.facts.jsonl").read_text(encoding="utf-8").splitlines()]
        frames, i = [], 0
        while i < len(data):
            size = struct.unpack_from("<I", data, i)[0]
            frames.append(data[i + 4:i + 4 + size]); i += 4 + size
        assert len(frames) == len(facts), f"{bin_path}: フレーム {len(frames)} 件、事実 {len(facts)} 件"
        previous = None
        for frame, fk in zip(frames, facts):
            # 報酬画面から開いていないカード報酬は、mod と同じ形の payload を作れない。
            # 前の局面と payload がまったく同じ局面は、エンジンが前の操作に失敗し、失敗した商品などを候補から外したもので、
            # 実際のゲームでは起きない (ゲームでは失敗した商品も選び直せる) ので除く
            same = fk["mod"] == previous
            previous = fk["mod"]
            if fk["mod"] is not None and not same:
                rows.setdefault(ch, []).append({"floor": fk["floor"], "frame": base64.b64encode(frame).decode(), "mod": fk["mod"]})
for ch, rs in rows.items():
    with gzip.open(out_dir / f"{ch}.{suffix}.jsonl.gz", "wt", encoding="utf-8") as f:
        for r in rs[:n]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(ch, min(n, len(rs)))
