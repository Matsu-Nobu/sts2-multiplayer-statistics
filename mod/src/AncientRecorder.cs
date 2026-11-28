using System;
using System.Collections.Generic;
using System.Linq;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Models;

namespace StsStats;

/// <summary>
/// エンシェントの選択肢を画面に出す時点の状態 (docs/spec/api.md「ancient_options_offered」)。
/// サーバーが AI の評価の入力を作るための値を、ゲームが持っている値のまま送る。
/// </summary>
internal static class AncientRecorder
{
    /// <summary>
    /// EventModel.SetEventState(LocString, IEnumerable&lt;EventOption&gt;) の Prefix。
    /// 選択肢のボタンは、作られるときにイベントの変数を選択肢の説明文の変数に足す (NEventOptionButton._Ready)。
    /// AI の学習に使ったエンジンには画面が無く、この足し込みが起きないので、ボタンが作られる前のこの時点で読む。
    /// eventOptions は一度しか列挙できない列のこともあるので、リストにしてからゲームに渡す。
    /// </summary>
    public static void SetEventStatePrefix(EventModel __instance, ref IEnumerable<EventOption> eventOptions)
    {
        try
        {
            if (__instance is not AncientEventModel ancient || ancient.Owner is not { } owner) return;
            var options = eventOptions.ToList();
            eventOptions = options;
            // 選ぶものが 1 つしか無いページ (Neow のカスタムモードの修飾など) は、AI に選ばせる判断ではない
            if (options.Count(o => !o.IsLocked && !o.IsProceed) < 2) return;
            Lifecycle.Track(owner.RunState);
            EventBuffer.EmitGlobalEvent("ancient_options_offered", Identity.Of(owner), new AncientPayload(ancient, options));
        }
        catch (Exception ex) { Log.Error($"[StsStats] EventModel.SetEventState prefix error: {ex.Message}"); }
    }
}
