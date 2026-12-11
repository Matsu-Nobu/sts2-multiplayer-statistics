package store

import (
	"context"
	"encoding/json"
	"reflect"
	"testing"
	"time"
)

func offerInput(session, uuid string, floor int, payload string) EventInput {
	player := "76561190000000001"
	return EventInput{
		EventUUID: uuid, SessionID: session, PlayerID: &player, EventType: "card_reward_offered",
		OccurredAt: "2026-11-26T00:00:00Z", Floor: &floor, Payload: json.RawMessage(payload),
	}
}

// ancientInput は、エンシェントだけを送っていた mod の ancient_options_offered。
func ancientInput(session, uuid string, floor int, payload string) EventInput {
	in := offerInput(session, uuid, floor, payload)
	in.EventType = "ancient_options_offered"
	return in
}

func eventOptionsInput(session, uuid string, floor int, payload string) EventInput {
	in := offerInput(session, uuid, floor, payload)
	in.EventType = "event_options_offered"
	return in
}

func selectInput(session, uuid string, floor int, payload string) EventInput {
	in := offerInput(session, uuid, floor, payload)
	in.EventType = "card_select_offered"
	return in
}

func shopInput(session, uuid string, floor int, payload string) EventInput {
	in := offerInput(session, uuid, floor, payload)
	in.EventType = "shop_offered"
	return in
}

func mustInsert(t *testing.T, st *Store, in EventInput) {
	t.Helper()
	if _, err := st.InsertEvent(context.Background(), in); err != nil {
		t.Fatalf("insert %s: %v", in.EventUUID, err)
	}
}

func TestEvaluationTargets(t *testing.T) {
	ctx := context.Background()

	t.Run("評価していない event があれば、評価済みも含めて保存した順に全件を返す", func(t *testing.T) {
		st := openTestStore(t, "s1", "s2")
		mustInsert(t, st, offerInput("s1", "a", 2, `{"n":1}`))
		mustInsert(t, st, offerInput("s2", "other-session", 2, `{"n":9}`))
		mustInsert(t, st, snapshotInput("s1", "snap", "2026-11-26T00:00:00Z", 2))
		mustInsert(t, st, offerInput("s1", "b", 3, `{"n":2}`))
		_, first, err := st.EvaluationTargets(ctx, "s1")
		if err != nil {
			t.Fatal(err)
		}
		if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: first[0].ID, EventType: EventCardRewardOffered, Status: "ok"}}, time.Now()); err != nil {
			t.Fatal(err)
		}

		_, offers, err := st.EvaluationTargets(ctx, "s1")
		if err != nil {
			t.Fatal(err)
		}
		if len(offers) != 2 || string(offers[0].Payload) != `{"n":1}` || string(offers[1].Payload) != `{"n":2}` {
			t.Fatalf("offers = %+v", offers)
		}
		if *offers[1].Floor != 3 || *offers[1].PlayerID != "76561190000000001" {
			t.Errorf("floor/player = %v %v", *offers[1].Floor, *offers[1].PlayerID)
		}
	})

	t.Run("すべて評価済みなら何も返さない", func(t *testing.T) {
		st := openTestStore(t, "s1")
		mustInsert(t, st, offerInput("s1", "a", 2, `{}`))
		_, offers, _ := st.EvaluationTargets(ctx, "s1")
		if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: offers[0].ID, EventType: EventCardRewardOffered, Status: "ok"}}, time.Now()); err != nil {
			t.Fatal(err)
		}
		_, offers, err := st.EvaluationTargets(ctx, "s1")
		if err != nil || offers != nil {
			t.Fatalf("offers = %+v, err = %v", offers, err)
		}
	})

	t.Run("エンシェントの event も、種類を付けてカード報酬と保存した順に返す", func(t *testing.T) {
		st := openTestStore(t, "s1")
		mustInsert(t, st, ancientInput("s1", "a", 1, `{"n":1}`))
		mustInsert(t, st, offerInput("s1", "b", 2, `{"n":2}`))
		_, targets, err := st.EvaluationTargets(ctx, "s1")
		if err != nil {
			t.Fatal(err)
		}
		if len(targets) != 2 || targets[0].EventType != EventAncientOptionsOffered || targets[1].EventType != EventCardRewardOffered {
			t.Fatalf("targets = %+v", targets)
		}
	})

	t.Run("評価していないのがエンシェントの event だけでも、全件を返す", func(t *testing.T) {
		st := openTestStore(t, "s1")
		mustInsert(t, st, offerInput("s1", "a", 2, `{}`))
		_, targets, _ := st.EvaluationTargets(ctx, "s1")
		if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: targets[0].ID, EventType: EventCardRewardOffered, Status: "ok"}}, time.Now()); err != nil {
			t.Fatal(err)
		}
		mustInsert(t, st, ancientInput("s1", "b", 1, `{}`))
		_, targets, err := st.EvaluationTargets(ctx, "s1")
		if err != nil || len(targets) != 2 {
			t.Fatalf("targets = %+v, err = %v", targets, err)
		}
		if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: targets[1].ID, EventType: EventAncientOptionsOffered, Status: "ok"}}, time.Now()); err != nil {
			t.Fatal(err)
		}
		if _, targets, err = st.EvaluationTargets(ctx, "s1"); err != nil || targets != nil {
			t.Fatalf("after both evaluated: targets = %+v, err = %v", targets, err)
		}
	})

	t.Run("セッションのゲームのバージョンを返す", func(t *testing.T) {
		st := openTestStore(t)
		v := "v0.114.0"
		if err := st.CreateSession(ctx, CreateSessionInput{ID: "s1", WriteToken: "t", GameVersion: &v}); err != nil {
			t.Fatal(err)
		}
		mustInsert(t, st, offerInput("s1", "a", 2, `{}`))
		got, _, err := st.EvaluationTargets(ctx, "s1")
		if err != nil || got == nil || *got != v {
			t.Fatalf("game version = %v, err = %v", got, err)
		}
	})
}

