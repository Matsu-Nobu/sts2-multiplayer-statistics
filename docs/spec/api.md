# API契約

mod ⇄ バックエンド ⇄ WebUI の HTTP API 仕様。**現在実装されている API のみを記述する**。

実装変更時はまずこのドキュメントを更新し、それから mod / backend / WebUI のコードを揃える。

---

## 認証モデル

| 操作 | 認可 |
|------|------|
| セッション作成 (`POST /sessions`) | 不要 |
| セーブデータの履歴の取り込み (`POST /imports/check`・`POST /imports/run`) | 不要 (回数と中身の上限で守る) |
| 書き込み（events 投稿） | `Authorization: Bearer <write_token>` 必須 |
| 読み取り（GET 系） | 不要（共有URLを知っている人は閲覧可） |

`write_token` はセッション作成時に1回だけ返却される。mod が保持する。共有URLには含めない。

---

## データモデル概観

サーバ側のテーブル構成は3つ（Phase 3.5 で `turns` テーブルを廃止し `events` に統合）:

| テーブル | 内容 | 量／run（目安） |
|---------|------|----------------|
| `sessions` | run単位のメタ（character, ascension, seed, outcome 等） | 1 |
| `players` | プレイヤーマスタ（steam_id, name） | 累積 |
| `events` | run中に発生したすべてのイベント（戦闘内・外いずれも） | 1〜10万 |

**設計方針**:
- すべての出来事を時系列の event 列として記録（戦闘中の damage_dealt も、戦闘外の floor_snapshot も同じテーブル）
- 戦闘内 event は `(combat_index, turn_number, sequence)` で ordering、戦闘外は NULL
- 集計（戦闘単位サマリ・rDPS・カード別統計）は **クライアント側** または専用集計エンドポイントで導出
- 新統計の追加は基本的にスキーマ変更不要、`event_type` を増やすだけ

---

## エンドポイント一覧

| Method | Path | 認証 | 用途 |
|--------|------|------|------|
| `POST` | `/sessions` | — | セッション作成 |
| `POST` | `/sessions/{id}/events` | Bearer | イベント bulk 投稿（戦闘内・外いずれも） |
| `POST` | `/imports/check` | — | セーブデータの履歴にあるランのうち、サーバにまだ無いランを返す |
| `POST` | `/imports/run` | — | セーブデータの履歴にある 1 ランを、セッションと記録をまとめて取り込む |
| `GET`  | `/api/sessions/{id}` | — (非公開のランは記録した人のログインが要る) | セッション全データ取得（WebUI用） |
| `GET`  | `/auth/steam/login?return={path}` | — | Steam のログイン画面へ移る |
| `GET`  | `/auth/steam/callback` | — | Steam から戻る。ログインの cookie を付けて `return` へ移る |
| `POST` | `/auth/logout` | — | ログインの cookie を消す |
| `GET`  | `/api/me` | cookie | ログインしている人 |
| `PATCH`| `/api/me` | cookie | ユーザーページの公開・非公開 |
| `GET`  | `/api/users/{steam_id}` | — / cookie | ユーザーページ (参加したランの一覧) |
| `GET`  | `/api/users/{steam_id}/stats` | — / cookie | プレイヤーの統計の、1 キャラクター分の集計 |
| `GET`  | `/api/sessions/{id}/me` | cookie | ログインしている人とそのランの関係 (参加者か・記録した人か・公開か・ページに載せるか) |
| `PATCH`| `/api/sessions/{id}` | cookie (記録した人) | ランの公開・非公開 |
| `PATCH`| `/api/sessions/{id}/listing` | cookie (参加者) | ランを自分のユーザーページに載せるか |
| `DELETE`| `/api/sessions/{id}` | cookie (記録した人) | ランを削除する |
| `GET`  | `/`・`/settings`・`/s/{id}`・`/u/{steam_id}`・`/u/{steam_id}/stats` 以下 | — | SPA HTML 配信 (画面は web が URL で決める) |
| `GET`  | `/assets/*` | — | Vite ビルド成果物 |
| `GET`  | `/catalog.{lang}.json` | — | STS2 カード/レリック/ポーション/エンチャント definitions（静的） |
| `GET`  | `/favicon.ico` | — | ファビコン |
| `GET`  | `/healthz` | — | ヘルスチェック |

---

## `POST /sessions`

セッションを作成し、書き込みトークンと共有URLを返す。run 開始メタデータも同時に渡せる。

**Request**
```json
{
  "host_name":     "Nobuhiro",          // optional
  "host_steam_id": "76561199204788207", // optional（mod が起動時に解決可能）
  "character_id":  "IRONCLAD",          // optional（後で run_start イベントで送ってもよい）
  "ascension":     5,                    // optional
  "seed":          "1234567890",         // optional
  "game_version":  "v0.113.1"            // optional（ゲームのフォルダの release_info.json の version）
}
```

**Response 201**
```json
{
  "session_id":  "550e8400-e29b-41d4-a716-446655440000",
  "write_token": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "share_url":   "https://<host>/s/550e8400-e29b-41d4-a716-446655440000"
}
```

### 同じランの見分け方

サーバは、次のすべてに当てはまるセッションを、送られてきたランと同じランとみなす。当てはまるセッションが複数あれば、`created_at` が最も早いものを使う。

- `seed` が同じ。
- 参加者 (`session_players`) に、送られてきたランのプレイヤーが 1 人以上いる。
- `created_at` が、送られてきたランの `started_at` の 1 時間前より後。mod は、ランの最初の部屋に入ったときにセッションを作るので、ライブで記録したセッションの `created_at` は、ランを始めた日時の少し後になる。同じシードで後から始め直したランのセッションは、この条件で別のランになる。

---

## `POST /imports/check`

mod がセーブデータの履歴を送る前に呼ぶ。送る候補のランの一覧を受け取り、サーバにまだ無いランの番号を返す。

**Request** (`runs` は 1000 件まで)
```json
{
  "runs": [
    { "seed": "80BWT97ATAT2", "started_at": "2026-06-03T12:14:00Z",
      "player_ids": ["76561199204788207"], "outcome": "death", "final_floor": 33 }
  ]
}
```

**Response 200**
```json
{ "missing": [0, 2] }
```

- `missing` は、同じランのセッション (「同じランの見分け方」) が無いランの、`runs` の中の番号 (0 始まり)。
- 同じランのセッションがあり、そのセッションの結果 (`outcome`) が空なら、サーバはそのセッションの結果と到達階を、送られてきた `outcome` と `final_floor` で埋め、ゲームの集計を作り直す。メニューから放棄して進行中のまま残ったセッションは、これで放棄になる。

---

## `POST /imports/run`

セーブデータの履歴にある 1 ランを取り込む。サーバは、セッション・参加者・記録・結果を 1 つのトランザクションで書き込むので、途中で通信が切れても中途半端なランは残らない。

**Request** (本文は 512KB まで)
```json
{
  "session": {
    "host_name": "kyomu_wo_hakai", "host_steam_id": "76561199204788207", "character_id": "SILENT",
    "ascension": 10, "seed": "80BWT97ATAT2", "game_version": "v0.105.1",
    "started_at": "2026-06-03T12:14:00Z",
    "player_ids": ["76561199204788207"]
  },
  "events": [ /* POST /sessions/{id}/events の各要素と同じ形 */ ]
}
```

