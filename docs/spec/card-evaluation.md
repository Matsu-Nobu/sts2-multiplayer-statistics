# AI の評価

## 概要

カード報酬の画面を開いた時点の状態、イベント (エンシェントを含む) の選択肢を画面に出す時点の状態、ショップで買い物を選ぶ時点の状態、戦闘の外でカードを選ぶ画面を開いた時点の状態を、AlphaDefect (hmty-CHEN/AlphaDefect-Public、MIT ライセンス) の AI で評価する。
AI は、選択肢のそれぞれを選ぶ確率と、その局面の勝ちやすさの値を出す。カード報酬の選択肢は、提示されたカードとスキップなど。イベントの選択肢は、イベントのボタンや、エンシェントが出すレリックなど。ショップの選択肢は、買える商品と店を出ること。カードを選ぶ画面の選択肢は、1 枚目に選ぶカードと、選ばずに済ませること。

評価は評価サーバー (`evaluator/`、Python) が行い、backend (Go) はその結果を保存する。
mod は評価に要る値を `card_reward_offered` (`api.md「card_reward_offered」`) と `event_options_offered` (`api.md「event_options_offered」`)・`shop_offered` (`api.md「shop_offered」`)・`card_select_offered` (`api.md「card_select_offered」`) で送るだけで、評価には関わらない。
画面の表示は `run-overview.md「AI の評価」` にある。

## 評価の流れ

backend は、`POST /sessions/{id}/events` で これらの event のどれかを 1 件でも保存したら、応答を返したあとで評価を始める。
backend はそのセッションのこれらの event をすべて、保存した順に評価サーバーの `POST /evaluate` に送る。
返ってきた結果のうち、まだ保存していない event の結果だけを、`card_reward_offered` なら `card_reward_evaluations` に、`event_options_offered` なら `event_evaluations` に、`shop_offered` なら `shop_evaluations` に、`card_select_offered` なら `card_select_evaluations` に保存する。エンシェントだけを送っていた mod の `ancient_options_offered` も、`event_options_offered` と同じに扱う。

これらの event を送らない mod (それぞれの event を足す前のバージョン) のランと、履歴から取り込んだラン (`POST /imports/run`) には、その event が無い。
backend はこれらのランでは評価サーバーを呼ばず、評価の表に行を作らない。
マルチプレイでは、ホストの mod が全員分の event を送るので、ほかのプレイヤーが mod を入れていなくても評価できる。

評価サーバーへの送信が失敗したら、backend はログに書き、そのセッションの次のこれらの event を受け取ったときに送り直す。
backend は起動したときにも、評価していないこれらの event が残っているセッションを探し、1 つずつ評価し直す。終わったゲームには次の event が届かないので、起動時に評価し直さないと、評価が欠けたまま残る。
評価の失敗は、mod からの event の保存には影響しない。
環境変数 `EVALUATOR_URL` が空なら、backend は評価をしない。

## 評価サーバーの API

評価サーバーは Fly の内部ネットワークにだけ公開する。インターネットからは呼べない。

### `POST /evaluate`

```json
{
  "game_version": "v0.114.0",
  "events": [
    {"id": 120, "event_type": "event_options_offered", "player_id": "76561199204788207", "floor": 1, "payload": { "...": "event_options_offered の payload" }},
    {"id": 123, "event_type": "card_reward_offered", "player_id": "76561199204788207", "floor": 2, "payload": { "...": "card_reward_offered の payload" }}
  ]
}
```

`events` は 1 つのセッションのこれらの event を保存した順に並べたもの。`id` は backend の `events.id`。
`event_type` が無い event は、`card_reward_offered` として評価する。
評価サーバーは、モデルの読み込みを減らすため、event をキャラクターごとにまとめて評価する。同じプレイヤーの event は届いた順のまま評価し、結果は `events` の順に返す。
評価サーバーは、同じプレイヤーの同じ階で先に開いたカード報酬を、後のカード報酬の評価の入力から外す。
AlphaDefect は、開いて取らずに閉じたカード報酬を、同じ報酬画面のほかの判断の入力に含めずに学習しているためである。

