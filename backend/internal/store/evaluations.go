package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"time"
)

// 評価する event の種類 (docs/spec/card-evaluation.md)。
const (
	EventCardRewardOffered   = "card_reward_offered"
	EventEventOptionsOffered = "event_options_offered"
	EventShopOffered         = "shop_offered"
	EventCardSelectOffered   = "card_select_offered"
	// エンシェントだけを送っていた mod が使っていた名前。payload の形は event_options_offered と同じ
	EventAncientOptionsOffered = "ancient_options_offered"
)

// IsEventOptions は、event_type がイベントの選択肢の event (event_options_offered か ancient_options_offered) かを返す。
func IsEventOptions(eventType string) bool {
	return eventType == EventEventOptionsOffered || eventType == EventAncientOptionsOffered
}

// pendingEvaluation は、events の行 e のうち、評価する種類の event で、まだ評価を保存していないものに当てはまる SQL の条件。
const pendingEvaluation = `(
	(e.event_type = 'card_reward_offered'
	 AND NOT EXISTS (SELECT 1 FROM card_reward_evaluations c WHERE c.event_id = e.id))
	OR (e.event_type IN ('event_options_offered', 'ancient_options_offered')
	 AND NOT EXISTS (SELECT 1 FROM event_evaluations a WHERE a.event_id = e.id))
	OR (e.event_type = 'shop_offered'
	 AND NOT EXISTS (SELECT 1 FROM shop_evaluations h WHERE h.event_id = e.id))
	OR (e.event_type = 'card_select_offered'
	 AND NOT EXISTS (SELECT 1 FROM card_select_evaluations k WHERE k.event_id = e.id)))`

// EvaluationTarget は、評価サーバーに送る event 1 件 (docs/spec/card-evaluation.md「評価サーバーの API」)。
type EvaluationTarget struct {
	ID        int64           `json:"id"`
	EventType string          `json:"event_type"`
	PlayerID  *string         `json:"player_id"`
	Floor     *int            `json:"floor"`
	Payload   json.RawMessage `json:"payload"`
}

// Evaluation は、event 1 件の評価の結果 (docs/spec/card-evaluation.md「保存する表」)。
// EventType が card_reward_offered なら CardProbs と AlternativeProbs を、イベントの選択肢なら OptionProbs を、
// shop_offered なら EntryProbs と LeaveProb を、card_select_offered なら CardProbs と SkipProb を保存する。
type Evaluation struct {
	EventID          int64
	EventType        string
	Status           string
	Model            *string
	Value            *float64
	CardProbs        json.RawMessage // status が ok でなければ nil
	AlternativeProbs json.RawMessage // status が ok でなければ nil
	OptionProbs      json.RawMessage // status が ok でなければ nil
	EntryProbs       json.RawMessage // status が ok でなければ nil
	LeaveProb        *float64        // status が ok でなければ nil
	SkipProb         *float64        // status が ok でないか、カードを選ばない候補が無ければ nil
}

// EvaluationTargets は、セッションの評価する event (card_reward_offered・イベントの選択肢・shop_offered・card_select_offered) を保存した順に返す。
// 評価していない event が 1 件も無ければ、targets は nil を返す。評価サーバーには同じセッションの全件をまとめて送る必要があるので、
// 評価していない event があるときは、評価済みのものも含めて全件を返す。
func (s *Store) EvaluationTargets(ctx context.Context, sessionID string) (gameVersion *string, targets []EvaluationTarget, err error) {
	var pending int
	err = s.db.QueryRowContext(ctx, `
		SELECT s.game_version, (
			SELECT COUNT(*) FROM events e WHERE e.session_id = s.id AND `+pendingEvaluation+`)
		FROM sessions s WHERE s.id = ?`, sessionID).Scan(&gameVersion, &pending)
	if err != nil || pending == 0 {
		return gameVersion, nil, err
	}
	rows, err := s.db.QueryContext(ctx, `
		SELECT id, event_type, player_id, floor, payload_json FROM events
		WHERE session_id = ? AND event_type IN ('card_reward_offered', 'event_options_offered', 'ancient_options_offered', 'shop_offered', 'card_select_offered')
		ORDER BY id`, sessionID)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var o EvaluationTarget
		var payload string
		var player sql.NullString
		var floor sql.NullInt64
		if err := rows.Scan(&o.ID, &o.EventType, &player, &floor, &payload); err != nil {
			return nil, nil, err
		}
		if player.Valid {
			o.PlayerID = &player.String
		}
		if floor.Valid {
			f := int(floor.Int64)
			o.Floor = &f
		}
		o.Payload = json.RawMessage(payload)
		targets = append(targets, o)
	}
	return gameVersion, targets, rows.Err()
}

