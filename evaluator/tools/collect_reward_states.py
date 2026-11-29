"""ヘッドレスエンジンでランを進め、カード報酬の局面のフレームと事実を集める（サーバー側の変換の確認用）。
戦闘は手元のエンジンの resolve 操作で勝ったことにし、戦闘の外の選択はランダムに選ぶ。
--events を付けると、カード報酬の代わりに、イベント (エンシェントを含む) の選択肢の局面を集める。
--shops を付けると、カード報酬の代わりに、ショップの局面を集める。
--selects を付けると、カード報酬の代わりに、戦闘の外でカードを選ぶ画面の局面を集める。
--potions を付けると、ランの始めにポーションを持たせる。戦闘の外で使えるポーションはランダムな操作がすぐに使ってしまうので、
それを持った局面を集めるときに使う。
使い方: python -I collect_reward_states.py <game-v0.114.0> <出力フォルダ> <ラン数> [--events | --shops | --selects] [--potions]
"""
import json
import random
import struct
import sys
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root / "python"))
from sts2env.env import Sts2Env, EngineError  # noqa: E402
from sts2env.protocol import parse, DecisionKind  # noqa: E402

out_dir, n_runs = Path(sys.argv[2]), int(sys.argv[3])
events = "--events" in sys.argv
shops = "--shops" in sys.argv
selects = "--selects" in sys.argv
give_potions = "--potions" in sys.argv
# Usage が AnyTime のポーション（戦闘の外でも使える）と、戦闘中にだけ使えるポーション
ANYTIME_POTIONS = ["AMBERGRIS", "BLOOD_POTION", "ENTROPIC_BREW", "FOUL_POTION", "FRUIT_JUICE"]
OTHER_POTIONS = ["FIRE_POTION", "BLOCK_POTION", "STRENGTH_POTION"]
out_dir.mkdir(parents=True, exist_ok=True)
FORMAT = {"DEFECT": 19, "REGENT": 20, "SILENT": 23, "FOOL": 27, "IRONCLAD": 28, "NECROBINDER": 28}
rng = random.Random(1)
for f in list(out_dir.glob("*.bin")) + list(out_dir.glob("*.facts.jsonl")):
    f.unlink()
files = {}
n_frames = 0
with Sts2Env() as env:
    def req(r: dict) -> bytes:
        env._proc.send(r)
        buf = env._proc.recv()
        if struct.unpack_from("<i", buf, 0)[0] == -1:
            raise RuntimeError(buf[4:].decode("utf-8", "replace")[:300])
        return buf

    for k in range(n_runs):
        ch = list(FORMAT)[k % len(FORMAT)]
        if ch not in files:
            files[ch] = open(out_dir / f"{ch}.bin", "wb")
        buf = req({"op": "reset", "mode": "run", "character": ch, "ascension": rng.randint(0, 10), "seed": f"R{k}", "obs_format": FORMAT[ch]})
        if give_potions:
            snap = json.loads(json.loads(req({"op": "player"}))["snapshot"])
            # アセンションによってはポーションの枠が減るので、枠の数までにする
            ids = (rng.sample(ANYTIME_POTIONS, 2) + rng.sample(OTHER_POTIONS, 1))[:snap["max_potion_slot_count"]]
            snap["potions"] = [{"id": "POTION." + pid, "slot_index": i} for i, pid in enumerate(ids)]
            buf = req({"op": "set_player", "snapshot": json.dumps(snap)})
        for step in range(3000):
            o = parse(buf)
            if o.decision in (DecisionKind.GAME_OVER, DecisionKind.STUCK):
                break
            if o.decision == DecisionKind.COMBAT:
                hp = int(o.header[8])
                try:
                    buf = req({"op": "resolve", "hp": max(1, hp - rng.randint(0, 8))})
                except EngineError as ex:      # 勝ったことにできない戦闘（何度倒しても終わらないもの）はこのランを打ち切る
                    print("give up:", str(ex)[:80], flush=True)
                    break
                continue
            if o.decision == (DecisionKind.EVENT if events else DecisionKind.SHOP if shops else DecisionKind.CARD_SELECT if selects else DecisionKind.CARD_REWARD):
                facts_path = out_dir / f"{ch}.facts.jsonl"
                tmp = out_dir / "last.facts.jsonl"
                tmp.unlink(missing_ok=True)
                if req({"op": "stats_facts", "path": str(tmp.resolve())}) != buf:
                    raise RuntimeError("stats_facts の後のフレームが変わった")
                line = tmp.read_text(encoding="utf-8")
                # イベントとショップの判断のうち、mod が payload を作るもの (偽の商人を除く) だけを残す
                if not (events or shops or selects) or json.loads(line).get("mod"):
                    with open(facts_path, "a", encoding="utf-8") as f:
                        f.write(line)
                    files[ch].write(struct.pack("<I", len(buf))); files[ch].write(buf)
                    n_frames += 1
            buf = req({"op": "step", "action": rng.randrange(o.num_actions)})
        print(ch, "run", k, "floor", int(o.header[7]), "frames", n_frames, flush=True)
for f in files.values():
    f.close()
print("frames", n_frames)
