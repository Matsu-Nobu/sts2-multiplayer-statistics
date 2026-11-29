# 注意書き

## MIT ライセンスの範囲

[`LICENSE`](LICENSE) の MIT ライセンスは、このプロジェクトが書いたコードとドキュメントに適用する。次の節に挙げるものには適用しない。

## Slay the Spire 2

Slay the Spire 2 は Mega Crit のゲームで、このプロジェクトは Mega Crit とは関係がない。リポジトリには、ゲームのプログラム・画像・音声は入っていない。

次のファイルには、ゲームのデータから取ったカードやレリックの ID・数値・日本語のテキストが入っている。これらのファイルは MIT ライセンスの対象外で、権利は Mega Crit にある。

- `web/public/catalog.ja.json`
- `evaluator/data/` の下のファイル

## AlphaDefect

評価サーバーは、[AlphaDefect](https://github.com/hmty-CHEN/AlphaDefect-Public) (MIT ライセンス、Copyright (c) 2026 Qiyue Chen) のコードと学習済みの重みを使う。ライセンスの全文は [`evaluator/sts2env/LICENSE.AlphaDefect`](evaluator/sts2env/LICENSE.AlphaDefect) にある。

- `evaluator/sts2env/protocol.py` と `evaluator/sts2rl/features.py` は、AlphaDefect の `python/` から写したもの。
- `evaluator/sts2eval/encode.py` は、AlphaDefect のエンジンの観測の符号化を Python に移したもの。
- `evaluator/tools/engine-patch/engine.diff` は、AlphaDefect のエンジンへの変更。
- 評価サーバーが使う ONNX のモデルは、AlphaDefect の重みを変換したもの。リポジトリには入れていない。
