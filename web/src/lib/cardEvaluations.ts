// カード報酬とイベントの選択肢の AI の評価を、階の詳細に出す形にする (spec run-overview.md「AI の評価」)。
import type { CardRewardEvaluation, CardSelectEvaluation, EventEvaluation, ShopEvaluation } from './types';

/** 表示しているプレイヤーのこの階の評価を、開いた順に返す。同じカード報酬を開き直したときは、最後に開いたときの評価だけを残す。 */
export function floorCardEvaluations(evals: CardRewardEvaluation[], playerId: string, floor: number): CardRewardEvaluation[] {
  const latest = new Map<string, CardRewardEvaluation>();
  for (const e of evals) {
    if (e.player_id !== playerId || e.floor !== floor) continue;
    // 提示されたカードの並びが同じ評価を、同じカード報酬とみなす
    const key = e.offered.map(c => `${c.card_id}+${c.upgrade_level}`).join(',');
    latest.delete(key);
    latest.set(key, e);
  }
  return [...latest.values()].sort((a, b) => a.event_id - b.event_id);
}

/**
 * 表示しているプレイヤーのこの階のイベントの評価を、出た順に返す。イベントのページごとに 1 件ある。
 * セーブから再開して同じページに戻ったときは、最後の評価だけを残す。選択肢の並びが同じ評価を同じページとみなす。
 */
export function floorEventEvaluations(evals: EventEvaluation[], playerId: string, floor: number): EventEvaluation[] {
  const latest = new Map<string, EventEvaluation>();
  for (const e of evals) {
    if (e.player_id !== playerId || e.floor !== floor) continue;
    const key = e.options.map(o => o.text_key).join(',');
    latest.delete(key);
    latest.set(key, e);
  }
  return [...latest.values()].sort((a, b) => a.event_id - b.event_id);
}

/** 選択肢の chip の名前。レリックをもらう選択肢はレリックの名前、それ以外は選択肢のボタンの名前。どちらも無ければキーの最後の部分。 */
export function eventOptionLabel(o: EventEvaluation['options'][number], relicName: (id: string) => string | undefined): string {
  if (o.relic_id) return relicName(o.relic_id) ?? o.relic_id;
  return o.title || o.text_key.split('.').pop() || o.text_key;
}

/** 表示しているプレイヤーのこの階のショップの評価を、届いた順に返す。店に入ったときと、買い物のたびに 1 件ある。 */
/**
 * 表示しているプレイヤーのこの階のショップの評価を、評価した順に返す。
 * セーブから再開すると店に最初から入り直すので、品ぞろえがこの階の最初の評価と同じ評価のうち、最後のものから後だけを残す。
 */
export function floorShopEvaluations(evals: ShopEvaluation[], playerId: string, floor: number): ShopEvaluation[] {
  const mine = evals.filter(e => e.player_id === playerId && e.floor === floor).sort((a, b) => a.event_id - b.event_id);
  if (mine.length === 0) return mine;
  const stock = (e: ShopEvaluation) => e.entries.map(x => [x.kind, x.card_id, x.upgrade_level, x.relic_id, x.potion_id, x.cost, x.is_stocked, x.enough_gold].join('/')).join(',');
  const entered = stock(mine[0]);
  let start = 0;
  mine.forEach((e, i) => { if (stock(e) === entered) start = i; });
  return mine.slice(start);
}

/** 表示しているプレイヤーのこの階のカードを選ぶ画面の評価を、開いた順に返す。 */
export function floorCardSelectEvaluations(evals: CardSelectEvaluation[], playerId: string, floor: number): CardSelectEvaluation[] {
  const latest = new Map<string, CardSelectEvaluation>();
  for (const e of evals) {
    if (e.player_id !== playerId || e.floor !== floor) continue;
    // セーブから再開して同じ画面を開き直した評価は、最後のものだけを残す
    const key = `${e.prompt_key}:` + e.options.map(c => `${c.card_id}+${c.upgrade_level}`).join(',');
    latest.delete(key);
    latest.set(key, e);
  }
  return [...latest.values()].sort((a, b) => a.event_id - b.event_id);
}

// カードを選ぶ画面の目的 (画面の説明文のキー) ごとの見出し
const SELECT_LABELS: Record<string, string> = { TO_UPGRADE: '強化', TO_REMOVE: '削除', TO_TRANSFORM: '変化', TO_ENCHANT: 'エンチャント' };
export const cardSelectLabel = (promptKey: string | null) => (promptKey && SELECT_LABELS[promptKey]) || 'カード選択';

/** 確率を % で書く。小数 1 桁、0.1% 未満か 99.9% より大きいときは小数 2 桁。 */
export function formatProb(p: number): string {
  const pct = p * 100;
  return `${pct.toFixed(pct < 0.1 || pct > 99.9 ? 2 : 1)}%`;
}

// ゲームのカード報酬の画面の表記 (ローカライズの card_reward_ui の OPTION_<ID>.name)
const ALTERNATIVE_LABELS: Record<string, string> = { SKIP: 'スキップ', REROLL: 'リロール', SACRIFICE: '捧げる' };
export const alternativeLabel = (id: string) => ALTERNATIVE_LABELS[id.toUpperCase()] ?? id;

type NotOk = Exclude<CardRewardEvaluation['status'] | EventEvaluation['status'] | ShopEvaluation['status'] | CardSelectEvaluation['status'], 'ok'>;
const STATUS_TEXT: Record<NotOk, string> = {
  unknown_card: 'AI が学習していないカードがあるため、評価していません',
  unknown_relic: 'AI が学習していないレリックがあるため、評価していません',
  unsupported_version: 'このゲームのバージョンには、AI が対応していません',
  unsupported_character: 'このキャラクターには、AI が対応していません',
  invalid_payload: '評価できませんでした',
};
export const statusText = (s: NotOk) => STATUS_TEXT[s];

export const EVALUATION_HELP =
  'カード報酬を開いたとき、イベントやエンシェントが選択肢を出したとき、ショップで買い物を選ぶとき、カードを選ぶ画面を開いたときに、AI（AlphaDefect）がそれぞれの選択肢を選ぶ確率です。AI は 1 つを強く選ぶ傾向があり、100% 近い数字は、ほかの選択肢が悪いという意味ではありません。';