- `started_at` はランを始めた日時 (履歴の `start_time`)。サーバはセッションの `created_at` にこの日時を入れ、`source` を `history` にする。
- 同じランのセッション (「同じランの見分け方」) が既にあれば、サーバは何も書かず、`409` と `{"session_id": "<既にあるセッション>"}` を返す。書き込んだら `201` と `{"session_id": "<作ったセッション>"}` を返す。
- 偽のランでディスクを埋められないよう、サーバは次のどれかに当てはまる本文を `400` で断り、何も書かない。
  - `seed`・`started_at` が無い。`player_ids` が 0 人か 5 人以上。
  - `events` に `run_start`・`floor_snapshot`・`run_end` 以外がある。`run_start` の `player_id` が `player_ids` に無い。
  - `floor_snapshot` が 101 件以上。
  - 最後の記録が、結果 (`outcome`) が `victory` か `death` の `run_end` でない。
- 回数の上限は、IP あたり 1 分 120 件、1 時間 1000 件。

---

## `POST /sessions/{id}/events` `[Auth]`

run 中に発生したイベントを **bulk 投稿** する。戦闘内（`card_played`, `damage_dealt`, ...）も戦闘外（`run_start`, `combat_start`, `floor_snapshot`, ...）も同じエンドポイント・同じ shape で送る。

**Headers**
```
Authorization: Bearer <write_token>
Content-Type: application/json
```

**Body**
```json
[
  {
    "event_uuid":   "0190f8c1-a1a1-7c4a-9d1d-aaaaaaaaaaaa",
    "event_type":   "run_start",
    "occurred_at":  "2026-05-05T00:00:00Z",
    "player_id":    "76561199204788207",
    "floor":        0,
    "payload":      { "character_id": "IRONCLAD", "ascension": 5, "seed": "..." }
  },
  {
    "event_uuid":   "0190f8c1-b2b2-7c4a-9d1d-bbbbbbbbbbbb",
    "event_type":   "combat_start",
    "occurred_at":  "2026-05-05T00:00:30Z",
    "floor":        1,
    "combat_index": 1,
    "payload":      { "encounter_id": "CULTIST", "encounter_name": "...", "room_type": "Monster" }
  },
  {
    "event_uuid":   "0190f8c1-c3c3-7c4a-9d1d-cccccccccccc",
    "event_type":   "card_played",
    "occurred_at":  "2026-05-05T00:00:40Z",
    "player_id":    "76561199204788207",
    "floor":        1,
    "combat_index": 1,
    "turn_number":  1,
    "sequence":     0,
    "payload":      { "card_id": "BASH", "card_name": "バッシュ", "card_type": "Attack" }
  },
  {
    "event_uuid":   "0190f8c1-d4d4-7c4a-9d1d-dddddddddddd",
    "event_type":   "damage_dealt",
    "occurred_at":  "2026-05-05T00:00:40Z",
    "player_id":    "76561199204788207",
    "floor":        1,
    "combat_index": 1,
    "turn_number":  1,
    "sequence":     1,
    "payload": {
      "amount":             18,
      "target_creature_id": "monster:1",
      "source_card_id":     "BASH",
      "active_on_target":   [{"power_id":"VULNERABLE_POWER","stacks":2,"applier":"76561...B"}],
      "active_on_dealer":   []
    }
  }
]
```

### フィールド定義

#### トップレベル（共通）

| フィールド | 型 | 必須 | 説明 |
|-----------|----|------|------|
| `event_uuid` | string (UUID v4) | ✓ | mod 側で生成、UNIQUE で重複弾く |
| `event_type` | string | ✓ | 後述の event_type 一覧 |
| `occurred_at` | ISO8601 | ✓ | mod ローカル時刻 |
| `player_id` | string | — | イベント主体（システム由来なら省略 or NULL） |
| `floor` | int | — | 発生階層 |
| `combat_index` | int | — | 戦闘番号（戦闘内 event のみ。1始まり） |
| `turn_number` | int | — | ターン番号（戦闘内 event のみ。1始まり） |
| `sequence` | int | — | 同一ターン内の発生順序（0始まり） |
| `payload` | object | ✓ | event_type 別の固有データ |

戦闘内 event は `combat_index` / `turn_number` / `sequence` をすべて set。戦闘外 event はそれらが NULL。

### event_type カタログ

`player_id` は全 event で **正規化済み** (シングルプレイ・LAN ホストの `NetId=1` はローカルの Steam ID に置換)。
プレイヤーに属さない event (`combat_start` / `combat_end` / `floor_snapshot` 等) だけ空。

#### run / 階 / combat ライフサイクル

| event_type | payload | player_id | context |
|-----------|---------|-----------|---------|
| `run_start` | `character_id`, `character_name` (表示名), `ascension`, `seed`, `game_mode`, `player_name` (空ならサーバはプレイヤー名を書き換えない), `hp`, `max_hp`, `gold` (ラン開始時点) | 各プレイヤー (人数分送る) | floor のみ |
| `floor_snapshot` | 「floor_snapshot」 | 空 | floor のみ |
| `card_reward_offered` | 「card_reward_offered」 | 報酬を選ぶプレイヤー | floor のみ |
| `event_options_offered` | 「event_options_offered」 | イベントの選択肢を選ぶプレイヤー | floor のみ |
| `shop_offered` | 「shop_offered」 | 買い物をするプレイヤー | floor のみ |
| `card_select_offered` | 「card_select_offered」 | カードを選ぶプレイヤー | floor のみ |
| `item_purchased` | `item_kind`, `card_id?`, `card_name?`, `card_rarity?`, `is_upgraded?`, `relic_id?`, `relic_name?`, `potion_id?`, `potion_name?`, `gold_spent` | 購入者 | floor のみ |
| `run_end` | `outcome` (`victory`/`death`/`abandoned`), `final_floor`, `final_hp` (`{ player_id: hp }`), `badges` (`{ player_id: [{ id, name, description, rarity }] }`) | 空 | floor のみ |
| `combat_start` | `combat_index`, `encounter_id`, `encounter_name`, `room_type` (`Monster`/`Elite`/`Boss`) | 空 | floor + combat_index |
| `combat_end` | `combat_index`, `victory` (bool) | 空 | floor + combat_index |

- `combat_index` = 戦闘の階番号。中断→再開で同じ `combat_index` の `combat_start` が再び来たら、
  それより前の同じ `combat_index` の event は無効 (web が捨てる)。
- `run_end` はラン 1 回につき 1 件。`final_hp` は勝利・放棄ではラン終了処理 (全員を倒す) の直前の HP、全滅では 0。
- `badges`: ゲームオーバー画面のバッジ。ゲームと同じ判定 (`ScoreUtility.GetBadges(run, playerId, won)`) をラン終了時に行う。`rarity` は `Bronze` / `Silver` / `Gold`。

#### floor_snapshot

