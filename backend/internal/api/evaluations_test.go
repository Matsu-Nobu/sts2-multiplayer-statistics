package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"sync"
	"testing"

	"github.com/Matsu-Nobu/sts2-multiplayer-statistics/backend/internal/store"
)

// fakeEvaluator は評価サーバーの代わり。受け取った要求を記録し、fail が true なら失敗を返す。
type fakeEvaluator struct {
	mu    sync.Mutex
	calls [][]int64
	fail  bool
}

func (f *fakeEvaluator) Evaluate(_ context.Context, gameVersion *string, targets []store.EvaluationTarget) ([]store.Evaluation, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	ids := []int64{}
	evals := []store.Evaluation{}
	for _, o := range targets {
		ids = append(ids, o.ID)
		evals = append(evals, store.Evaluation{EventID: o.ID, EventType: o.EventType, Status: "ok:" + *gameVersion})
	}
	f.calls = append(f.calls, ids)
	if f.fail {
		return nil, errors.New("evaluator unavailable")
	}
	return evals, nil
}

func offeredEvent(uuid string) map[string]any {
	return map[string]any{
		"event_uuid": uuid, "event_type": "card_reward_offered", "occurred_at": "2026-11-26T00:00:00Z",
		"player_id": "76561199000000000", "floor": 2, "payload": map[string]any{"character_id": "FOOL"},
	}
}

func eventOptionsEvent(uuid string) map[string]any {
	return map[string]any{
		"event_uuid": uuid, "event_type": "event_options_offered", "occurred_at": "2026-11-26T00:00:00Z",
		"player_id": "76561199000000000", "floor": 1,
		"payload": map[string]any{"character_id": "FOOL", "event_id": "NEOW", "is_ancient": true,
			"options": []any{map[string]any{"text_key": "NEOW.pages.INITIAL.options.LOST_COFFER", "relic_id": "LOST_COFFER", "is_locked": false}}},
	}
}

func selectEvent(uuid string) map[string]any {
	return map[string]any{
		"event_uuid": uuid, "event_type": "card_select_offered", "occurred_at": "2026-11-26T00:00:00Z",
		"player_id": "76561199000000000", "floor": 6,
		"payload": map[string]any{"character_id": "FOOL", "method": "FromDeckForUpgrade", "options": []any{map[string]any{"card": map[string]any{"card_id": "STRIKE_FOOL"}}}},
	}
}

func shopEvent(uuid string) map[string]any {
	return map[string]any{
		"event_uuid": uuid, "event_type": "shop_offered", "occurred_at": "2026-11-26T00:00:00Z",
		"player_id": "76561199000000000", "floor": 5,
		"payload": map[string]any{"character_id": "FOOL", "entries": []any{map[string]any{"kind": "card_removal", "cost": 75, "is_stocked": true, "enough_gold": true}}},
	}
}

func otherEvent(uuid string) map[string]any {
	return map[string]any{"event_uuid": uuid, "event_type": "floor_snapshot", "occurred_at": "2026-11-26T00:00:00Z",
		"floor": 2, "payload": map[string]any{"floor": 2, "players": []any{}}}
}

func postEventsAndWait(t *testing.T, srv *Server, id, token string, events ...map[string]any) {
	t.Helper()
	res := do(t, srv, http.MethodPost, "/sessions/"+id+"/events", token, events)
	if res.StatusCode != http.StatusNoContent {
		t.Fatalf("post events status=%d", res.StatusCode)
	}
	srv.warming.Wait()
}

func evaluationStatuses(t *testing.T, st *store.Store) map[int64]string {
	t.Helper()
	rows, err := st.DB().Query(`SELECT event_id, status FROM card_reward_evaluations
		UNION ALL SELECT event_id, status FROM event_evaluations
		UNION ALL SELECT event_id, status FROM shop_evaluations
		UNION ALL SELECT event_id, status FROM card_select_evaluations`)
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	out := map[int64]string{}
	for rows.Next() {
		var id int64
		var status string
		if err := rows.Scan(&id, &status); err != nil {
			t.Fatal(err)
		}
		out[id] = status
	}
	return out
}

