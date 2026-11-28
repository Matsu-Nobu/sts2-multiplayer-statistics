-- mod 0.4.0 までは、ランの最初の event の階を 0 で送っていた (mod の Lifecycle.Track の順序の誤り)。
-- ネオーの選択肢の記録はランの最初の event になるので、階 0 で保存された。ネオーは必ずランの 1 階なので、1 階に直す
UPDATE events SET floor = 1
WHERE event_type = 'ancient_options_offered' AND floor = 0
  AND json_extract(payload_json, '$.event_id') = 'NEOW';
