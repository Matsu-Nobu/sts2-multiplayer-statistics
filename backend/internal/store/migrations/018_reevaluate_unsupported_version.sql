-- 評価サーバーが表を持っていなかったゲームのバージョンの評価を消す。
-- backend は起動時に評価を保存していない event を評価し直すので、表が増えたバージョンのランが評価される。
-- 表が増えていないバージョンの event は、評価し直しても unsupported_version に戻る
DELETE FROM card_reward_evaluations WHERE status = 'unsupported_version';
DELETE FROM event_evaluations WHERE status = 'unsupported_version';
DELETE FROM shop_evaluations WHERE status = 'unsupported_version';
DELETE FROM card_select_evaluations WHERE status = 'unsupported_version';