func TestInsertEvaluations(t *testing.T) {
	ctx := context.Background()
	st := openTestStore(t, "s1")
	mustInsert(t, st, offerInput("s1", "a", 2, `{}`))
	mustInsert(t, st, offerInput("s1", "b", 2, `{}`))
	_, offers, _ := st.EvaluationTargets(ctx, "s1")
	model, value := "fool_ema_v24181", -0.32
	at := time.Date(2026, 11, 26, 12, 0, 0, 0, time.UTC)
	err := st.InsertEvaluations(ctx, []Evaluation{
		{EventID: offers[0].ID, EventType: EventCardRewardOffered, Status: "ok", Model: &model, Value: &value,
			CardProbs: json.RawMessage(`[0.1,0.9]`), AlternativeProbs: json.RawMessage(`{"Skip":0}`)},
		{EventID: offers[1].ID, EventType: EventCardRewardOffered, Status: "unknown_card", Model: &model},
	}, at)
	if err != nil {
		t.Fatal(err)
	}
	// 保存済みの結果は上書きしない
	if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: offers[0].ID, EventType: EventCardRewardOffered, Status: "unsupported_version"}}, at); err != nil {
		t.Fatal(err)
	}

	type row struct {
		Status                  string
		Model                   *string
		Value                   *float64
		CardProbs, AltProbs, At *string
	}
	read := func(id int64) row {
		var r row
		err := st.DB().QueryRow(`SELECT status, model, value, card_probs_json, alternative_probs_json, evaluated_at
			FROM card_reward_evaluations WHERE event_id = ?`, id).Scan(&r.Status, &r.Model, &r.Value, &r.CardProbs, &r.AltProbs, &r.At)
		if err != nil {
			t.Fatal(err)
		}
		return r
	}
	s := func(v string) *string { return &v }
	if got, want := read(offers[0].ID), (row{"ok", &model, &value, s(`[0.1,0.9]`), s(`{"Skip":0}`), s("2026-11-26T12:00:00Z")}); !reflect.DeepEqual(got, want) {
		t.Errorf("ok row = %+v", got)
	}
	if got, want := read(offers[1].ID), (row{"unknown_card", &model, nil, nil, nil, s("2026-11-26T12:00:00Z")}); !reflect.DeepEqual(got, want) {
		t.Errorf("unknown_card row = %+v", got)
	}

	t.Run("エンシェントの評価は event_evaluations に保存する", func(t *testing.T) {
		mustInsert(t, st, ancientInput("s1", "c", 1, `{}`))
		_, targets, _ := st.EvaluationTargets(ctx, "s1")
		id := targets[2].ID
		if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: id, EventType: EventAncientOptionsOffered, Status: "ok",
			Model: &model, Value: &value, OptionProbs: json.RawMessage(`[0.2,null,0.8]`)}}, at); err != nil {
			t.Fatal(err)
		}
		var status, probs, evaluatedAt string
		err := st.DB().QueryRow(`SELECT status, option_probs_json, evaluated_at FROM event_evaluations WHERE event_id = ?`, id).
			Scan(&status, &probs, &evaluatedAt)
		if err != nil || status != "ok" || probs != `[0.2,null,0.8]` || evaluatedAt != "2026-11-26T12:00:00Z" {
			t.Fatalf("row = %s %s %s, err = %v", status, probs, evaluatedAt, err)
		}
		var n int
		if err := st.DB().QueryRow(`SELECT COUNT(*) FROM card_reward_evaluations WHERE event_id = ?`, id).Scan(&n); err != nil || n != 0 {
			t.Fatalf("card_reward_evaluations rows for the ancient event = %d, err = %v", n, err)
		}
	})

	t.Run("ショップの評価は shop_evaluations に保存する", func(t *testing.T) {
		mustInsert(t, st, shopInput("s1", "shop", 5, `{}`))
		_, targets, _ := st.EvaluationTargets(ctx, "s1")
		id := targets[len(targets)-1].ID
		leave := 0.25
		if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: id, EventType: EventShopOffered, Status: "ok",
			EntryProbs: json.RawMessage(`[0.75,null]`), LeaveProb: &leave}}, at); err != nil {
			t.Fatal(err)
		}
		var probs string
		var got float64
		if err := st.DB().QueryRow(`SELECT entry_probs_json, leave_prob FROM shop_evaluations WHERE event_id = ?`, id).Scan(&probs, &got); err != nil ||
			probs != `[0.75,null]` || got != 0.25 {
			t.Fatalf("row = %s %v, err = %v", probs, got, err)
		}
	})

	t.Run("知らない種類の評価は保存せずにエラーを返す", func(t *testing.T) {
		if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: offers[0].ID, EventType: "rest_site", Status: "ok"}}, at); err == nil {
			t.Fatal("no error")
		}
	})

	// セッションを消すと、評価も消える
	if _, err := st.DB().Exec(`DELETE FROM sessions WHERE id = 's1'`); err != nil {
		t.Fatal(err)
	}
	var n int
	if err := st.DB().QueryRow(`SELECT (SELECT COUNT(*) FROM card_reward_evaluations) + (SELECT COUNT(*) FROM event_evaluations) + (SELECT COUNT(*) FROM shop_evaluations) + (SELECT COUNT(*) FROM card_select_evaluations)`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("evaluations left = %d, err = %v", n, err)
	}
}

