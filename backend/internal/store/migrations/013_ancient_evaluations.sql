-- エンシェントの選択肢の AI の評価 (docs/spec/card-evaluation.md「保存する表」)。ancient_options_offered の event 1 件につき 1 行
CREATE TABLE ancient_evaluations (
  event_id INTEGER PRIMARY KEY,
  status TEXT NOT NULL,
  model TEXT,
  value REAL,
  option_probs_json TEXT,
  evaluated_at TEXT NOT NULL,
  FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
);