ゲーム自身の階ごとの記録 (`MapPointHistoryEntry`) の写し。同じ `floor` の snapshot は何度でも届く。
**web は階ごとに最後に受け取ったものだけを使う。** そのため `GET /api/sessions/{id}` は、同じ `floor` の snapshot のうち、`occurred_at`・`sequence`・保存した順の順で最後のものだけを返す。
サーバーも、同じセッションの同じ `floor` の snapshot は、この順で最後のもの 1 件だけを保存する。新しい snapshot を保存したとき、それより前になる snapshot を消す。届いた snapshot が既に保存されているものより前になるときは、届いた方を消す。

```json
{
  "floor": 2, "act_index": 0, "is_final": true,
  "rooms": [{ "room_type": "Monster", "model_id": "CORPSE_SLUGS_WEAK", "model_name": "屍ナメクジ",
              "monster_ids": ["CORPSE_SLUG", "CORPSE_SLUG"], "turns_taken": 6 }],
  "players": [{
    "player_id": "76561199204788207",
    "hp":   { "current": 44, "max": 70, "damage_taken": 12, "healed": 0, "max_gained": 0, "max_lost": 0 },
    "gold": { "current": 113, "gained": 14, "spent": 0, "lost": 0, "stolen": 0 },
    "cards_gained":      [card],
    "cards_removed":     [card],
    "cards_transformed": [{ "from": card, "to": card }],
    "cards_upgraded":    [card],
    "cards_downgraded":  [card],
    "cards_enchanted":   [{ "card": card, "enchantment_id": "...", "enchantment_name": "..." }],
    "card_choices":      [{ "card": card, "was_picked": true }],
    "relic_choices":     [{ "id": "BOOMING_CONCH", "name": "轟音のほら貝", "rarity": "Ancient", "was_picked": true }],
    "potion_choices":    [{ "id": "ENERGY_POTION", "name": "エナジーポーション", "was_picked": true }],
    "potions_used":      [model], "potions_discarded": [model], "relics_removed": [model],
    "event_choices":     ["轟音のほら貝"],
    "ancient_choices":   [{ "title": "轟音のほら貝", "was_chosen": true }],
    "rest_site_choices": ["SMITH"],
    "bought":            { "relics": [model], "potions": [model], "colorless": [model] },
    "completed_quests":  [model],
    "deck":    [card],                  // その時点のデッキ (Player.Deck)
    "relics":  [{ "id", "name", "rarity" }],
    "potions": [model]
  }]
}
```

- `card` = `{ "id", "name", "rarity", "type", "upgrade_level", "enchantment_id"? }`、`model` = `{ "id", "name" }`。
  名前・レアリティは mod が送信時に `ModelDb` から引く (ゲーム側の記録は ID のみ)。
- `relic_choices` / `potion_choices` の `was_picked: true` が入手、`false` が報酬のスキップ。
- `card_choices` は階ごとに 1 本のリスト (報酬ごとの区切りは無い)。ショップの階では買わなかった商品カードが入る。
- `is_final`: その階を出て確定したもの (`true`) か、ライブ表示用に途中で送ったもの (`false`) か。

#### card_reward_offered

カード報酬の画面を開いた時点の、そのプレイヤーの状態の写し。評価サーバーは、この記録から AI の評価の入力を作る (`card-evaluation.md`)。
mod はゲームが持っている値を読んで送るだけで、計算はしない。値の無い項目は省く (配列の中の `null` は残す)。評価に要る値の意味は、AlphaDefect の観測の符号化 (`Observation.cs`) に合わせてある。

カード報酬の画面を開くたびに 1 件送る。同じカード報酬を開き直したときも、もう 1 件送る。画面の中でカードを引き直したときも、引き直したカードで 1 件送る。
`player_id` は報酬を選ぶプレイヤー、`floor` は今の階。マルチプレイでは、ホストの PC が全員分を送る。

`GET /api/sessions/{id}` は、この event を返さない。web は使わず、1 件が数 KB あるためである。

```json
{
  "character_id": "DEFECT", "ascension": 5,
  "act_index": 0, "act_id": "OVERGROWTH", "boss_ids": ["CEREMONIAL_BEAST_BOSS", null],
  "room_type": "Monster",
  "hp": 61, "max_hp": 77, "gold": 99,
  "unknown_room_odds": { "monster": 0.1, "treasure": 0.02, "shop": 0.03 },
  "potion_reward_odds": 0.4,
  "potion_slots": 3,
  "potions": [{ "potion_id": "FIRE_POTION", "slot": 0, "usable": false }],
  "card_shop_removals_used": 0,
  "deck":   [reward_card],
  "relics": [reward_relic],
  "rooms_this_act": [{ "room_type": "Monster", "model_id": "SLIMES_WEAK" }],
  "offered": [reward_card],
  "alternatives": ["Skip"],
  "rewards": [{ "type": "GoldReward", "taken": false, "linked": false, "is_this": false, "amount": 15 },
              { "type": "CardReward", "taken": false, "linked": false, "is_this": true, "cards": [reward_card] }]
}
```

| フィールド | 中身 |
|---|---|
| `act_id` / `boss_ids` | 今の幕と、その幕のボスの遭遇 (2 体目がいなければ `null`) |
| `room_type` | 今の部屋の種類 (`Monster` / `Elite` / `Boss` / `Event` など) |
| `unknown_room_odds` | ハテナの部屋が、普通戦・宝箱・商店になる今の確率 |
| `potion_reward_odds` | 戦闘の報酬にポーションが出る今の確率 |
| `potions` | 持っているポーションと、そのポーションの枠の位置 (`slot`)。`usable` は、戦闘の外で今すぐ使えるか (ゲームの `Usage` が `AnyTime` で、ゲームが使わせる状態か) |
| `card_shop_removals_used` | 商店でカードを削除した回数 |
| `rooms_this_act` | 今の幕でこれまでに入った部屋 (今の部屋を含む)。`model_id` は遭遇かイベントで、無ければ省く |
| `offered` | このカード報酬のカード (画面の並び順) |
| `alternatives` | カードを取らない選択肢の ID (`Skip`・`REROLL`・`SACRIFICE`。ゲームの `CardRewardAlternative.OptionId`) |
| `rewards` | 同じ報酬画面の報酬すべて (画面の並び順)。`taken` は受け取り済みか、`linked` はほかの報酬と組になっていてどれか 1 つしか取れない報酬か、`is_this` はこのカード報酬か。`type` ごとに `amount` (ゴールド)、`potion_id`、`relic` (`reward_relic`)、`cards` (`reward_card` の配列) を持つ |

`reward_card` は次の形。カードの値はイベントやエンチャントで変わるので、デッキの記録の `card` とは別に、今の値をすべて送る。

```json
{ "card_id": "DOWSING", "upgrade_level": 0, "cost": 1, "star_cost": -1,
  "keywords": ["Unplayable"], "vars": { "Rooms": 2 },
  "enchantment": { "id": "GLAM", "amount": 1, "status": "Normal" } }
```

| フィールド | 中身 |
|---|---|
| `cost` | エネルギーのコスト。X コストなら省く |
| `star_cost` | 星のコスト。無ければ -1 |
| `keywords` | カードに付いているキーワード (`Exhaust` / `Ethereal` / `Innate` / `Unplayable` / `Retain` / `Sly` / `Eternal`) |
| `vars` | カードの数値の名前と値 (ダメージ・ブロック・入った部屋の数など) |
| `enchantment` / `affliction` | エンチャントと苦痛 (`{ "id", "amount" }`)。無ければ省く。エンチャントの `status` は `Normal` か `Disabled` |
| `tinker` | マッドサイエンスの型と追加効果 (`{ "type": "Attack", "rider": "Violence" }`)。ほかのカードでは省く |