func TestListCardRewardEvaluations(t *testing.T) {
	ctx := context.Background()
	st := openTestStore(t, "s1", "s2")
	mustInsert(t, st, offerInput("s1", "a", 2, `{"offered":[
		{"card_id":"CHO_BARBS","upgrade_level":0,"cost":1,"vars":{}},
		{"card_id":"TWIN_SHOT","upgrade_level":1,"enchantment":{"id":"SHARP","amount":2,"status":"Normal"}}],
		"alternatives":["Skip","REROLL"],"deck":[{"card_id":"STRIKE_FOOL"}]}`))
	mustInsert(t, st, offerInput("s1", "b", 3, `{"offered":[{"card_id":"OPTIMISM","upgrade_level":0}],"alternatives":["Skip"]}`))
	mustInsert(t, st, offerInput("s1", "not-evaluated", 4, `{"offered":[],"alternatives":[]}`))
	mustInsert(t, st, offerInput("s1", "broken", 5, `{"offered":"not an array","alternatives":7}`))
	mustInsert(t, st, offerInput("s2", "other-session", 2, `{"offered":[],"alternatives":[]}`))
	_, s1, _ := st.EvaluationTargets(ctx, "s1")
	_, s2, _ := st.EvaluationTargets(ctx, "s2")
	model, value := "fool_ema_v24181", -0.3
	err := st.InsertEvaluations(ctx, []Evaluation{
		{EventID: s1[0].ID, EventType: EventCardRewardOffered, Status: "ok", Model: &model, Value: &value,
			CardProbs: json.RawMessage(`[0.25,0.7]`), AlternativeProbs: json.RawMessage(`{"Skip":0.04,"REROLL":0.01}`)},
		{EventID: s1[1].ID, EventType: EventCardRewardOffered, Status: "unknown_card", Model: &model},
		{EventID: s1[3].ID, EventType: EventCardRewardOffered, Status: "invalid_payload"},
		{EventID: s2[0].ID, EventType: EventCardRewardOffered, Status: "ok"},
	}, time.Now())
	if err != nil {
		t.Fatal(err)
	}

	got, err := st.ListCardRewardEvaluations(ctx, "s1")
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(got)
	var decoded []map[string]any
	_ = json.Unmarshal(raw, &decoded)
	want := []map[string]any{
		{"event_id": float64(s1[0].ID), "player_id": "76561190000000001", "floor": float64(2),
			"offered": []any{
				map[string]any{"card_id": "CHO_BARBS", "upgrade_level": float64(0), "enchanted": false},
				map[string]any{"card_id": "TWIN_SHOT", "upgrade_level": float64(1), "enchanted": true}},
			"alternatives": []any{"Skip", "REROLL"}, "status": "ok",
			"card_probs": []any{0.25, 0.7}, "alternative_probs": map[string]any{"Skip": 0.04, "REROLL": 0.01}},
		{"event_id": float64(s1[1].ID), "player_id": "76561190000000001", "floor": float64(3),
			"offered":      []any{map[string]any{"card_id": "OPTIMISM", "upgrade_level": float64(0), "enchanted": false}},
			"alternatives": []any{"Skip"}, "status": "unknown_card"},
		// mod のバージョン違いで payload の形が読めない event は、提示されたカードと選択肢を空にして status だけを返す
		{"event_id": float64(s1[3].ID), "player_id": "76561190000000001", "floor": float64(5),
			"offered": []any{}, "alternatives": []any{}, "status": "invalid_payload"},
	}
	if !reflect.DeepEqual(decoded, want) {
		t.Fatalf("got  %s\nwant %v", raw, want)
	}

	t.Run("評価が無いセッションは空の配列", func(t *testing.T) {
		st := openTestStore(t, "s3")
		got, err := st.ListCardRewardEvaluations(ctx, "s3")
		if err != nil || got == nil || len(got) != 0 {
			t.Fatalf("got %v, err %v", got, err)
		}
	})
}

