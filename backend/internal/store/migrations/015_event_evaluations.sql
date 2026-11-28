-- エンシェントだけだった選択肢の評価を、イベント全体 (event_options_offered) の評価に広げる (docs/spec/card-evaluation.md「保存する表」)
ALTER TABLE ancient_evaluations RENAME TO event_evaluations;