`reward_relic` は `{ "relic_id", "counter", "show_counter", "used_up", "wax", "melted", "status", "max_hp" }`。
`counter` は画面のカウンターの値、`status` は `Normal` / `Active` / `Disabled`、`max_hp` はワッピーの最大 HP (ほかのレリックでは省く)。

#### event_options_offered

イベント (ネオーや各幕の始めのエンシェントを含む) が選択肢を画面に出す時点の、そのプレイヤーの状態の写し。評価サーバーは、この記録から AI の評価の入力を作る (`card-evaluation.md`)。
`card_reward_offered` と同じく、mod はゲームが持っている値を読んで送るだけで、値の無い項目は省く。

選べる選択肢 (選べないものと、先へ進むだけのものを除く) が 2 つ以上あるページを出すたびに 1 件送る。セーブから再開して同じイベントの部屋に戻ったときも、もう 1 件送る。
エンシェントだけを送っていた mod は、同じ形の payload を `ancient_options_offered` という名前で送っていた。backend と評価サーバーは、この名前も `event_options_offered` と同じに扱う。
`player_id` は選択肢を選ぶプレイヤー、`floor` は今の階。マルチプレイでは、ホストの PC が全員分を送る。

`GET /api/sessions/{id}` は、この event を返さない。web は使わず、1 件が数 KB あるためである。

payload は、`card_reward_offered` の `character_id` から `rooms_this_act` までと同じ項目に、次の項目を足したもの。

```json
{
  "character_id": "DEFECT", "...": "card_reward_offered と同じ",
  "event_id": "NEOW",
  "is_ancient": true,
  "event_vars": [],
  "options": [
    { "text_key": "NEOW.pages.INITIAL.options.LEAFY_POULTICE", "title": "葉っぱの湿布", "is_locked": false, "is_proceed": false,
      "relic_id": "LEAFY_POULTICE", "description_vars": [{ "name": "MaxHp", "value": 12 }, { "name": "IsMultiplayer", "value": 0 }] },
    { "text_key": "TANX.pages.INITIAL.options.CLAWS", "is_locked": false, "is_proceed": false,
      "relic_id": "CLAWS", "description_vars": [{ "name": "Cards", "value": 6 }],
      "hover_card": { "card_id": "MAUL", "upgrade_level": 0, "...": "reward_card" } }
  ]
}
```

| フィールド | 中身 |
|---|---|
| `event_id` | イベントの ID (`NEOW`・`TRIAL` など) |
| `is_ancient` | エンシェントか |
| `event_vars` | イベント全体の変数の名前と値 (ゲームの `EventModel.DynamicVars`、定義の順) |
| `options` | 画面に出す選択肢 (画面の並び順) |
| `options[].text_key` | 選択肢の文字列のキー (ゲームの `EventOption.TextKey`) |
| `options[].title` | 選択肢のボタンの名前 (色などのタグを除いたもの) |
| `options[].is_locked` / `is_proceed` | 選べない選択肢か、先へ進むだけの選択肢か |
| `options[].relic_id` | 選択肢でもらえるレリック。無ければ省く |
| `options[].description_vars` | 選択肢の説明文の変数のうち、数値として出るものの名前と値 (定義の順、真偽値は 1 か 0) |
| `options[].hover_card` / `hover_relic` / `hover_potion_id` | 選択肢にマウスを載せると出る説明のうち、最初のカード (`reward_card`)・レリック (`reward_relic`。選択肢でもらえるレリックは除く)・ポーション。どれも無ければ省く |
| `options[].hover_deck_index` | 説明のカードがデッキのカードそのもの (失うカードなど) なら、`deck` の中の位置 |
| `options[].hover_same_as_option` | 説明に出すものが、前の選択肢の説明と同じもの (同じオブジェクト) なら、その選択肢の `options` の中の位置 |
| `options[].hover_relic_ids` | 説明に出るレリックの ID すべて (重複を除いた並び)。レリック交換では 2 つ目が受け取るレリック |
| `options[].future_potion` | 「ポーションの未来？」の選択肢で、ポーションが変わるカードの種類と稀少度 (`{ "card_type": "Attack", "rarity": "Rare" }`) |
| `conveyor_grabs` | エンドレスコンベアで、これまでに料理を取った回数。ほかのイベントでは省く |
| `bridge_pool_deck_indices` | 滑る橋で「耐える」を選んだら次に失う可能性のあるカードの、`deck` の中の位置。ほかのイベントでは省く |

#### shop_offered

ショップで買い物を選ぶ時点の、そのプレイヤーの状態と品ぞろえの写し。評価サーバーは、この記録から AI の評価の入力を作る (`card-evaluation.md`)。
`card_reward_offered` と同じく、mod はゲームが持っている値を読んで送るだけで、値の無い項目は省く。

ショップに入ったときに全員分を 1 件ずつ送り、買い物が終わるたびに、買ったプレイヤーの分をもう 1 件送る。偽の商人のイベントでは送らない。
`player_id` は買い物をするプレイヤー、`floor` は今の階。マルチプレイでは、ホストの PC が全員分を送る。

`GET /api/sessions/{id}` は、この event を返さない。web は使わず、1 件が数 KB あるためである。

payload は、`card_reward_offered` の `character_id` から `rooms_this_act` までと同じ項目に、次の項目を足したもの。

```json
{
  "character_id": "FOOL", "...": "card_reward_offered と同じ",
  "entries": [
    { "kind": "card", "cost": 75, "is_stocked": true, "enough_gold": true, "card": { "card_id": "TWIN_SHOT", "...": "reward_card" } },
    { "kind": "relic", "cost": 150, "is_stocked": true, "enough_gold": false, "relic": { "relic_id": "MEMBERSHIP_CARD", "...": "reward_relic" } },
    { "kind": "potion", "cost": 50, "is_stocked": true, "enough_gold": true, "potion_id": "FIRE_POTION" },
    { "kind": "card_removal", "cost": 75, "is_stocked": true, "enough_gold": true }
  ],
  "card_removal_allowed": true,
  "has_open_potion_slots": true,
  "can_remove_potions": true
}
```

| フィールド | 中身 |
|---|---|
| `entries` | 品ぞろえ (ゲームの `MerchantInventory.AllEntries` の順。カード・レリック・ポーション・カードの削除)。`kind` は `card` / `relic` / `potion` / `card_removal` |
| `entries[].cost` / `is_stocked` / `enough_gold` | 値段 (割引の後)、売り切れていないか、今のゴールドで買えるか |
| `card_removal_allowed` | カードの削除を許すか。レリックなどで禁じられていれば、ゲームは店に入った時点で削除を使用済みにする |
| `has_open_potion_slots` | ポーションの枠に空きがあるか。空きが無ければ、ポーションは買えない |
| `can_remove_potions` | ポーションを捨てられるか |

#### card_select_offered