func TestListEventEvaluations(t *testing.T) {
	ctx := context.Background()
	st := openTestStore(t, "s1", "s2")
	mustInsert(t, st, ancientInput("s1", "a", 1, `{"event_id":"NEOW","options":[
		{"text_key":"NEOW.pages.INITIAL.options.LOST_COFFER","is_locked":false,"relic_id":"LOST_COFFER","description_vars":[]},
		{"text_key":"NEOW.pages.INITIAL.options.GOLDEN_PEARL","is_locked":true,"relic_id":"GOLDEN_PEARL"}],
		"deck":[{"card_id":"STRIKE_FOOL"}]}`))
	mustInsert(t, st, eventOptionsInput("s1", "event", 3, `{"event_id":"TRIAL","is_ancient":false,"options":[
		{"text_key":"TRIAL.pages.INITIAL.options.ACCEPT","title":"受ける","is_locked":false},
		{"text_key":"TRIAL.pages.INITIAL.options.REJECT","title":"断る","is_locked":false}]}`))
	mustInsert(t, st, ancientInput("s1", "broken", 18, `{"event_id":"PAEL","options":"not an array"}`))
	mustInsert(t, st, ancientInput("s1", "not-evaluated", 35, `{"event_id":"TANX","options":[]}`))
	mustInsert(t, st, ancientInput("s2", "other-session", 1, `{"event_id":"NEOW","options":[]}`))
	_, s1, _ := st.EvaluationTargets(ctx, "s1")
	_, s2, _ := st.EvaluationTargets(ctx, "s2")
	model, value := "fool_ema_v24181", 1.5
	err := st.InsertEvaluations(ctx, []Evaluation{
		{EventID: s1[0].ID, EventType: EventAncientOptionsOffered, Status: "ok", Model: &model, Value: &value,
			OptionProbs: json.RawMessage(`[1,null]`)},
		{EventID: s1[1].ID, EventType: EventEventOptionsOffered, Status: "ok", OptionProbs: json.RawMessage(`[0.3,0.7]`)},
		{EventID: s1[2].ID, EventType: EventAncientOptionsOffered, Status: "invalid_payload"},
		{EventID: s2[0].ID, EventType: EventAncientOptionsOffered, Status: "ok"},
	}, time.Now())
	if err != nil {
		t.Fatal(err)
	}

	got, err := st.ListEventEvaluations(ctx, "s1")
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(got)
	var decoded []map[string]any
	_ = json.Unmarshal(raw, &decoded)
	want := []map[string]any{
		// ancient_options_offered はエンシェントの評価として返す
		{"event_id": float64(s1[0].ID), "player_id": "76561190000000001", "floor": float64(1), "game_event_id": "NEOW", "is_ancient": true,
			"options": []any{
				map[string]any{"text_key": "NEOW.pages.INITIAL.options.LOST_COFFER", "title": nil, "relic_id": "LOST_COFFER", "is_locked": false},
				map[string]any{"text_key": "NEOW.pages.INITIAL.options.GOLDEN_PEARL", "title": nil, "relic_id": "GOLDEN_PEARL", "is_locked": true}},
			"status": "ok", "option_probs": []any{1.0, nil}},
		{"event_id": float64(s1[1].ID), "player_id": "76561190000000001", "floor": float64(3), "game_event_id": "TRIAL", "is_ancient": false,
			"options": []any{
				map[string]any{"text_key": "TRIAL.pages.INITIAL.options.ACCEPT", "title": "受ける", "relic_id": nil, "is_locked": false},
				map[string]any{"text_key": "TRIAL.pages.INITIAL.options.REJECT", "title": "断る", "relic_id": nil, "is_locked": false}},
			"status": "ok", "option_probs": []any{0.3, 0.7}},
		// mod のバージョン違いで payload の形が読めない event は、選択肢を空にして status だけを返す
		{"event_id": float64(s1[2].ID), "player_id": "76561190000000001", "floor": float64(18), "game_event_id": "PAEL", "is_ancient": true,
			"options": []any{}, "status": "invalid_payload"},
	}
	if !reflect.DeepEqual(decoded, want) {
		t.Fatalf("got  %s\nwant %v", raw, want)
	}

	t.Run("評価が無いセッションは空の配列", func(t *testing.T) {
		st := openTestStore(t, "s3")
		got, err := st.ListEventEvaluations(ctx, "s3")
		if err != nil || got == nil || len(got) != 0 {
			t.Fatalf("got %v, err %v", got, err)
		}
	})
}

