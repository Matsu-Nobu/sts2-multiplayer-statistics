"""card_reward_offered・event_options_offered (古い mod の ancient_options_offered を含む)・shop_offered のイベントを AlphaDefect のネットワークで評価する。

ゲームのバージョンごとの表は data/<バージョン>/ に、キャラクターごとのモデルは models/ に置く（README.md）。
"""
from __future__ import annotations

import gzip
import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime as ort

from sts2rl.features import Ragged, collate_ragged

from . import from_mod
from . import encode
from .encode import Encoder, Vocab

# 結果の status。ok 以外のときは probs と value を返さない
OK = "ok"
UNSUPPORTED_VERSION = "unsupported_version"      # 表を持っていないゲームのバージョンか、そのバージョンで変わったキャラクター
UNSUPPORTED_CHARACTER = "unsupported_character"  # モデルを持っていないキャラクター
UNKNOWN_CARD = "unknown_card"                    # 選択肢に、モデルが学習していないカードがある
UNKNOWN_RELIC = "unknown_relic"                  # イベントの選択肢に、モデルが学習していないレリックがある
INVALID_PAYLOAD = "invalid_payload"              # payload の形が、評価サーバーの知っている形と違う

log = logging.getLogger("sts2eval")

# 評価する event の種類 (event の event_type)。event_type が無ければカード報酬として扱う
CARD_REWARD_OFFERED = "card_reward_offered"
# イベントの選択肢。ancient_options_offered は、エンシェントだけを送っていた mod が使っていた名前で、payload の形は同じ
EVENT_OPTIONS_OFFERED = {"event_options_offered", "ancient_options_offered"}
SHOP_OFFERED = "shop_offered"
CARD_SELECT_OFFERED = "card_select_offered"


def _character_of(e: dict) -> str:
    """event の payload のキャラクター。payload の形が違って読めなければ空文字 (評価で invalid_payload になる)。"""
    p = e.get("payload")
    return str(p.get("character_id", "")) if isinstance(p, dict) else ""


@dataclass
class VersionData:
    encoder: Encoder
    vocab: Vocab
    no_downside: set[str]
    # 前のバージョンの表を流用するバージョンで、カードが変わったので評価しないキャラクター
    changed_characters: frozenset[str] = frozenset()


@dataclass
class Model:
    name: str
    session: ort.InferenceSession
    inputs: list[str]
    vocab_n: int
    obs_format: int