func TestPostEvents_Evaluates(t *testing.T) {
	t.Run("card_reward_offered を保存したら、セッションの全件を評価して保存する", func(t *testing.T) {
		srv, st := newTestServer(t)
		ev := &fakeEvaluator{}
		srv.Evaluator = ev
		id, token := createSession(t, srv)
		postEventsAndWait(t, srv, id, token, offeredEvent("a"), otherEvent("snap"))
		postEventsAndWait(t, srv, id, token, offeredEvent("b"))

		if len(ev.calls) != 2 || len(ev.calls[0]) != 1 || len(ev.calls[1]) != 2 {
			t.Fatalf("calls = %v", ev.calls)
		}
		got := evaluationStatuses(t, st)
		if len(got) != 2 || got[ev.calls[1][0]] != "ok:"+testGameVersion || got[ev.calls[1][1]] != "ok:"+testGameVersion {
			t.Fatalf("evaluations = %v", got)
		}
	})

	t.Run("card_reward_offered が無いバッチと、重複して届いた card_reward_offered では評価しない", func(t *testing.T) {
		srv, _ := newTestServer(t)
		ev := &fakeEvaluator{}
		srv.Evaluator = ev
		id, token := createSession(t, srv)
		postEventsAndWait(t, srv, id, token, otherEvent("snap"))
		postEventsAndWait(t, srv, id, token, offeredEvent("a"))
		postEventsAndWait(t, srv, id, token, offeredEvent("a"))
		if len(ev.calls) != 1 {
			t.Fatalf("calls = %v", ev.calls)
		}
	})

	t.Run("評価に失敗したら、次の card_reward_offered のときに評価していない event をまとめて送り直す", func(t *testing.T) {
		srv, st := newTestServer(t)
		ev := &fakeEvaluator{fail: true}
		srv.Evaluator = ev
		id, token := createSession(t, srv)
		postEventsAndWait(t, srv, id, token, offeredEvent("a"))
		if got := evaluationStatuses(t, st); len(got) != 0 {
			t.Fatalf("evaluations after failure = %v", got)
		}
		ev.fail = false
		postEventsAndWait(t, srv, id, token, offeredEvent("b"))
		if len(ev.calls) != 2 || len(ev.calls[1]) != 2 {
			t.Fatalf("calls = %v", ev.calls)
		}
		if got := evaluationStatuses(t, st); len(got) != 2 {
			t.Fatalf("evaluations = %v", got)
		}
	})

	t.Run("event_options_offered を保存しても、カード報酬と一緒に全件を評価して保存する", func(t *testing.T) {
		srv, st := newTestServer(t)
		ev := &fakeEvaluator{}
		srv.Evaluator = ev
		id, token := createSession(t, srv)
		postEventsAndWait(t, srv, id, token, offeredEvent("a"))
		postEventsAndWait(t, srv, id, token, eventOptionsEvent("b"))

		if len(ev.calls) != 2 || len(ev.calls[1]) != 2 {
			t.Fatalf("calls = %v", ev.calls)
		}
		var n int
		if err := st.DB().QueryRow(`SELECT COUNT(*) FROM event_evaluations WHERE event_id = ?`, ev.calls[1][1]).Scan(&n); err != nil || n != 1 {
			t.Fatalf("event_evaluations rows = %d, err = %v", n, err)
		}
	})

	t.Run("shop_offered を保存しても、ほかの event と一緒に全件を評価して保存する", func(t *testing.T) {
		srv, st := newTestServer(t)
		ev := &fakeEvaluator{}
		srv.Evaluator = ev
		id, token := createSession(t, srv)
		postEventsAndWait(t, srv, id, token, offeredEvent("a"))
		postEventsAndWait(t, srv, id, token, shopEvent("b"))
		if len(ev.calls) != 2 || len(ev.calls[1]) != 2 {
			t.Fatalf("calls = %v", ev.calls)
		}
		var n int
		if err := st.DB().QueryRow(`SELECT COUNT(*) FROM shop_evaluations WHERE event_id = ?`, ev.calls[1][1]).Scan(&n); err != nil || n != 1 {
			t.Fatalf("shop_evaluations rows = %d, err = %v", n, err)
		}
	})

	t.Run("評価サーバーが設定されていなければ評価しない", func(t *testing.T) {
		srv, st := newTestServer(t)
		id, token := createSession(t, srv)
		postEventsAndWait(t, srv, id, token, offeredEvent("a"), eventOptionsEvent("b"), shopEvent("c"), selectEvent("d"))
		if got := evaluationStatuses(t, st); len(got) != 0 {
			t.Fatalf("evaluations = %v", got)
		}
	})
}