func TestListShopEvaluations(t *testing.T) {
	ctx := context.Background()
	st := openTestStore(t, "s1")
	mustInsert(t, st, shopInput("s1", "a", 5, `{"entries":[
		{"kind":"card","cost":75,"is_stocked":true,"enough_gold":true,"card":{"card_id":"TWIN_SHOT","upgrade_level":1,"enchantment":{"id":"SHARP"}}},
		{"kind":"relic","cost":150,"is_stocked":true,"enough_gold":false,"relic":{"relic_id":"MEMBERSHIP_CARD"}},
		{"kind":"potion","cost":50,"is_stocked":false,"enough_gold":true},
		{"kind":"card_removal","cost":75,"is_stocked":true,"enough_gold":true}],"deck":[]}`))
	mustInsert(t, st, shopInput("s1", "broken", 6, `{"entries":"not an array"}`))
	_, s1, _ := st.EvaluationTargets(ctx, "s1")
	leave := 0.1
	err := st.InsertEvaluations(ctx, []Evaluation{
		{EventID: s1[0].ID, EventType: EventShopOffered, Status: "ok", EntryProbs: json.RawMessage(`[0.6,null,null,0.3]`), LeaveProb: &leave},
		{EventID: s1[1].ID, EventType: EventShopOffered, Status: "invalid_payload"},
	}, time.Now())
	if err != nil {
		t.Fatal(err)
	}
	got, err := st.ListShopEvaluations(ctx, "s1")
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(got)
	var decoded []map[string]any
	_ = json.Unmarshal(raw, &decoded)
	entry := func(kind string, card, relic, potion any, up float64, ench bool, cost float64, stocked, enough bool) map[string]any {
		return map[string]any{"kind": kind, "card_id": card, "upgrade_level": up, "enchanted": ench, "relic_id": relic, "potion_id": potion,
			"cost": cost, "is_stocked": stocked, "enough_gold": enough}
	}
	want := []map[string]any{
		{"event_id": float64(s1[0].ID), "player_id": "76561190000000001", "floor": float64(5), "status": "ok",
			"entries": []any{
				entry("card", "TWIN_SHOT", nil, nil, 1, true, 75, true, true),
				entry("relic", nil, "MEMBERSHIP_CARD", nil, 0, false, 150, true, false),
				entry("potion", nil, nil, nil, 0, false, 50, false, true),
				entry("card_removal", nil, nil, nil, 0, false, 75, true, true)},
			"entry_probs": []any{0.6, nil, nil, 0.3}, "leave_prob": 0.1},
		// mod のバージョン違いで payload の形が読めない event は、品ぞろえを空にして status だけを返す
		{"event_id": float64(s1[1].ID), "player_id": "76561190000000001", "floor": float64(6), "status": "invalid_payload", "entries": []any{}},
	}
	if !reflect.DeepEqual(decoded, want) {
		t.Fatalf("got  %s\nwant %v", raw, want)
	}
}