戦闘の外でカードを選ぶ画面 (休憩所で鍛える、店でカードを削除する、イベントでカードを変化させるなど) を開いた時点の、そのプレイヤーの状態と選択肢の写し。評価サーバーは、この記録から AI の評価の入力を作る (`card-evaluation.md`)。
画面を開くたびに 1 件送る。選ぶものが無いときと、全部を選ぶしかないときは送らない。画面は自分の分しか開かないので、マルチプレイではホストのプレイヤーの分だけを送る。

`GET /api/sessions/{id}` は、この event を返さない。payload は、`card_reward_offered` の `character_id` から `rooms_this_act` までと同じ項目に、次の項目を足したもの。

| フィールド | 中身 |
|---|---|
| `options` | 選択肢のカード (画面の並び順)。`card` は `reward_card`、`deck_index` はデッキのカードなら `deck` の中の位置、`upgraded` は鍛える画面で見せる鍛えたあとのカード |
| `min_select` / `max_select` | 選ぶ枚数の下限と上限 |
| `cancelable` | 閉じて選ばずに済ませられるか |
| `method` | 画面を開いたゲームの `CardSelectCmd` のメソッド名 (`FromDeckForUpgrade` など) |
| `prompt_table` / `prompt_key` | 画面の説明文の表とキー (`card_selection` の `TO_UPGRADE` など) |
| `source_id` / `enchantment_id` | 画面を開かせたカードやレリック、付けるエンチャント。無ければ省く |

#### 戦闘内（turn-scoped）

すべて `combat_index` / `turn_number` / `sequence` を持つ。戦闘中 (`CombatManager.IsInProgress`) だけ送る。

| event_type | payload | player_id |
|-----------|---------|-----------|
| `card_played` | `card_id`, `card_name`, `card_type`, `target_creature_id?` | 使用者 |
| `card_drawn` | `card_id`, `card_name?`, `from_hand_draw?` | ドローした人 |
| `damage_dealt` | `amount` (敵HPに通った分), `total_damage` (ブロック込み), `blocked_damage`, `overkill_damage`, `was_target_killed`, `is_doom_kill`, `source_appliers?`, `target_creature_id`, `source_card_id?`, `source_card_name?`, `source_card_type?`, `source_kind`, `active_on_target[]`, `active_on_dealer[]`, `modifications[]` | 与えた人 (ペットは持ち主。攻撃者が空なら出どころパワーの付与者) |
| `damage_received` | `amount` (自HPに受けた分), `total_damage`, `blocked_damage` (=有効ブロック), `source_creature_id`, `source_card_id?`, `active_on_target[]`, `active_on_dealer[]`, `modifications`, `block_sources[]` | 受けた人 (**致死の一撃を含む**) |
| `block_gained` | `amount`, `source_card_id?`, `source_card_name?`, `source_card_type?`, `source_kind`, `from_player?` | 受けた人 |
| `power_changed` | `power_id`, `power_name?`, `delta`, `target_creature_id?`, `target_player_id?`, `source_card_id?` | 付与者 |
| `energy_spent` | `amount`, `source_card_id?` | 使った人 |
| `potion_used` | `potion_id`, `target_creature_id?` | 使った人 |

`damage_dealt` / `damage_received` はどちらも `Hook.AfterDamageGiven` の 1 か所から作る (受けた側が敵なら前者、プレイヤーなら後者)。

#### 出どころ (`source_card_id` にカードが無いとき)

カード以外 (パワー・レリック・オーブ・エンチャント) が起こしたダメージ・ブロックは、その **モデルの ID** が
`source_card_id` に入る (例: `POISON_POWER`, `DOOM_POWER`, `THORNS_POWER`, `LIGHTNING_ORB`, `BURNING_BLOOD`)。
`source_card_type` にはモデルの種類 (`Power` / `Relic` / `Orb` / `Enchantment` / `Potion`)、`source_card_name` には表示名が入る。
カードかどうかは `source_kind` (`card` / `power` / `relic` / `orb` / `enchantment` / `potion` / `unknown`) で判定する
(`source_card_type` の `Power` はカードの種類「パワー」と同じ文字列なので判定に使わない)。`damage_dealt` / `block_gained` に付く。
mod が起動時に対象メソッドを自動で列挙して追跡する (spec data-sources.md「カードの無いダメージ」)。

#### `modifications` (damage_dealt / damage_received。貢献スコア用、spec combat-stats.md「貢献スコア」)

ゲームの補正計算で値を変えたモデルを、計算順に 1 つずつ並べたもの。

```json
{
  "base": 6,                 // 補正前のダメージ (カードの基礎値)
  "final": 13.5,             // ダメージ補正後 (ブロック前・HP 上限前)
  "steps": [
    { "phase": "additive",       "model_id": "STRENGTH_POWER",   "model_name": "筋力", "kind": "power", "value": 3,
      "appliers": [{ "player_id": "765...A", "stacks": 3 }] },
    { "phase": "multiplicative", "model_id": "VULNERABLE_POWER", "model_name": "弱体", "kind": "power", "value": 1.5,
      "appliers": [{ "player_id": "765...B", "stacks": 2 }] },
    { "phase": "multiplicative", "model_id": "PEN_NIB",          "model_name": "ペン先", "kind": "relic", "value": 2, "owner": "765...A" }
  ]
}
```

- `phase`: `enchant` / `additive` (value = 増減量) / `multiplicative` (value = 倍率) / `cap` (value = 上限で下がった量、負) /
  `hp_lost` (ブロック後の HP 減少補正。value = 変化量。damage_received のみ)
- `appliers`: パワーの付与者ごとのスタック数 (全パワー)。`owner`: レリック・エンチャント等の持ち主
- 補正計算を通らないダメージ (破滅による撃破等) は `modifications` が無い (null)

#### `block_sources` (damage_received)

`[{ "player_id", "amount" }]`: このヒットで防いだブロック量を、ブロックを付けた人ごとに分けたもの (残っているブロックの比で按分)。

`source_appliers` (`[{ "player_id", "stacks", "origin"? }]`): 出どころが **ダメージを受けた敵自身に付いているパワー** (毒・Doom・絞殺など) のとき、
そのパワーのスタックを「誰が・何で」付けたかの内訳。同じ人が別のカードで付けた分は別の行になる。
web は与ダメージ・カード別の表・rDPS をこの比で按分する。`player_id` は最大スタックの人。

`origin` (`{ "id", "name", "type", "kind" }`): そのスタックを付けたカード・レリック・ポーション。`kind` は `card` / `relic` / `potion` / `orb` / `enchantment` / `power`。
パワーが付けた場合 (例: 有毒ガスのパワーが毎ターン毒を付ける) は、そのパワーを付けたカード等までさかのぼる (1 段まで)。分からなければ無し。

`triggered_by` (`{ "player_id", "id", "name", "type" }`, damage_dealt / block_gained): カード以外が出どころのダメージ・ブロックを、
**カードの効果が直接発動させた** ときの、そのカードと使った人。判定: カードのプレイ中 (`CardModel.OnPlayWrapper` の実行中) で、
出どころの処理が Hook の上書き (ゲームのイベントへの反応) の中からではなく、オーブの生成 (`OrbCmd.Channel`) で押し出された解放でもないこと。例: 感染爆発の毒の発動、デュアルキャストのオーブの解放。
web はカード別の表でだけ使う (combat-stats.md「カード別 (CardTable)」)。

