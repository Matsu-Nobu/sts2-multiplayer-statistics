package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"time"
)

// EventInput is the payload accepted by InsertEvent. Combat context fields
// (CombatIndex / TurnNumber / Sequence) are nullable: turn-scoped events set
// them, run/floor-scoped events leave them nil.
type EventInput struct {
	EventUUID   string
	SessionID   string
	PlayerID    *string
	EventType   string
	OccurredAt  string
	Floor       *int
	CombatIndex *int
	TurnNumber  *int
	Sequence    *int
	Payload     json.RawMessage
}

// InsertEvent inserts an event. Duplicates by event_uuid are silently ignored.
// Returns whether a new row was actually inserted.
// floor_snapshot は、同じセッションの同じ階で最後のもの 1 件だけを残す (docs/spec/api.md「floor_snapshot」)。
func (s *Store) InsertEvent(ctx context.Context, in EventInput) (inserted bool, err error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return false, err
	}
	defer tx.Rollback()

	now := time.Now().UTC().Format(time.RFC3339)
	res, err := tx.ExecContext(ctx, `
		INSERT OR IGNORE INTO events
			(event_uuid, session_id, player_id, event_type, occurred_at, received_at,
			 floor, combat_index, turn_number, sequence, payload_json)
		VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
	`,
		in.EventUUID, in.SessionID, in.PlayerID, in.EventType, in.OccurredAt, now,
		in.Floor, in.CombatIndex, in.TurnNumber, in.Sequence,
		string(in.Payload),
	)
	if err != nil {
		return false, err
	}
	n, err := res.RowsAffected()
	if err != nil {
		return false, err
	}
	if n > 0 && in.EventType == "floor_snapshot" {
		// 並べる順は ListEvents が同じ階から 1 件を選ぶ順と同じにする。
		// 届いた記録の方が前になるときは、届いた記録が消える。
		if _, err := tx.ExecContext(ctx, `
			DELETE FROM events WHERE id IN (
				SELECT id FROM (
					SELECT id, ROW_NUMBER() OVER (ORDER BY occurred_at DESC, sequence DESC, id DESC) AS snapshot_rank
					FROM events
					WHERE session_id = ? AND event_type = 'floor_snapshot'
					  AND json_extract(payload_json, '$.floor') IS json_extract(?, '$.floor')
				) WHERE snapshot_rank > 1
			)
		`, in.SessionID, string(in.Payload)); err != nil {
			return false, err
		}
	}
	return n > 0, tx.Commit()
}

// ListEvents returns all events for a session ordered by combat context first
// (NULL combat_index sorts last), then turn_number / sequence / id for total
// ordering. Each element is a JSON object containing the request shape plus
// received_at and the optional combat context fields.
// floor_snapshot は、payload の floor ごとに最後に届いた 1 件だけを返す (docs/spec/api.md「floor_snapshot」)。
// 最後とは occurred_at・sequence・id の順で最大のもので、web が同じ階の記録から選ぶものと同じである。
// 評価する event (card_reward_offered・event_options_offered・ancient_options_offered・shop_offered・card_select_offered) は web が使わず 1 件が数 KB あるので返さない (docs/spec/api.md「card_reward_offered」)。
func (s *Store) ListEvents(ctx context.Context, sessionID string) ([]json.RawMessage, error) {
	rows, err := s.db.QueryContext(ctx, `
		WITH ranked AS (
			SELECT *, CASE WHEN event_type = 'floor_snapshot' THEN ROW_NUMBER() OVER (
				PARTITION BY event_type, json_extract(payload_json, '$.floor')
				ORDER BY occurred_at DESC, sequence DESC, id DESC) END AS snapshot_rank
			FROM events
			WHERE session_id = ? AND event_type NOT IN ('card_reward_offered', 'event_options_offered', 'ancient_options_offered', 'shop_offered', 'card_select_offered')
		)
		SELECT event_uuid, event_type, occurred_at, received_at, player_id,
		       floor, combat_index, turn_number, sequence, payload_json
		FROM ranked
		WHERE snapshot_rank IS NULL OR snapshot_rank = 1
		ORDER BY
			(combat_index IS NULL),     -- non-combat events go to the end inside same occurred_at
			combat_index,
			turn_number,
			sequence,
			occurred_at,
			id
	`, sessionID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var out []json.RawMessage
	for rows.Next() {
		var (
			uuid, etype, occ, recv   string
			player                   sql.NullString
			floor, combat, turn, seq sql.NullInt64
			payload                  string
		)
		if err := rows.Scan(&uuid, &etype, &occ, &recv, &player,
			&floor, &combat, &turn, &seq, &payload); err != nil {
			return nil, err
		}
		obj := map[string]any{
			"event_uuid":  uuid,
			"event_type":  etype,
			"occurred_at": occ,
			"received_at": recv,
			"payload":     json.RawMessage(payload),
		}
		if player.Valid {
			obj["player_id"] = player.String
		}
		if floor.Valid {
			obj["floor"] = floor.Int64
		}
		if combat.Valid {
			obj["combat_index"] = combat.Int64
		}
		if turn.Valid {
			obj["turn_number"] = turn.Int64
		}
		if seq.Valid {
			obj["sequence"] = seq.Int64
		}
		raw, err := json.Marshal(obj)
		if err != nil {
			return nil, err
		}
		out = append(out, raw)
	}
	return out, rows.Err()
}