func TestListCardSelectEvaluations(t *testing.T) {
	ctx := context.Background()
	st := openTestStore(t, "s1")
	mustInsert(t, st, selectInput("s1", "a", 6, `{"method":"FromDeckForUpgrade","prompt_table":"card_selection","prompt_key":"TO_UPGRADE",
		"options":[{"deck_index":0,"card":{"card_id":"STRIKE_FOOL","upgrade_level":0},"upgraded":{"card_id":"STRIKE_FOOL","upgrade_level":1}},
		{"deck_index":3,"card":{"card_id":"TWIN_SHOT","upgrade_level":0,"enchantment":{"id":"SHARP"}}}],"deck":[]}`))
	_, s1, _ := st.EvaluationTargets(ctx, "s1")
	skip := 0.1
	if err := st.InsertEvaluations(ctx, []Evaluation{{EventID: s1[0].ID, EventType: EventCardSelectOffered, Status: "ok",
		CardProbs: json.RawMessage(`[0.3,0.6]`), SkipProb: &skip}}, time.Now()); err != nil {
		t.Fatal(err)
	}
	got, err := st.ListCardSelectEvaluations(ctx, "s1")
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(got)
	var decoded []map[string]any
	_ = json.Unmarshal(raw, &decoded)
	want := []map[string]any{{"event_id": float64(s1[0].ID), "player_id": "76561190000000001", "floor": float64(6),
		"method": "FromDeckForUpgrade", "prompt_key": "TO_UPGRADE",
		"options": []any{
			map[string]any{"card_id": "STRIKE_FOOL", "upgrade_level": float64(0), "enchanted": false},
			map[string]any{"card_id": "TWIN_SHOT", "upgrade_level": float64(0), "enchanted": true}},
		"status": "ok", "card_probs": []any{0.3, 0.6}, "skip_prob": 0.1}}
	if !reflect.DeepEqual(decoded, want) {
		t.Fatalf("got  %s\nwant %v", raw, want)
	}
}