// InsertEvaluations は評価の結果を、event の種類ごとの表に保存する。保存済みの event の結果は上書きしない。
func (s *Store) InsertEvaluations(ctx context.Context, evals []Evaluation, now time.Time) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	at := now.UTC().Format(time.RFC3339)
	for _, e := range evals {
		switch e.EventType {
		case EventCardRewardOffered:
			_, err = tx.ExecContext(ctx, `
				INSERT OR IGNORE INTO card_reward_evaluations
				  (event_id, status, model, value, card_probs_json, alternative_probs_json, evaluated_at)
				VALUES (?, ?, ?, ?, ?, ?, ?)`,
				e.EventID, e.Status, e.Model, e.Value, nullableJSON(e.CardProbs), nullableJSON(e.AlternativeProbs), at)
		case EventEventOptionsOffered, EventAncientOptionsOffered:
			_, err = tx.ExecContext(ctx, `
				INSERT OR IGNORE INTO event_evaluations (event_id, status, model, value, option_probs_json, evaluated_at)
				VALUES (?, ?, ?, ?, ?, ?)`,
				e.EventID, e.Status, e.Model, e.Value, nullableJSON(e.OptionProbs), at)
		case EventShopOffered:
			_, err = tx.ExecContext(ctx, `
				INSERT OR IGNORE INTO shop_evaluations (event_id, status, model, value, entry_probs_json, leave_prob, evaluated_at)
				VALUES (?, ?, ?, ?, ?, ?, ?)`,
				e.EventID, e.Status, e.Model, e.Value, nullableJSON(e.EntryProbs), e.LeaveProb, at)
		case EventCardSelectOffered:
			_, err = tx.ExecContext(ctx, `
				INSERT OR IGNORE INTO card_select_evaluations (event_id, status, model, value, card_probs_json, skip_prob, evaluated_at)
				VALUES (?, ?, ?, ?, ?, ?, ?)`,
				e.EventID, e.Status, e.Model, e.Value, nullableJSON(e.CardProbs), e.SkipProb, at)
		default:
			err = fmt.Errorf("evaluation of event %d has unknown event type %q", e.EventID, e.EventType)
		}
		if err != nil {
			return err
		}
	}
	return tx.Commit()
}

func nullableJSON(v json.RawMessage) any {
	if v == nil {
		return nil
	}
	return string(v)
}

// OfferedCard は、評価の表示に使うカードの最小限の値 (docs/spec/api.md「GET /api/sessions/{id}」)。
type OfferedCard struct {
	CardID       string `json:"card_id"`
	UpgradeLevel int    `json:"upgrade_level"`
	Enchanted    bool   `json:"enchanted"`
}

// CardRewardEvaluationView は、GET /api/sessions/{id} の card_reward_evaluations の 1 要素。
type CardRewardEvaluationView struct {
	EventID          int64           `json:"event_id"`
	PlayerID         *string         `json:"player_id"`
	Floor            *int            `json:"floor"`
	Offered          []OfferedCard   `json:"offered"`
	Alternatives     []string        `json:"alternatives"`
	Status           string          `json:"status"`
	CardProbs        json.RawMessage `json:"card_probs,omitempty"`
	AlternativeProbs json.RawMessage `json:"alternative_probs,omitempty"`
}

