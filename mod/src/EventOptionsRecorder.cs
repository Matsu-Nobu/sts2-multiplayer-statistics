using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.Localization;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Models;

namespace StsStats;

/// <summary>
/// イベント (エンシェントを含む) が選択肢を画面に出す時点の状態 (docs/spec/api.md「event_options_offered」)。
/// サーバーが AI の評価の入力を作るための値を、ゲームが持っている値のまま送る。
/// </summary>
internal static class EventOptionsRecorder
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
            if (__instance.Owner is not { } owner) return;
            var options = eventOptions.ToList();
            eventOptions = options;
            // 選ぶものが 1 つしか無いページ (先へ進むだけのページなど) は、AI に選ばせる判断ではない
            if (options.Count(o => !o.IsLocked && !o.IsProceed) < 2) return;
            Lifecycle.Track(owner.RunState);
            EventBuffer.EmitGlobalEvent("event_options_offered", Identity.Of(owner),
                new EventOptionsPayload(__instance, options, o => Title(__instance, o)));
        }
        catch (Exception ex) { Log.Error($"[StsStats] EventModel.SetEventState prefix error: {ex.Message}"); }
    }

    private static readonly Regex Tags = new(@"\[[^\]]*\]");

    /// <summary>
    /// 選択肢のボタンに出る名前。ボタンと同じく、イベントの変数を足してから文字列にする。
    /// 選択肢そのものには足さず、写しに足す (足すとボタンを作るときと同じ足し込みが先に起きる)。色などのタグは除く。
    /// </summary>
    private static string Title(EventModel ev, EventOption o)
    {
        var copy = new LocString(o.Title.LocTable, o.Title.LocEntryKey);
        copy.AddVariablesFrom(o.Title);
        ev.DynamicVars.AddTo(copy);
        return Tags.Replace(ModelInfo.Text(copy), "").Trim();
    }
}