func TestMigrationReevaluateUnsupportedVersion(t *testing.T) {
	ctx := context.Background()
	st := openTestStore(t, "s1")
	inputs := []EventInput{
		offerInput("s1", "card-unsupported", 2, `{}`),
		offerInput("s1", "card-ok", 3, `{}`),
		eventOptionsInput("s1", "event-unsupported", 4, `{}`),
		shopInput("s1", "shop-unsupported", 5, `{}`),
		selectInput("s1", "select-unsupported", 6, `{}`),
	}
	for _, in := range inputs {
		mustInsert(t, st, in)
	}
	_, targets, err := st.EvaluationTargets(ctx, "s1")
	if err != nil {
		t.Fatal(err)
	}
	var evals []Evaluation
	for i, o := range targets {
		status := "unsupported_version"
		if inputs[i].EventUUID == "card-ok" {
			status = "ok"
		}
		evals = append(evals, Evaluation{EventID: o.ID, EventType: o.EventType, Status: status})
	}
	if err := st.InsertEvaluations(ctx, evals, time.Now()); err != nil {
		t.Fatal(err)
	}
	if _, pending, _ := st.EvaluationTargets(ctx, "s1"); pending != nil {
		t.Fatalf("before migration: %d events pending, want none", len(pending))
	}

	body, err := migrationsFS.ReadFile("migrations/018_reevaluate_unsupported_version.sql")
	if err != nil {
		t.Fatalf("read migration: %v", err)
	}
	if _, err := st.DB().Exec(string(body)); err != nil {
		t.Fatalf("apply migration: %v", err)
	}

	var statuses []string
	rows, err := st.DB().Query(`
		SELECT status FROM card_reward_evaluations UNION ALL SELECT status FROM event_evaluations
		UNION ALL SELECT status FROM shop_evaluations UNION ALL SELECT status FROM card_select_evaluations`)
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	for rows.Next() {
		var s string
		if err := rows.Scan(&s); err != nil {
			t.Fatal(err)
		}
		statuses = append(statuses, s)
	}
	if want := []string{"ok"}; !reflect.DeepEqual(statuses, want) {
		t.Errorf("stored statuses = %v, want %v", statuses, want)
	}
	ids, err := st.SessionsWithPendingEvaluations(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if want := []string{"s1"}; !reflect.DeepEqual(ids, want) {
		t.Errorf("sessions with pending evaluations = %v, want %v", ids, want)
	}
}