`source_origin` (`{ "id", "name", "type", "kind" }`, damage_dealt / block_gained): 出どころが **自分側に付いているパワー** (トゲ・プレート等) のとき、
そのパワーを付けたカード・レリック・ポーション。カード別の表はこれで集計する。分からなければ無し。

#### power snapshot（`active_on_target` / `active_on_dealer` の中身）

```json
[
  {
    "power_id":   "VULNERABLE_POWER",
    "power_name": "脆弱",
    "stacks":     5,
    "appliers":   [ { "player_id": "76561...A", "stacks": 2 },
                    { "player_id": "76561...B", "stacks": 3 } ]
  }
]
```

- 戦闘詳細のタイムラインに、攻撃した側・受けた側に付いていたパワーを出すためのもの。貢献スコアの計算には使わない (`modifications` を使う)。
- `appliers` はプレイヤーごとの付与スタック数。
- 対象のパワー: `VULNERABLE_POWER` / `POISON_POWER` / `DOOM_POWER` / `WEAK_POWER` / `STRENGTH_POWER`。

### 冪等性

`event_uuid` UNIQUE。重複 POST は無視（既存レコードは変更しない）。ただし、`floor_snapshot` は同じ階の最後の 1 件だけを残すので（「floor_snapshot」の節）、消した snapshot がもう一度届いたときは、保存してから同じ規則で消す。

### Response
- `204 No Content` — 成功
- `401 Unauthorized` — write_token 不正
- `404 Not Found` — session_id 不在
- `400 Bad Request` — payload 不正

---

## `GET /api/sessions/{id}`

WebUI 用の閲覧エンドポイント。セッション全データを返す。ただし `floor_snapshot` は階ごとに最後のものだけを返す (「floor_snapshot」)。

サーバは、リクエストの `Accept-Encoding` に `gzip` があれば、この API を含む JSON・HTML・JS・CSS の応答を gzip で圧縮して返す。

### ETag によるポーリング効率化

サーバはレスポンスに `ETag` ヘッダを付与する。クライアントは次回リクエストで `If-None-Match: <etag>` を送ることで、データに変化がない場合 `304 Not Modified` を受け取れる。

```
GET /api/sessions/abc
→ 200 OK, ETag: "v-7f3a..."

GET /api/sessions/abc, If-None-Match: "v-7f3a..."
→ 304 Not Modified
```

ETag は `(session_id, events の最新 received_at, events 件数, events の id の最大値, カード報酬の評価の件数, session.outcome, session.finished_at, session.visibility)` から計算される。カード報酬の評価は event を受け取ったあとで保存されるので、その件数も含める。`floor_snapshot` を置き換えると件数が変わらず、同じ秒に届くと最新 received_at も変わらないので、新しい行ごとに増える id の最大値を含める。

### Response 200

**Body**:
```json
{
  "session": {
    "id":            "550e8400-...",
    "created_at":    "2026-05-05T00:00:00Z",
    "host_name":     "Nobuhiro",
    "host_steam_id": "76561199204788207",
    "character_id":  "IRONCLAD",
    "ascension":     5,
    "seed":          "1234567890",
    "game_version":  "v0.113.1",
    "source":        "live",
    "outcome":       null,
    "final_floor":   null,
    "finished_at":   null
  },
  "players": [
    { "steam_id": "76561199204788207", "display_name": "Nobuhiro" }
  ],
  "events": [ /* POST /events の各要素 + received_at */ ],
  "card_reward_evaluations": [
    { "event_id": 123, "player_id": "76561199204788207", "floor": 2,
      "offered": [{ "card_id": "CHO_BARBS", "upgrade_level": 0, "enchanted": false }],
      "alternatives": ["Skip"],
      "status": "ok", "card_probs": [0.9996], "alternative_probs": { "Skip": 0.0 } }
  ],
  "shop_evaluations": [
    { "event_id": 130, "player_id": "76561199204788207", "floor": 5,
      "entries": [{ "kind": "card", "card_id": "TWIN_SHOT", "upgrade_level": 0, "enchanted": false, "relic_id": null, "potion_id": null,
                    "cost": 75, "is_stocked": true, "enough_gold": true }],
      "status": "ok", "entry_probs": [0.8], "leave_prob": 0.2 }
  ],
  "event_evaluations": [
    { "event_id": 120, "player_id": "76561199204788207", "floor": 1, "game_event_id": "NEOW", "is_ancient": true,
      "options": [{ "text_key": "NEOW.pages.INITIAL.options.LOST_COFFER", "title": "失われし金庫", "relic_id": "LOST_COFFER", "is_locked": false },
                  { "text_key": "NEOW.pages.INITIAL.options.GOLDEN_PEARL", "title": "黄金の真珠", "relic_id": "GOLDEN_PEARL", "is_locked": true }],
      "status": "ok", "option_probs": [1.0, null] }
  ]
}
```

`source` は、mod がゲーム中に記録したセッションなら `"live"`、セーブデータの履歴から取り込んだセッションなら `"history"`。

`card_reward_evaluations` は、カード報酬の AI の評価 ([`card-evaluation.md`](./card-evaluation.md))。評価を保存した `card_reward_offered` 1 件につき 1 要素を、event の id の順に返す。
`offered` と `alternatives` は `card_reward_offered` の payload から取る。`offered` の各カードは、ID・強化の回数・エンチャントが付いているかだけを持つ。
`status` が `ok` でなければ、`card_probs` と `alternative_probs` は無い。評価が無いセッションでは空の配列。

`card_select_evaluations` は、カードを選ぶ画面の AI の評価。評価を保存した `card_select_offered` 1 件につき 1 要素を、event の id の順に返す。
`method`・`prompt_key`・`options` は payload から取り、各カードは ID・強化の回数・エンチャントが付いているかだけを持つ。`card_probs` は `options` の順に各カードを 1 枚目に選ぶ確率、`skip_prob` は選ばずに済ませる確率 (済ませられない画面では無い)。

`shop_evaluations` は、ショップの AI の評価。評価を保存した `shop_offered` 1 件につき 1 要素を、event の id の順に返す。
`entries` は payload の `entries` から取り、各商品は種類・ID・強化の回数・エンチャントが付いているか・値段・売り切れていないか・買えるかだけを持つ。
`entry_probs` は `entries` の順の確率で、買えない商品は `null`。`leave_prob` は店を出る確率。`status` が `ok` でなければ、この 2 つは無い。評価が無いセッションでは空の配列。

`event_evaluations` は、イベントの選択肢の AI の評価。評価を保存した `event_options_offered` (と `ancient_options_offered`) 1 件につき 1 要素を、event の id の順に返す。
`game_event_id`・`is_ancient`・`options` は payload の `event_id`・`is_ancient`・`options` から取る。`ancient_options_offered` の `is_ancient` は `true`。
`options` の各選択肢は、文字列のキー・ボタンの名前・もらえるレリック・選べないかだけを持つ。
`option_probs` は `options` の順の確率で、AI の候補に入らない選択肢 (選べないものなど、`card-evaluation.md`) は `null`。`status` が `ok` でなければ `option_probs` は無い。評価が無いセッションでは空の配列。