// ListCardRewardEvaluations は、セッションのカード報酬の評価を event の id の順に返す。
// 提示されたカードと選択肢は card_reward_offered の payload から取る。payload の deck などは返さない (1 件が数 KB あるため)。
func (s *Store) ListCardRewardEvaluations(ctx context.Context, sessionID string) ([]CardRewardEvaluationView, error) {
	rows, err := s.db.QueryContext(ctx, `
		SELECT e.id, e.player_id, e.floor,
		       COALESCE(json_extract(e.payload_json, '$.offered'), '[]'),
		       COALESCE(json_extract(e.payload_json, '$.alternatives'), '[]'),
		       v.status, v.card_probs_json, v.alternative_probs_json
		FROM card_reward_evaluations v JOIN events e ON e.id = v.event_id
		WHERE e.session_id = ?
		ORDER BY e.id`, sessionID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []CardRewardEvaluationView{}
	for rows.Next() {
		var v CardRewardEvaluationView
		var player sql.NullString
		var floor sql.NullInt64
		var offered, alternatives string
		var cardProbs, altProbs sql.NullString
		if err := rows.Scan(&v.EventID, &player, &floor, &offered, &alternatives, &v.Status, &cardProbs, &altProbs); err != nil {
			return nil, err
		}
		if player.Valid {
			v.PlayerID = &player.String
		}
		if floor.Valid {
			f := int(floor.Int64)
			v.Floor = &f
		}
		var cards []struct {
			CardID       string          `json:"card_id"`
			UpgradeLevel int             `json:"upgrade_level"`
			Enchantment  json.RawMessage `json:"enchantment"`
		}
		// payload は mod が送った値で、mod のバージョンによって形が違うことがある。読めないときは空にして、評価の status だけを返す
		if json.Unmarshal([]byte(offered), &cards) != nil {
			cards = nil
		}
		v.Offered = make([]OfferedCard, len(cards))
		for i, c := range cards {
			v.Offered[i] = OfferedCard{CardID: c.CardID, UpgradeLevel: c.UpgradeLevel, Enchanted: len(c.Enchantment) > 0 && string(c.Enchantment) != "null"}
		}
		if json.Unmarshal([]byte(alternatives), &v.Alternatives) != nil || v.Alternatives == nil {
			v.Alternatives = []string{}
		}
		if cardProbs.Valid {
			v.CardProbs = json.RawMessage(cardProbs.String)
		}
		if altProbs.Valid {
			v.AlternativeProbs = json.RawMessage(altProbs.String)
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

// EventOption は、評価の表示に使うイベントの選択肢の最小限の値 (docs/spec/api.md「GET /api/sessions/{id}」)。
type EventOption struct {
	TextKey  string  `json:"text_key"`
	Title    *string `json:"title"`
	RelicID  *string `json:"relic_id"`
	IsLocked bool    `json:"is_locked"`
}

// EventEvaluationView は、GET /api/sessions/{id} の event_evaluations の 1 要素。
type EventEvaluationView struct {
	EventID     int64           `json:"event_id"`
	PlayerID    *string         `json:"player_id"`
	Floor       *int            `json:"floor"`
	GameEventID string          `json:"game_event_id"`
	IsAncient   bool            `json:"is_ancient"`
	Options     []EventOption   `json:"options"`
	Status      string          `json:"status"`
	OptionProbs json.RawMessage `json:"option_probs,omitempty"`
}

// ListEventEvaluations は、セッションのイベントの選択肢の評価を event の id の順に返す。
// イベントと選択肢は payload から取る。payload の deck などは返さない (1 件が数 KB あるため)。
// ancient_options_offered (エンシェントだけを送っていた mod) の payload には is_ancient が無いので、event_type から決める。
func (s *Store) ListEventEvaluations(ctx context.Context, sessionID string) ([]EventEvaluationView, error) {
	rows, err := s.db.QueryContext(ctx, `
		SELECT e.id, e.player_id, e.floor,
		       COALESCE(json_extract(e.payload_json, '$.event_id'), ''),
		       e.event_type = 'ancient_options_offered' OR COALESCE(json_extract(e.payload_json, '$.is_ancient'), 0),
		       COALESCE(json_extract(e.payload_json, '$.options'), '[]'),
		       v.status, v.option_probs_json
		FROM event_evaluations v JOIN events e ON e.id = v.event_id
		WHERE e.session_id = ?
		ORDER BY e.id`, sessionID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []EventEvaluationView{}
	for rows.Next() {
		var v EventEvaluationView
		var player sql.NullString
		var floor sql.NullInt64
		var options string
		var probs sql.NullString
		if err := rows.Scan(&v.EventID, &player, &floor, &v.GameEventID, &v.IsAncient, &options, &v.Status, &probs); err != nil {
			return nil, err
		}
		if player.Valid {
			v.PlayerID = &player.String
		}
		if floor.Valid {
			f := int(floor.Int64)
			v.Floor = &f
		}
		// payload は mod が送った値で、mod のバージョンによって形が違うことがある。読めないときは空にして、評価の status だけを返す
		if json.Unmarshal([]byte(options), &v.Options) != nil || v.Options == nil {
			v.Options = []EventOption{}
		}
		if probs.Valid {
			v.OptionProbs = json.RawMessage(probs.String)
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

// ShopEntry は、評価の表示に使うショップの商品の最小限の値 (docs/spec/api.md「GET /api/sessions/{id}」)。
// Kind は card・relic・potion・card_removal。種類に合わない ID は nil。
type ShopEntry struct {
	Kind         string  `json:"kind"`
	CardID       *string `json:"card_id"`
	UpgradeLevel int     `json:"upgrade_level"`
	Enchanted    bool    `json:"enchanted"`
	RelicID      *string `json:"relic_id"`
	PotionID     *string `json:"potion_id"`
	Cost         int     `json:"cost"`
	IsStocked    bool    `json:"is_stocked"`
	EnoughGold   bool    `json:"enough_gold"`
}

// ShopEvaluationView は、GET /api/sessions/{id} の shop_evaluations の 1 要素。
type ShopEvaluationView struct {
	EventID    int64           `json:"event_id"`
	PlayerID   *string         `json:"player_id"`
	Floor      *int            `json:"floor"`
	Entries    []ShopEntry     `json:"entries"`
	Status     string          `json:"status"`
	EntryProbs json.RawMessage `json:"entry_probs,omitempty"`
	LeaveProb  *float64        `json:"leave_prob,omitempty"`
}

// ListShopEvaluations は、セッションのショップの評価を event の id の順に返す。
// 品ぞろえは shop_offered の payload から取る。payload の deck などは返さない (1 件が数 KB あるため)。
func (s *Store) ListShopEvaluations(ctx context.Context, sessionID string) ([]ShopEvaluationView, error) {
	rows, err := s.db.QueryContext(ctx, `
		SELECT e.id, e.player_id, e.floor, COALESCE(json_extract(e.payload_json, '$.entries'), '[]'),
		       v.status, v.entry_probs_json, v.leave_prob
		FROM shop_evaluations v JOIN events e ON e.id = v.event_id
		WHERE e.session_id = ?
		ORDER BY e.id`, sessionID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []ShopEvaluationView{}
	for rows.Next() {
		var v ShopEvaluationView
		var player sql.NullString
		var floor sql.NullInt64
		var entries string
		var probs sql.NullString
		var leave sql.NullFloat64
		if err := rows.Scan(&v.EventID, &player, &floor, &entries, &v.Status, &probs, &leave); err != nil {
			return nil, err
		}
		if player.Valid {
			v.PlayerID = &player.String
		}
		if floor.Valid {
			f := int(floor.Int64)
			v.Floor = &f
		}
		var raw []struct {
			Kind       string `json:"kind"`
			Cost       int    `json:"cost"`
			IsStocked  bool   `json:"is_stocked"`
			EnoughGold bool   `json:"enough_gold"`
			Card       *struct {
				CardID       string          `json:"card_id"`
				UpgradeLevel int             `json:"upgrade_level"`
				Enchantment  json.RawMessage `json:"enchantment"`
			} `json:"card"`
			Relic *struct {
				RelicID string `json:"relic_id"`
			} `json:"relic"`
			PotionID *string `json:"potion_id"`
		}
		// payload は mod が送った値で、mod のバージョンによって形が違うことがある。読めないときは空にして、評価の status だけを返す
		if json.Unmarshal([]byte(entries), &raw) != nil {
			raw = nil
		}
		v.Entries = make([]ShopEntry, len(raw))
		for i, r := range raw {
			e := ShopEntry{Kind: r.Kind, Cost: r.Cost, IsStocked: r.IsStocked, EnoughGold: r.EnoughGold, PotionID: r.PotionID}
			if r.Card != nil {
				e.CardID, e.UpgradeLevel = &r.Card.CardID, r.Card.UpgradeLevel
				e.Enchanted = len(r.Card.Enchantment) > 0 && string(r.Card.Enchantment) != "null"
			}
			if r.Relic != nil {
				e.RelicID = &r.Relic.RelicID
			}
			v.Entries[i] = e
		}
		if probs.Valid {
			v.EntryProbs = json.RawMessage(probs.String)
		}
		if leave.Valid {
			v.LeaveProb = &leave.Float64
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

// CardSelectEvaluationView は、GET /api/sessions/{id} の card_select_evaluations の 1 要素。
// Method は画面を開いたゲームの CardSelectCmd のメソッド名、PromptKey は画面の説明文のキー。
type CardSelectEvaluationView struct {
	EventID   int64           `json:"event_id"`
	PlayerID  *string         `json:"player_id"`
	Floor     *int            `json:"floor"`
	Method    string          `json:"method"`
	PromptKey *string         `json:"prompt_key"`
	Options   []OfferedCard   `json:"options"`
	Status    string          `json:"status"`
	CardProbs json.RawMessage `json:"card_probs,omitempty"`
	SkipProb  *float64        `json:"skip_prob,omitempty"`
}

// ListCardSelectEvaluations は、セッションのカードを選ぶ画面の評価を event の id の順に返す。
// 画面の目的と選択肢は card_select_offered の payload から取る。payload の deck などは返さない (1 件が数 KB あるため)。
func (s *Store) ListCardSelectEvaluations(ctx context.Context, sessionID string) ([]CardSelectEvaluationView, error) {
	rows, err := s.db.QueryContext(ctx, `
		SELECT e.id, e.player_id, e.floor, COALESCE(json_extract(e.payload_json, '$.method'), ''),
		       json_extract(e.payload_json, '$.prompt_key'), COALESCE(json_extract(e.payload_json, '$.options'), '[]'),
		       v.status, v.card_probs_json, v.skip_prob
		FROM card_select_evaluations v JOIN events e ON e.id = v.event_id
		WHERE e.session_id = ?
		ORDER BY e.id`, sessionID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []CardSelectEvaluationView{}
	for rows.Next() {
		var v CardSelectEvaluationView
		var player, promptKey, probs sql.NullString
		var floor sql.NullInt64
		var options string
		var skip sql.NullFloat64
		if err := rows.Scan(&v.EventID, &player, &floor, &v.Method, &promptKey, &options, &v.Status, &probs, &skip); err != nil {
			return nil, err
		}
		if player.Valid {
			v.PlayerID = &player.String
		}
		if floor.Valid {
			f := int(floor.Int64)
			v.Floor = &f
		}
		if promptKey.Valid {
			v.PromptKey = &promptKey.String
		}
		var raw []struct {
			Card struct {
				CardID       string          `json:"card_id"`
				UpgradeLevel int             `json:"upgrade_level"`
				Enchantment  json.RawMessage `json:"enchantment"`
			} `json:"card"`
		}
		// payload は mod が送った値で、mod のバージョンによって形が違うことがある。読めないときは空にして、評価の status だけを返す
		if json.Unmarshal([]byte(options), &raw) != nil {
			raw = nil
		}
		v.Options = make([]OfferedCard, len(raw))
		for i, r := range raw {
			v.Options[i] = OfferedCard{CardID: r.Card.CardID, UpgradeLevel: r.Card.UpgradeLevel,
				Enchanted: len(r.Card.Enchantment) > 0 && string(r.Card.Enchantment) != "null"}
		}
		if probs.Valid {
			v.CardProbs = json.RawMessage(probs.String)
		}
		if skip.Valid {
			v.SkipProb = &skip.Float64
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

// SessionsWithPendingEvaluations は、評価する event のうち評価していないものが残っているセッションを、作った順に返す。
func (s *Store) SessionsWithPendingEvaluations(ctx context.Context) ([]string, error) {
	rows, err := s.db.QueryContext(ctx, `
		SELECT s.id FROM sessions s
		WHERE EXISTS (SELECT 1 FROM events e WHERE e.session_id = s.id AND `+pendingEvaluation+`)
		ORDER BY s.created_at, s.id`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	ids := []string{}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}
