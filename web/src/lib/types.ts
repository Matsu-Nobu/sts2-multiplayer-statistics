// docs/spec/api.md と一致させること。
import type { ModsV2 } from './contrib';
export type { ModsV2 } from './contrib';

export interface SessionMeta {
  id: string;
  created_at: string;
  host_name: string | null;
  host_steam_id: string | null;
  character_id: string | null;
  ascension: number | null;
  seed: string | null;
  outcome: 'victory' | 'death' | 'abandoned' | null;
  final_floor: number | null;
  finished_at: string | null;
  /** live: mod がゲーム中に記録した。history: セーブデータの履歴から取り込んだ (戦闘の記録が無い) */
  source: 'live' | 'history';
}

export interface PlayerMeta {
  steam_id: string;
  display_name: string;
}

export interface CardStats {
  card_id: string;
  card_name: string;
  card_type: string;
  play_count: number;
  damage_dealt: number;
  block_provided: number;
  debuffs_applied: Record<string, number>;
  max_single_hit: number;
}

export interface PlayerTurnSummary {
  damage_dealt: number;               // 敵 HP に通ったダメ
  effective_damage_dealt: number;     // 敵 HP + 敵 block 削り（= 有効ダメージ）
  overkill_damage: number;            // HP を超えた分
  damage_received: number;
  effective_block: number;            // 自分の block が実際に吸収した分（= 有効シールド）
  block_gained_self: number;          // 総獲得ブロック量
  block_given_allies: number;
  energy_used: number;
  cards_played: number;
  cards_drawn: number;
  cards: CardStats[];
}

export interface PlayerCombatSummary {
  damage_dealt: number;
  effective_damage_dealt: number;
  overkill_damage: number;
  damage_received: number;
  effective_block: number;
  block_gained_self: number;
  block_given_allies: number;
  energy_used: number;
  cards_played: number;
  cards_drawn: number;
  potions_used: number;
  max_single_hit: number;
  max_single_hit_card?: string | null;     // max_single_hit を出したカード名
  debuffs_applied: Record<string, number>;
  card_stats: CardStats[];
}

export interface PlayerEntry {
  player_name: string;
  turn: PlayerTurnSummary;
  combat: PlayerCombatSummary;
}

/** 1 ターンが終わった時点の、プレイヤーごとのそのターンの値と戦闘の累計 (aggregate.ts が events から作る)。 */
export interface TurnPayload {
  combat_index: number;
  turn_number: number;
  players: Record<string, PlayerEntry>;
}

/**
 * docs/spec/api.md POST /sessions/{id}/events の各要素 + サーバ付与の received_at。
 * 戦闘内 event は combat_index / turn_number / sequence を持ち、
 * 戦闘外 event はそれらが null。
 */
export interface EventRecord<P = unknown> {
  event_uuid: string;
  event_type: string;
  occurred_at: string;
  received_at?: string;
  player_id?: string | null;
  floor?: number;
  combat_index?: number;
  turn_number?: number;
  sequence?: number;
  payload: P;
}

// === ラン全体ビュー用 events (docs/spec/api.md「floor_snapshot」) ==========

export type RoomTypeName = 'Monster' | 'Elite' | 'Boss' | 'Event' | 'Shop' | 'RestSite' | 'Treasure' | string;

export interface SnapshotCard {
  id: string;
  name: string;
  rarity: string;
  type?: string;
  upgrade_level?: number;
  enchantment_id?: string | null;
}

export interface SnapshotModel {
  id: string;
  name: string;
  rarity?: string;
  was_picked?: boolean | null;
}

export interface FloorSnapshotPlayer {
  player_id: string;
  hp:   { current: number; max: number; damage_taken: number; healed: number; max_gained: number; max_lost: number };
  gold: { current: number; gained: number; spent: number; lost: number; stolen: number };
  cards_gained:      SnapshotCard[];
  cards_removed:     SnapshotCard[];
  cards_transformed: { from: SnapshotCard; to: SnapshotCard }[];
  cards_upgraded:    SnapshotCard[];
  cards_downgraded:  SnapshotCard[];
  cards_enchanted:   { card: SnapshotCard; enchantment_id: string | null; enchantment_name: string }[];
  card_choices:      { card: SnapshotCard; was_picked: boolean }[];
  relic_choices:     SnapshotModel[];
  potion_choices:    SnapshotModel[];
  potions_used:      SnapshotModel[];
  potions_discarded: SnapshotModel[];
  relics_removed:    SnapshotModel[];
  event_choices:     string[];
  ancient_choices:   { title: string; was_chosen: boolean }[];
  rest_site_choices: string[];
  bought:            { relics: SnapshotModel[]; potions: SnapshotModel[]; colorless: SnapshotCard[] };
  completed_quests:  SnapshotModel[];
  deck?:    SnapshotCard[];     // その時点のデッキ (新しい mod から)
  relics?:  SnapshotModel[];
  potions?: SnapshotModel[];
}