応答は、`events` と同じ順に 1 件ずつ結果を返す。

```json
{
  "results": [
    {"id": 120, "status": "ok", "model": "fool_ema_v24181", "value": 1.42, "option_probs": [0.03, 0.95, 0.02]},
    {"id": 123, "status": "ok", "model": "fool_ema_v24181", "value": -0.323,
     "card_probs": [0.0001, 0.9998, 0.0001], "alternative_probs": {"Skip": 0.0000}}
  ]
}
```

| 項目 | 意味 |
|---|---|
| `status` | 下の表のいずれか。`ok` のときだけ `value` と確率がある |
| `model` | 評価に使った重みの名前。`unsupported_version`・`unsupported_character` のときは無い |
| `value` | 局面の勝ちやすさ。大きいほど勝ちやすい。値の範囲はモデルによって違い、-1 から 1 に収まらないことがある。AI の候補が 1 つのときは無い (下の段落) |
| `card_probs` | `card_reward_offered` では payload の `offered` の順に、`card_select_offered` では payload の `options` の順に、各カードを選ぶ確率 |
| `skip_prob` | `card_select_offered` の結果だけにある。選ばずに確定するか閉じる確率。どちらもできない画面では無い |
| `alternative_probs` | `card_reward_offered` の結果だけにある。payload の `alternatives` の各選択肢を選ぶ確率 |
| `option_probs` | `event_options_offered` の結果だけにある。payload の `options` の順に、各選択肢を選ぶ確率。AI の候補に入らない選択肢は `null` |
| `entry_probs` / `leave_prob` | `shop_offered` の結果だけにある。payload の `entries` の順に各商品を買う確率 (買えない商品は `null`) と、店を出る確率 |

イベントの選択肢では、AI は戦闘の外で使えるポーションを使うことも候補に入れて確率を出す。
画面に出すのはイベントの選択肢だけなので、評価サーバーはポーションを使う候補の確率を除き、選択肢の確率の和が 1 になるように割り直して返す。
AI の候補に入らない選択肢は、選べない選択肢 (`is_locked`) と、AlphaDefect のエンジンが候補から除く選択肢 (審判の `DOUBLE_DOWN`。選ぶとランの放棄の確認を出すだけ) である。

ショップでも、AI は買える商品と店を出ることのほかに、ポーションを使う・捨てる候補を入れて確率を出す。評価サーバーはポーションの候補を除き、商品と店を出ることの確率の和が 1 になるように割り直して返す。
買える商品は、売り切れておらず、今のゴールドで買えるものである。ポーションは、枠に空きがあるときだけ買える。

カードを選ぶ画面では、1 枚目を選ぶ時点だけを評価する。鍛える画面は、AlphaDefect のエンジンと同じく、鍛えられるカードがあれば閉じられず 1 枚は選ぶものとして扱う。

AI の候補が 1 つだけのとき (ショップでゴールドが足りず店を出るしかないときなど)、評価サーバーはモデルを通さずに、その候補の確率を 1 にして返し、`value` は返さない。
ONNX に書き出したモデルは、書き出しの道具 (`torch.export`) が大きさ 1 の次元を特別に扱うため、候補が 2 つ以上の観測しか計算できない。

| `status` | いつ |
|---|---|
| `ok` | 評価した |
| `unsupported_version` | 評価サーバーが、そのゲームのバージョンの表を持っていない。セッションの `game_version` が無いときと、前のバージョンの表を流用するバージョンで、そのバージョンでカードが変わったキャラクターのときも含む |
| `unsupported_character` | 評価サーバーが、そのキャラクターのモデルを持っていない |
| `unknown_card` | カード報酬で提示されたカードに、モデルが学習していないカードがある |
| `unknown_relic` | イベントの選択肢でもらえるレリックに、モデルが学習していないレリックがある |
| `invalid_payload` | payload の形が、評価サーバーの知っている形と違う。mod のバージョンが評価サーバーより新しいか古いときに起きる。同じセッションのほかの event は評価する |