`events` は `(combat_index, turn_number, sequence, occurred_at, id)` 順（NULL の combat_index は最後）。WebUI はクライアント側で集計・rDPS 算出・タイムライン構築を行う。

---

## ログイン

画面の挙動は [`user-pages.md`](./user-pages.md)。Steam の公式のログイン (OpenID 2.0) で、Steam ID だけを受け取る。

- `GET /auth/steam/login?return={path}`: Steam のログイン画面へ 302。`return` は自分のサイトの中のパス (`/` で始まり `//` で始まらないもの) だけを受け付け、それ以外は `/` にする。
- `GET /auth/steam/callback`: Steam へ `check_authentication` を問い合わせ、`is_valid:true` なら cookie `sts2stats_auth` (HttpOnly・Secure・SameSite=Lax、30 日) を付けて `return` へ 302。検証できなければ 401。
- cookie の中身は `{steam_id}.{有効期限の UNIX 時刻}.{HMAC-SHA256 の署名}`。署名の鍵は環境変数 `AUTH_COOKIE_KEY` (32 バイト以上の hex)。
- ログインが要る変更 (`PATCH` / `DELETE`) は、cookie が無ければ 401、`Origin` が自分のサイトでなければ 403。

## ユーザー

### `GET /api/users/{steam_id}`

本人がログインして開いたときは全部のランを返す。本人以外は、ユーザーページが全体に公開のとき、または Steam のフレンドに公開で見に来た人がフレンドのときだけ、公開で本人がページに載せているランを返す (user-pages.md「Steam のフレンドかどうか」)。非公開なら 403、知らない Steam ID なら 404。

```json
{
  "user": { "steam_id": "765...", "display_name": "Nobu", "profile_visibility": "private" },
  "is_me": true,
  "runs": [{
    "session_id": "uuid", "created_at": "2026-11-22T00:00:00Z",
    "character_id": "FOOL", "character_name": "フール", "game_mode": "Blitz", "ascension": 3, "game_version": "v0.113.1",
    "outcome": "victory", "final_floor": 48,
    "visibility": "public", "hidden": false, "is_recorder": true,
    "participants": [{ "steam_id": "765...", "display_name": "Nobu" }]
  }]
}
```

`character_*` はそのユーザーのキャラクター、`game_mode` はゲームモード (`Standard` / `Blitz` / `Daily` / `Dread`)。どちらも `run_start` から。`is_recorder` はそのユーザーが記録した人か。`game_version` はゲームのバージョンで、mod が送らなかったゲームでは `null`。

### `GET /api/users/{steam_id}/stats`

プレイヤーの統計 ([`player-stats.md`](./player-stats.md)) の、1 キャラクター分の集計を返す。見られる人と、403・404 を返す条件は `GET /api/users/{steam_id}` と同じ。
集計に使うのは、そのユーザーが参加したゲームのうち結果が `victory` か `death` のもので、本人以外には、公開で本人がページに載せているものだけ。

クエリのパラメータは、player-stats.md「絞り込み」のドロップダウンに当たる。どれも省略でき、省略するか空にすると絞り込まない。

| パラメータ | 値 |
|---|---|
| `character` | キャラクターの ID。省略するか、絞り込んだ後のゲームに無ければ、`options.characters` の先頭のキャラクター |
| `version` | ゲームのバージョン。バージョンの記録が無いゲームは `unknown` |
| `mode` | ゲームモード (`Standard` など) |
| `ascension` | アセンション (数字) |
| `players` | `solo` か `multi` |
| `period` | `30d` なら、サーバの今の時刻から 30 日以内に始めたゲームだけ |

```json
{
  "user": { "steam_id": "765...", "display_name": "Nobu", "profile_visibility": "public" },
  "is_me": true,
  "game_count": 40,
  "options": {
    "versions": [{ "key": "v0.113.1", "games": 12 }, { "key": "unknown", "games": 3 }],
    "modes": ["Standard"],
    "ascensions": [0, 3],
    "characters": [{ "key": "FOOL", "name": "フール", "games": 23 }]
  },
  "character": "FOOL",
  "stats": {
    "games": 23, "wins": 9, "avg_floor": 31.4, "best_ascension": 3, "longest_streak": 2,
    "acts": [{ "act": 1, "rate": 0.8 }],
    "death_floors": [{ "floor": 17, "games": 4 }],
    "rest": [{ "id": "SMITH", "count": 20 }],
    "cards": [{ "id": "WAR_TOUCH", "name": "ワー・タッチ", "games": 5, "wins": 2,
                "offered": [4, 1], "picks": [2, 1], "picked_games": [2, 1], "cleared": [2, 0] }],
    "card_total": { "games": 23, "wins": 9, "picked_games": [23, 18], "cleared": [18, 9] },
    "relics": [{ "id": "WAR_PAINT", "name": "戦化粧", "games": 3, "wins": 1 }],
    "enemies": [{ "id": "CULTIST_BOSS", "name": "儀式の獣", "room_type": "Boss", "fights": 4, "damage": 120, "deaths": 1 }],
    "ancients": [{ "id": "NEOW", "name": "ネオー", "visits": 23, "rows": [{ "title": "絹の髪束", "offered": 5, "chosen": 2, "wins": 1 }] }],
    "events": [{ "id": "...", "name": "...", "visits": 4, "rows": [{ "title": "...", "offered": 0, "chosen": 3, "wins": 1 }] }],
    "solo": { "games": 10, "wins": 4 }, "multi": { "games": 13, "wins": 5 },
    "partners": [{ "steam_id": "765...", "name": "agapants", "games": 13, "wins": 5, "share_sum": 5.2, "share_games": 13 }]
  }
}
```

- `game_count`: 絞り込む前のゲームの数。
- `options.versions`: 絞り込む前のゲームにあるバージョンと、そのゲーム数。新しいバージョンから並べ、`unknown` は最後に置く。
- `options.modes`・`options.ascensions`: 絞り込む前のゲームにある値。`modes` は新しいゲームに出てきた順、`ascensions` は小さい順。
- `options.characters`: キャラクター以外の絞り込みをかけた後のゲームにあるキャラクター。ゲーム数の多い順に並べる。
- `character`: 集計したキャラクターの ID。`options.characters` が空なら `null` で、そのとき `stats` も `null`。
- `stats` の数字は、`character` のキャラクターの、絞り込んだ後のゲームから出す。出し方は player-stats.md の各区画のとおり。
- `acts`: Act 1 から、ゲームの中で一番先に進んだ Act まで。`rate` は 0〜1。
- `cards`: 配列はどれも Act ごと (`acts` と同じ長さ)。`offered`・`picks` はその Act で提示された回数と取った回数、`picked_games` はその Act で取ったゲームの数、`cleared` はそのうちその Act を突破したゲームの数。`games`・`wins` は、どれかの Act で取ったゲームの数と、そのうち勝ったゲームの数。
- `card_total`: カードの表の 1 行目。`picked_games` は Act N に進んだゲームの数、`cleared` はそのうち Act N を突破したゲームの数。
- `rest`: 休憩所で選んだ行動の ID ごとの回数。多い順。
- `ancients`・`events`: 出会った回数 (`visits`) の多い順。`events` の `offered` は数えないので 0。
- `partners`: `share_sum` は、一緒に遊んだゲームのうち与ダメージの割合があるゲームの割合の合計で、`share_games` はそのゲームの数。
- カード・レリック・休憩所の行動の表示名は、web が `catalog` から引く。`catalog` に無ければ `name` (休憩所の行動は `id`) を出す。
- backend はゲームと人の組ごとに集計を保存しておき、そのゲームに新しい記録が届いていたら作り直す (player-stats.md「ゲームごとの集計の保存」)。保存する集計の中身は player-stats.md「数字の出どころ」の記録から作る。