func TestGetSession_Evaluations(t *testing.T) {
	t.Run("保存した評価を返す", func(t *testing.T) {
		srv, _ := newTestServer(t)
		srv.Evaluator = &fakeEvaluator{}
		id, token := createSession(t, srv)
		postEventsAndWait(t, srv, id, token, offeredEvent("a"), eventOptionsEvent("b"), shopEvent("c"), selectEvent("d"))
		var doc sessionDoc
		decodeJSON(t, do(t, srv, http.MethodGet, "/api/sessions/"+id, "", nil), &doc)
		if len(doc.CardRewardEvaluations) != 1 || doc.CardRewardEvaluations[0].Status != "ok:"+testGameVersion ||
			*doc.CardRewardEvaluations[0].Floor != 2 {
			t.Fatalf("card_reward_evaluations = %+v", doc.CardRewardEvaluations)
		}
		if len(doc.EventEvaluations) != 1 || doc.EventEvaluations[0].GameEventID != "NEOW" || !doc.EventEvaluations[0].IsAncient ||
			*doc.EventEvaluations[0].Options[0].RelicID != "LOST_COFFER" || *doc.EventEvaluations[0].Floor != 1 {
			t.Fatalf("event_evaluations = %+v", doc.EventEvaluations)
		}
		if len(doc.ShopEvaluations) != 1 || doc.ShopEvaluations[0].Entries[0].Kind != "card_removal" || *doc.ShopEvaluations[0].Floor != 5 {
			t.Fatalf("shop_evaluations = %+v", doc.ShopEvaluations)
		}
		if len(doc.CardSelectEvaluations) != 1 || doc.CardSelectEvaluations[0].Method != "FromDeckForUpgrade" || doc.CardSelectEvaluations[0].Options[0].CardID != "STRIKE_FOOL" {
			t.Fatalf("card_select_evaluations = %+v", doc.CardSelectEvaluations)
		}
	})

	t.Run("評価が無いセッションは空の配列を返す", func(t *testing.T) {
		srv, _ := newTestServer(t)
		id, _ := createSession(t, srv)
		res := do(t, srv, http.MethodGet, "/api/sessions/"+id, "", nil)
		var raw map[string]json.RawMessage
		decodeJSON(t, res, &raw)
		if string(raw["card_reward_evaluations"]) != "[]" || string(raw["event_evaluations"]) != "[]" || string(raw["shop_evaluations"]) != "[]" ||
			string(raw["card_select_evaluations"]) != "[]" {
			t.Fatalf("card_reward_evaluations = %s, event_evaluations = %s", raw["card_reward_evaluations"], raw["event_evaluations"])
		}
	})
}

func TestEvaluatePending(t *testing.T) {
	t.Run("評価が欠けたセッションだけを評価し、評価済みのセッションは送らない", func(t *testing.T) {
		srv, st := newTestServer(t)
		ev := &fakeEvaluator{}
		srv.Evaluator = ev
		done, doneToken := createSession(t, srv)
		postEventsAndWait(t, srv, done, doneToken, offeredEvent("done-a"))
		ev.fail = true
		pending, pendingToken := createSession(t, srv)
		postEventsAndWait(t, srv, pending, pendingToken, offeredEvent("pending-a"), eventOptionsEvent("pending-b"))
		ev.fail = false
		ev.calls = nil

		n, err := srv.EvaluatePending(t.Context())

		if err != nil || n != 1 {
			t.Fatalf("sessions=%d err=%v", n, err)
		}
		if len(ev.calls) != 1 || len(ev.calls[0]) != 2 {
			t.Fatalf("calls = %v", ev.calls)
		}
		if got := evaluationStatuses(t, st); len(got) != 3 {
			t.Fatalf("evaluations = %v", got)
		}
	})

	t.Run("評価が欠けたセッションが無ければ評価サーバーを呼ばない", func(t *testing.T) {
		srv, _ := newTestServer(t)
		ev := &fakeEvaluator{}
		srv.Evaluator = ev
		id, token := createSession(t, srv)
		postEventsAndWait(t, srv, id, token, offeredEvent("a"))
		ev.calls = nil

		n, err := srv.EvaluatePending(t.Context())

		if err != nil || n != 0 || len(ev.calls) != 0 {
			t.Fatalf("sessions=%d err=%v calls=%v", n, err, ev.calls)
		}
	})

	t.Run("評価サーバーが設定されていなければ何もしない", func(t *testing.T) {
		srv, _ := newTestServer(t)

		n, err := srv.EvaluatePending(t.Context())

		if err != nil || n != 0 {
			t.Fatalf("sessions=%d err=%v", n, err)
		}
	})
}