class Evaluator:
    def __init__(self, data_dir: Path, models_dir: Path):
        self.data_dir = data_dir
        self.models_dir = models_dir
        self.manifest = json.loads((models_dir / "manifest.json").read_text(encoding="utf-8"))
        self.versions: dict[str, VersionData] = {}
        # モデル 1 つで約 150MB のメモリを使うので、最後に使った 1 つだけを持つ
        self.model: Model | None = None
        self.lock = threading.Lock()

    def supported_versions(self) -> list[str]:
        return sorted(d.name for d in self.data_dir.iterdir() if (d / "tables.json").exists() or (d / "based_on.json").exists())

    def evaluate(self, game_version: str, events: list[dict]) -> list[dict]:
        """events は 1 つのランの評価する event を、届いた順に並べたもの。各要素は id・player_id・floor・payload と、event_type を持つ。
        同じプレイヤーの同じ階で先に開いたカード報酬を、後のカード報酬の評価の入力から外すため、ランのイベントをまとめて受け取る。"""
        with self.lock:
            data = self._version(game_version)
            results: list[dict | None] = [None] * len(events)
            opened: dict[tuple[str, int], list[list[str]]] = {}
            # モデルはキャラクターごとに違い、読み込むのに時間がかかる。マルチプレイでは event が全員分交互に並ぶので、
            # キャラクターごとにまとめて評価する。並べ替えは安定なので、同じプレイヤーの event は届いた順のまま評価する
            order = sorted(range(len(events)), key=lambda i: _character_of(events[i]))
            for i in order:
                e = events[i]
                p = e["payload"]
                key = (e["player_id"], e["floor"])
                earlier = opened.setdefault(key, [])
                if data is None or _character_of(e) in data.changed_characters:
                    results[i] = {"id": e["id"], "status": UNSUPPORTED_VERSION}
                    continue
                # mod のバージョンによって payload の形が違うことがある。形の合わない event は、その event だけを結果に記録し、
                # 同じランのほかの event の評価は続ける
                kind = e.get("event_type", CARD_REWARD_OFFERED)
                try:
                    if kind in EVENT_OPTIONS_OFFERED:
                        results[i] = {"id": e["id"], **self._evaluate_event(data, e["floor"], p)}
                    elif kind == SHOP_OFFERED:
                        results[i] = {"id": e["id"], **self._evaluate_shop(data, e["floor"], p)}
                    elif kind == CARD_SELECT_OFFERED:
                        results[i] = {"id": e["id"], **self._evaluate_select(data, e["floor"], p)}
                    elif kind == CARD_REWARD_OFFERED:
                        results[i] = {"id": e["id"], **self._evaluate_one(data, e["floor"], p, list(earlier))}
                        earlier.append(from_mod.offered_ids(p))
                    else:
                        raise ValueError(f"評価できない event_type {kind}")
                except (KeyError, TypeError, ValueError, IndexError):
                    log.exception("invalid %s payload: event %s", kind, e["id"])
                    results[i] = {"id": e["id"], "status": INVALID_PAYLOAD}
            return results

    def _evaluate_one(self, data: VersionData, floor: int, p: dict, opened: list[list[str]]) -> dict:
        entry = self.manifest.get(p["character_id"])
        if entry is None:
            return {"status": UNSUPPORTED_CHARACTER}
        model = self._model(p["character_id"], entry)
        # 語彙に無いカードは 1（<unk>）になる。学習のあとで語彙に足されたカードは、モデルの語彙の数以上の ID になる
        if any(not 2 <= data.vocab.id("CARD." + c["card_id"]) < model.vocab_n for c in p["offered"]):
            return {"status": UNKNOWN_CARD, "model": model.name}
        probs, value = self._run(model, data.encoder.encode(from_mod.facts(p, floor, data.no_downside, opened)), p)
        n = len(p["offered"])
        return {
            "status": OK, "model": model.name, "value": value,
            # 候補は、提示されたカードを payload の offered の順に並べたあとに、alternatives の順に並ぶ（encode.py）
            "card_probs": probs[:n].tolist(),
            "alternative_probs": dict(zip(p["alternatives"], probs[n:].tolist())),
        }

    def _evaluate_event(self, data: VersionData, floor: int, p: dict) -> dict:
        entry = self.manifest.get(p["character_id"])
        if entry is None:
            return {"status": UNSUPPORTED_CHARACTER}
        model = self._model(p["character_id"], entry)
        if any("relic_id" in o and not 2 <= data.vocab.id("RELIC." + o["relic_id"]) < model.vocab_n for o in p["options"]):
            return {"status": UNKNOWN_RELIC, "model": model.name}
        f = from_mod.event_facts(p, floor)
        if not f["options"]:
            raise ValueError("AI の候補に入る選択肢が無い")
        probs, value = self._run(model, data.encoder.encode(f), p)
        # 候補は、AI の候補に入る選択肢を payload の options の順に並べたあとに、ポーションを使う候補が並ぶ（encode.py）。
        # 画面に出すのは選択肢だけなので、選択肢の確率の和が 1 になるように割り直す
        opt = probs[:len(f["options"])]
        opt = opt / opt.sum()
        option_probs: list[float | None] = [None] * len(p["options"])
        for o, x in zip(f["options"], opt.tolist()):
            option_probs[o["index"]] = x
        return {"status": OK, "model": model.name, "value": value, "option_probs": option_probs}

    def _evaluate_shop(self, data: VersionData, floor: int, p: dict) -> dict:
        entry = self.manifest.get(p["character_id"])
        if entry is None:
            return {"status": UNSUPPORTED_CHARACTER}
        model = self._model(p["character_id"], entry)

        def known(key: str) -> bool:
            return 2 <= data.vocab.id(key) < model.vocab_n
        stocked = [e for e in p["entries"] if e["is_stocked"]]
        if any(e["kind"] == "card" and not known("CARD." + e["card"]["card_id"]) for e in stocked):
            return {"status": UNKNOWN_CARD, "model": model.name}
        if any(e["kind"] == "relic" and not known("RELIC." + e["relic"]["relic_id"]) for e in stocked):
            return {"status": UNKNOWN_RELIC, "model": model.name}
        f = from_mod.shop_facts(p, floor)
        obs = data.encoder.encode(f)
        probs, value = self._run(model, obs, p)
        # 候補は、買える商品を品ぞろえの順に並べたあとに、店を出る候補、ポーションを使う・捨てる候補が並ぶ (encode.py)。
        # 画面に出すのは商品と店を出ることだけなので、その確率の和が 1 になるように割り直す
        buys = [i for i, e in enumerate(f["shop"]) if encode.is_shop_candidate(e, f["has_open_potion_slots"])]
        shown = probs[:len(buys) + 1]
        shown = shown / shown.sum()
        entry_probs: list[float | None] = [None] * len(p["entries"])
        for i, x in zip(buys, shown[:-1].tolist()):
            entry_probs[i] = x
        return {"status": OK, "model": model.name, "value": value, "entry_probs": entry_probs, "leave_prob": float(shown[-1])}

    def _evaluate_select(self, data: VersionData, floor: int, p: dict) -> dict:
        entry = self.manifest.get(p["character_id"])
        if entry is None:
            return {"status": UNSUPPORTED_CHARACTER}
        model = self._model(p["character_id"], entry)
        if any(not 2 <= data.vocab.id("CARD." + o["card"]["card_id"]) < model.vocab_n for o in p["options"]):
            return {"status": UNKNOWN_CARD, "model": model.name}
        f = from_mod.select_facts(p, floor)
        probs, value = self._run(model, data.encoder.encode(f), p)
        # 候補は、カードを payload の options の順に並べたあとに、選ばずに確定する候補と閉じる候補が並ぶ (encode.py)。
        # どちらもカードを選ばないので、合わせて skip_prob にする
        n = len(p["options"])
        return {"status": OK, "model": model.name, "value": value,
                "card_probs": probs[:n].tolist(), "skip_prob": float(probs[n:].sum()) if len(probs) > n else None}

    @staticmethod
    def _run(model: "Model", obs, p: dict) -> tuple[np.ndarray, float | None]:
        """観測をネットワークに通し、候補ごとの選ぶ確率と、局面の勝ちやすさの値を返す。
        候補が 1 つなら、ネットワークを通さずに確率 1 を返し、値は None にする。ONNX に書き出すときに、
        torch.export が大きさ 1 の次元を特別に扱うので、書き出したモデルは候補が 2 つ以上の観測しか計算できない。"""
        if int(obs.header[0]) != model.obs_format:
            raise RuntimeError(f"{p['character_id']}: 観測の形式 {int(obs.header[0])} がモデルの形式 {model.obs_format} と違う")
        if len(obs.cand_ints) == 1:
            return np.ones(1), None
        ragged = Ragged.from_obs([obs], np.array([1]))
        ragged.tok_priv[:] = 0
        batch = collate_ragged(ragged)
        logits, value = model.session.run(["logits", "value"], {nm: getattr(batch, nm) for nm in model.inputs})
        lg = logits[0, :len(obs.cand_ints)].astype(np.float64)
        probs = np.exp(lg - lg.max())
        return probs / probs.sum(), float(value[0])

    def _version(self, game_version: str) -> VersionData | None:
        if game_version not in self.versions:
            d = self.data_dir / game_version
            if (d / "based_on.json").exists():
                based_on = json.loads((d / "based_on.json").read_text(encoding="utf-8"))
                base = self._version(based_on["base"])
                if base is None:
                    raise FileNotFoundError(f"{d / 'based_on.json'} の base {based_on['base']} の表が無い")
                self.versions[game_version] = VersionData(base.encoder, base.vocab, base.no_downside,
                                                          frozenset(based_on["changed_characters"]))
                return self.versions[game_version]
            if not (d / "tables.json").exists():
                return None
            tables = json.loads((d / "tables.json").read_text(encoding="utf-8"))
            with gzip.open(d / "enchant_effects.json.gz", "rt", encoding="utf-8") as f:
                tables["enchant_effects"] = json.load(f)
            vocab = Vocab(d)
            no_downside = {s.strip() for s in (d / "no_downside_relics.txt").read_text(encoding="utf-8").splitlines()
                           if s.strip() and not s.startswith("#")}
            self.versions[game_version] = VersionData(Encoder(tables, vocab), vocab, no_downside)
        return self.versions[game_version]

    def _model(self, character: str, entry: dict) -> Model:
        if self.model is None or self.model.name != entry["name"]:
            self.model = None  # 新しいモデルを読む前に古いモデルのメモリを手放す
            path = self.models_dir / entry["file"]
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
            inputs = path.with_suffix(".inputs.txt").read_text(encoding="utf-8").split("\n")
            self.model = Model(entry["name"], session, inputs, entry["vocab_n"], entry["obs_format"])
        return self.model