### `GET /api/sessions/{id}/me`

`{ "is_participant": true, "is_recorder": false, "visibility": "public", "hidden": false }`。ログインしていなければ 401。非公開のランを記録した人以外が問い合わせると 404 (ランがあることを明かさない)。

### 変更

| リクエスト | body | 権限が無いとき |
|---|---|---|
| `PATCH /api/me` | `{ "profile_visibility": "public" \| "friends" \| "private" }` | — |
| `PATCH /api/sessions/{id}` | `{ "visibility": "public" \| "private" }` | 記録した人でなければ 403 |
| `PATCH /api/sessions/{id}/listing` | `{ "hidden": true }` | 参加者でなければ 403 |
| `DELETE /api/sessions/{id}` | — | 記録した人でなければ 403。消すと記録・参加者もまとめて消える |

成功は 204。

## `GET /healthz`

**Response 200** `ok`

---

## `GET /catalog.{lang}.json`

STS2 ゲーム本体の **カード / レリック / ポーション / エンチャント** definitions を返す静的 JSON。
WebUI が tooltip 表示用に 1 度だけ fetch する。

- `lang` は ISO 639-1 言語コード (現状 `ja` のみ存在)
- 内容は `web/public/catalog.{lang}.json` に commit 済の静的ファイル
- backend は embed FS で同梱配信（`/assets/*` と同じ embed ソース）
- 更新は STS2 アップデート時のみ手動: `make dump-catalog LANG=ja`
- ゲームの更新で無くなったカード・レリック・ポーション・エンチャント・休憩所の行動も、カタログから消さない。
  過去のランに残っている項目でも tooltip を出すためで、項目の内容は最後にカタログにあったときのままにする
- 詳細運用フロー / 構造 / mod 側 dumper 実装は [`architecture.md`](../architecture.md) の「カタログ」の節 参照
- web 側ローダ仕様は [`run-overview.md`](./run-overview.md) の「chip ホバー tooltip (description)」参照

### Response 200 (Content-Type: application/json)

```jsonc
{
  "schema_version": 1,
  "lang": "ja",
  "generated_at": "2026-05-10T11:02:18.1525000Z",
  "cards": [
    {
      "id": "STRIKE_IRONCLAD",
      "name_base": "ストライク",
      "name_upgraded": "ストライク+",
      "description_base": "6ダメージを与える。",
      "description_upgraded": "[green]9[/green]ダメージを与える。",
      "rarity": "Basic",          // None / Basic / Common / Uncommon / Rare / Ancient / Event / Token / Status / Curse / Quest
      "card_type": "Attack",
      "cost": 1,
      "max_upgrade": 1
    }
  ],
  "relics":       [{ "id", "name", "description", "rarity" }],
  "potions":      [{ "id", "name", "description", "rarity" }],
  "enchantments": [{ "id", "name", "description" }]
}
```

### description のテキスト形式

STS2 内部 LocString の出力をそのまま含む。WebUI 側で render する:

| 装飾タグ | 意味 | web 変換 |
|---|---|---|
| `[gold]X[/gold]` | キーワード強調 | `<span class="text-yellow-300">` |
| `[blue]X[/blue]` | 数値強調 | `<span class="text-sky-400">` |
| `[green]X[/green]` | アップグレード差分強調 | `<span class="text-lime-300">` |
| `[red]X[/red]` | 警告 | `<span class="text-red-400">` |
| `[purple]X[/purple]` | 紫 | `<span class="text-purple-400">` |
| `[img]res://...[/img]` | アイコン (画像 path) | 削除 (web に対応画像無し) |

戦闘文脈依存で解決不能な placeholder (`{CalculatedDamage:diff()}`, `{InCombat:show:A|}`,
`{IsTargeting:show:...}` 等) は LocString のまま残る。WebUI 側で `XX` (灰色) にフォールバック表示。

### サイズ目安

raw 約 300KB / gzip 後 約 40KB。fetch は 1 ラン / 1 ブラウザセッションあたり 1 回。
`fetch` は HTTP デフォルトの cache 戦略 (Cache-Control / ETag) に従う。
**`cache: 'force-cache'` は使わない**こと: 一度 404 を喰らうとブラウザがそれをキャッシュし
回復不能になる嵌り経験あり。

---

## バージョニング方針

このドキュメントは常に「現在実装されている API」を表す。破壊的変更をしたときは、下の表に履歴を足す。

### バージョン履歴

| 時期 | 変更 |
|------|------|
| 2026-11 | `POST /imports/check` と `POST /imports/run` を追加。`GET /api/sessions/{id}` の `session` に `source` |
| 2026-11 | `POST /sessions` と、セッション・ユーザーページ・統計の各ゲームに `game_version`。統計の `card_offers` をカードと Act の組ごとに分け、`act_index` を足す |
| 2026-11 | ログインとユーザーページ (`/auth/steam/*`、`/api/me`、`/api/users/{steam_id}`、ランの公開・非公開・削除)。`GET /api/sessions/{id}` の `session` に `visibility`。`POST /sessions/{id}/events` の body の上限を 2MB に上げる (ほかは 256KB) |
| 2026-11 | `POST /sessions/{id}/turns` (410 を返すだけだった) を削除。`combat_start` を受けたときに同じ階の別の戦闘の記録を消す処理を削除 (戦闘の番号は階の番号と同じなので働いていなかった。やり直した戦闘は web が最後の `combat_start` より後だけを使う)。power snapshot の `applier`、`modifications` の v1 形式を削除 |
| 2026-10 | v2: ラン全体の event を `floor_snapshot` に統合 (`room_entered` / `hp_changed` / `gold_changed` / `act_entered` / `rest_action` / `reward_taken` / `card_obtained` / `card_upgraded` / `card_enchanted` / `card_removed` / `relic_obtained` / `potion_obtained` / `potion_discarded` / `event_choice` を廃止)。`player_id` を全 event で正規化。`run_end` に `final_hp`。出どころをモデル ID に変更。`hit_index` 廃止 |
| 2026-05 | `GET /catalog.{lang}.json` 追加（chip tooltip 用 STS2 definitions、静的） |
| Phase 3.5 | `POST /turns` 廃止（410 Gone）、`turns` テーブル削除、`events` テーブルに combat_index / turn_number / sequence 追加。すべての出来事を `events` 1 表に統合 |
| Phase 2 | 初版 |

---

## 関連ドキュメント

- `combat-stats.md` — 戦闘の画面に出す値と集計方法
- `run-overview.md` — ラン全体・階の画面に出す値と集計方法
- `data-sources.md` — UI ↔ event_type ↔ mod hook の正規経路マップ