export interface FloorSnapshotPayload {
  floor: number;
  act_index: number;
  is_final: boolean;
  map_point_type?: string;
  rooms: { room_type: RoomTypeName; model_id?: string | null; model_name?: string; monster_ids: string[]; turns_taken: number }[];
  players: FloorSnapshotPlayer[];
}

export interface ItemPurchasedPayload {
  item_kind: string;
  card_id?: string;
  card_name?: string;
  card_rarity?: string;
  is_upgraded?: boolean;
  relic_id?: string;
  relic_name?: string;
  potion_id?: string;
  potion_name?: string;
  gold_spent: number;
}

// =============================================================

export interface CombatStartPayload {
  combat_index: number;
  encounter_id?: string;
  encounter_name?: string;
  room_type?: 'Monster' | 'Elite' | 'Boss';
}

export interface CombatEndPayload {
  combat_index: number;
  victory: boolean;
}

export interface RunStartPayload {
  character_id: string;
  character_name?: string;
  ascension: number;
  seed: string;
  game_mode?: string;
  player_name?: string;
  hp?: number;            // ラン開始時点 (1 階に入ったときの値)
  max_hp?: number;
  gold?: number;
}

export interface RunEndPayload {
  outcome: 'victory' | 'death' | 'abandoned';
  final_floor: number;
  final_hp?: Record<string, number>;   // player_id → ラン終了処理の直前の HP
  badges?: Record<string, Badge[]>;     // player_id → ゲームオーバー画面のバッジ
}

/** パワーのスタックを付けた持ち物 (api.md「origin」)。 */
export interface Origin { id: string; name: string; type: string; kind: string }

export interface Badge { id: string; name: string; description: string; rarity: 'Bronze' | 'Silver' | 'Gold' | string }

export interface PowerSnapshot {
  power_id: string;
  power_name?: string | null;
  stacks: number;
  appliers: { player_id: string; stacks: number }[];       // 付与者ごとのスタック数
}

export interface DamageDealtPayload {
  amount: number;                     // 敵 HP に通った分
  total_damage?: number;              // 試行された総ダメ（block 吸収前）
  blocked_damage?: number;            // 敵 block で吸収された分
  overkill_damage?: number;           // HP を超えた分
  was_target_killed?: boolean;
  is_doom_kill?: boolean;             // Doom による撃破 (source_card_id = DOOM_POWER)
  // 相手に付けたデバフ (毒・Doom 等) によるダメージの付与者ごとのスタック数。全欄でこの比で按分する (spec combat-stats.md「データソース」)
  source_appliers?: { player_id: string; stacks: number; origin?: Origin | null }[];
  source_origin?: Origin | null;      // 自分側のパワーが出どころのとき、そのパワーを付けた持ち物 (api.md)
  triggered_by?: { player_id: string; id: string; name: string; type: string } | null;   // カードのプレイ中に発動したデバフのダメージ (api.md)
  card_amount?: number;              // web 内部: カード別の表の行に足す値 (splitSharedDamage が付ける)
  target_creature_id: string | null;
  target_player_id?: string | null;
  source_card_id?: string | null;
  source_card_name?: string | null;
  source_card_type?: string | null;
  source_kind?: string;               // 'card' | 'power' | 'relic' | 'orb' | 'enchantment' | 'potion' | 'unknown'
  active_on_target: PowerSnapshot[];
  active_on_dealer: PowerSnapshot[];
  modifications?: ModsV2 | null;     // 補正 1 つずつ。補正計算を通らないダメージは null
}

