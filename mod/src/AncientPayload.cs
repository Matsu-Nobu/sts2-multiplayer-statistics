using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Serialization;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.HoverTips;
using MegaCrit.Sts2.Core.Localization.DynamicVars;
using MegaCrit.Sts2.Core.Models;

namespace StsStats;

/// <summary>
/// ancient_options_offered の payload (docs/spec/api.md「ancient_options_offered」) を、エンシェントのイベントの値から組み立てる。
/// mod のほかの部分に依存しないので、サーバー側の変換を確かめるヘッドレスエンジンにも同じファイルを組み込める。
/// </summary>
internal sealed class AncientPayload : PlayerStatePayload
{
    /// <summary>ev の Owner が選ぶプレイヤー。options は ev がこれから画面に出す選択肢。</summary>
    public AncientPayload(AncientEventModel ev, IReadOnlyList<EventOption> options)
        : base(ev.Owner!)
    {
        EventId = ev.Id.Entry;
        EventVars = ev.DynamicVars.Values.Select(v => (object)new { name = v.Name, value = v.BaseValue }).ToList();
        Options = options.Select(Option).ToList();
    }

    [JsonPropertyName("event_id")] public string EventId { get; }
    [JsonPropertyName("event_vars")] public List<object> EventVars { get; }
    [JsonPropertyName("options")] public List<object> Options { get; }

    private static object Option(EventOption o)
    {
        var hover = HoverObject(o);
        return new
        {
            text_key = o.TextKey,
            is_locked = o.IsLocked,
            is_proceed = o.IsProceed,
            relic_id = o.Relic?.Id.Entry,
            description_vars = o.Description.Variables
                .Select(kv => (name: kv.Key, value: NumberOf(kv.Value)))
                .Where(t => t.value != null)
                .Select(t => new { t.name, t.value }).ToList(),
            hover_card = hover is CardModel c ? Card(c) : null,
            hover_relic = hover is RelicModel r ? Relic(r) : null,
            hover_potion_id = hover is PotionModel p ? p.Id.Entry : null,
        };
    }

    /// <summary>選択肢の説明文の変数のうち、数値として画面に出るもの。ほかの型 (文字列など) は null。</summary>
    private static decimal? NumberOf(object v) => v switch
    {
        DynamicVar dv => dv.BaseValue,
        decimal m => m,
        int i => i,
        bool b => b ? 1 : 0,
        _ => null,
    };

    /// <summary>
    /// 選択肢にマウスを載せると出る説明のうち、最初のカード・ポーション、または選択肢でもらえるレリックとは別のレリック。
    /// 選択肢で失うカードや、交換で受け取るレリックがこれにあたる。
    /// </summary>
    private static AbstractModel? HoverObject(EventOption o)
    {
        foreach (var t in o.HoverTips ?? Enumerable.Empty<IHoverTip>())
        {
            AbstractModel? m = t is CardHoverTip ct ? ct.Card : t is HoverTip ht ? ht.CanonicalModel : null;
            if (m is CardModel or PotionModel || (m is RelicModel r && r.Id != o.Relic?.Id)) return m;
        }
        return null;
    }
}