### `GET /healthz`

評価サーバーが動いていれば `200 ok` を返す。

## 保存する表

backend はカード報酬の評価を `card_reward_evaluations` に、`card_reward_offered` の event 1 件につき 1 行を保存する。

| 列 | 中身 |
|---|---|
| `event_id` | `events.id` (主キー) |
| `status` | 評価サーバーの `status` |
| `model` | 評価サーバーの `model` |
| `value` | 評価サーバーの `value` |
| `card_probs_json` | 評価サーバーの `card_probs` を JSON にしたもの |
| `alternative_probs_json` | 評価サーバーの `alternative_probs` を JSON にしたもの |
| `evaluated_at` | 保存した時刻 |

backend はイベントの選択肢の評価を `event_evaluations` に、`event_options_offered` (と `ancient_options_offered`) の event 1 件につき 1 行を保存する。
`event_id`・`status`・`model`・`value`・`evaluated_at` は `card_reward_evaluations` と同じで、確率は `option_probs_json` (評価サーバーの `option_probs` を JSON にしたもの) に保存する。

backend はショップの評価を `shop_evaluations` に、`shop_offered` の event 1 件につき 1 行を保存する。
`event_id`・`status`・`model`・`value`・`evaluated_at` は `card_reward_evaluations` と同じで、確率は `entry_probs_json` (評価サーバーの `entry_probs` を JSON にしたもの) と `leave_prob` に保存する。

backend はカードを選ぶ画面の評価を `card_select_evaluations` に、`card_select_offered` の event 1 件につき 1 行を保存する。確率は `card_probs_json` と `skip_prob` に保存する。

## 評価サーバーが持つデータ

評価サーバーは、ゲームのバージョンごとの表を `evaluator/data/<バージョン>/` に、キャラクターごとのモデルを `evaluator/models/` に持つ。
表とモデルの作り方は `evaluator/README.md` にある。

| ファイル | 中身 |
|---|---|
| `data/<バージョン>/vocab.txt`・`aliases.txt`・`no_downside_relics.txt` | AlphaDefect の `engine/catalog/` の写し |
| `data/<バージョン>/tables.json` | カードの記録・ポーション・幕の敵の一覧など、ゲームのデータで決まる値。AlphaDefect のエンジンから書き出す |
| `data/<バージョン>/enchant_effects.json.gz` | エンチャントがカードの記録を変える量 |
| `data/<バージョン>/based_on.json` | 表を持たないバージョンで、流用する前のバージョン (`base`) と、そのバージョンでカードが変わったので評価しないキャラクター (`changed_characters`)。このファイルがあるバージョンには、ほかのファイルを置かない |
| `models/<キャラクター>.onnx` | AlphaDefect の重みを ONNX に変換したもの。リポジトリには入れない |
| `models/manifest.json` | キャラクターごとの、モデルのファイル・重みの名前・学習した語彙の数・観測の形式 |

## 既知の制約

- ディフェクト・リージェント・サイレントのモデルは、学習のあとでゲームに増えたカードとレリックを知らない。そのため、これらを含むカード報酬・ショップ・イベントは `unknown_card` か `unknown_relic` になり、評価しない。
- AlphaDefect の重みは v0.114.0 で学習されていない。v0.114.0 で作り直されたフールのカードは、AI が古い効果のつもりで評価する。
- AlphaDefect は v0.115.0 に対応していないので、評価サーバーは v0.115.0 のランを v0.114.0 の表で評価する。v0.115.0 でカードが変わったフールとネクロバインダーは評価しない。ほかのキャラクターのカード報酬に、フールかネクロバインダーの変わったカードが出たときは、古い効果のまま評価する。
- backend は、評価を保存した event を評価し直さない。表を足したバージョンのランを評価し直すには、`unsupported_version` の評価を消す migration を足す (`backend/internal/store/migrations/018_reevaluate_unsupported_version.sql`)。