export interface DamageReceivedPayload {
  amount: number;                     // 自分が HP に受けた分
  total_damage?: number;              // 試行された総ダメ
  blocked_damage?: number;            // 自分の block で吸収した分（= 有効シールド）
  source_creature_id: string | null;
  source_card_id?: string | null;
  active_on_target: PowerSnapshot[];
  active_on_dealer?: PowerSnapshot[]; // dealer (敵) に乗っていた power（rMit で WEAK 等を見る）
  modifications?: ModsV2 | null;     // 被ダメ側の補正 1 つずつ (rMit)
  block_sources?: { player_id: string; amount: number }[];   // 防いだブロックを付けた人ごとに
}

export interface BlockGainedPayload {
  amount: number;
  source_card_id?: string | null;
  source_card_name?: string | null;
  source_card_type?: string | null;   // "Attack" / "Skill" / "Power" / "Orb" 等
  source_kind?: string;
  source_origin?: Origin | null;
  triggered_by?: { player_id: string; id: string; name: string; type: string } | null;
  from_player?: string;
}

export interface PowerChangedPayload {
  power_id: string;
  power_name?: string | null;
  delta: number;
  target_creature_id?: string | null;
  target_player_id?: string | null;
  source_card_id?: string | null;
}

export interface CardPlayedPayload {
  card_id: string;
  card_name: string;
  card_type: string;
  target_creature_id?: string | null;
}

export interface CardDrawnPayload {
  card_id?: string;
  card_name?: string;
  from_hand_draw?: boolean;
}

export interface EnergySpentPayload {
  amount: number;
  source_card_id?: string | null;
}

export interface SessionDoc {
  session: SessionMeta;
  players: PlayerMeta[];
  events: EventRecord[];
  card_reward_evaluations: CardRewardEvaluation[];
  event_evaluations: EventEvaluation[];
  shop_evaluations: ShopEvaluation[];
  card_select_evaluations: CardSelectEvaluation[];
}

/** カード報酬の AI の評価 (spec api.md「GET /api/sessions/{id}」、card-evaluation.md)。 */
export interface CardRewardEvaluation {
  event_id: number;
  player_id: string | null;
  floor: number | null;
  offered: { card_id: string; upgrade_level: number; enchanted: boolean }[];
  alternatives: string[];
  status: 'ok' | 'unknown_card' | 'unsupported_version' | 'unsupported_character' | 'invalid_payload';
  card_probs?: number[];
  alternative_probs?: Record<string, number>;
}

/** 戦闘の外でカードを選ぶ画面の AI の評価 (spec api.md「GET /api/sessions/{id}」、card-evaluation.md)。 */
export interface CardSelectEvaluation {
  event_id: number;
  player_id: string | null;
  floor: number | null;
  method: string;
  prompt_key: string | null;
  options: { card_id: string; upgrade_level: number; enchanted: boolean }[];
  status: 'ok' | 'unknown_card' | 'unsupported_version' | 'unsupported_character' | 'invalid_payload';
  card_probs?: number[];
  /** カードを選ばない確率。選ばずに済ませられない画面では無い */
  skip_prob?: number;
}

/** ショップの AI の評価 (spec api.md「GET /api/sessions/{id}」、card-evaluation.md)。 */
export interface ShopEvaluation {
  event_id: number;
  player_id: string | null;
  floor: number | null;
  entries: {
    kind: 'card' | 'relic' | 'potion' | 'card_removal' | string;
    card_id: string | null; upgrade_level: number; enchanted: boolean;
    relic_id: string | null; potion_id: string | null;
    cost: number; is_stocked: boolean; enough_gold: boolean;
  }[];
  status: 'ok' | 'unknown_card' | 'unknown_relic' | 'unsupported_version' | 'unsupported_character' | 'invalid_payload';
  /** entries の順の確率。買えない商品は null */
  entry_probs?: (number | null)[];
  leave_prob?: number;
}

/** イベント (エンシェントを含む) の選択肢の AI の評価 (spec api.md「GET /api/sessions/{id}」、card-evaluation.md)。 */
export interface EventEvaluation {
  event_id: number;
  player_id: string | null;
  floor: number | null;
  game_event_id: string;
  is_ancient: boolean;
  options: { text_key: string; title: string | null; relic_id: string | null; is_locked: boolean }[];
  status: 'ok' | 'unknown_relic' | 'unsupported_version' | 'unsupported_character' | 'invalid_payload';
  /** options の順の確率。選べない選択肢は null */
  option_probs?: (number | null)[];
}
