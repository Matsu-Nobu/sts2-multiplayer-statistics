using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.Json.Serialization;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Events;
using MegaCrit.Sts2.Core.HoverTips;
using MegaCrit.Sts2.Core.Localization.DynamicVars;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Models.Events;

namespace StsStats;

/// <summary>
/// event_options_offered の payload (docs/spec/api.md「event_options_offered」) を、イベント (エンシェントを含む) の値から組み立てる。
/// mod のほかの部分に依存しないので、サーバー側の変換を確かめるヘッドレスエンジンにも同じファイルを組み込める。
/// </summary>
internal sealed class EventOptionsPayload : PlayerStatePayload
{
    /// <summary>
    /// ev の Owner が選ぶプレイヤー。options は ev がこれから画面に出す選択肢。
    /// title は選択肢の画面の名前を返す。null なら名前を送らない (ヘッドレスエンジンには翻訳が無い)。
    /// </summary>
    public EventOptionsPayload(EventModel ev, IReadOnlyList<EventOption> options, Func<EventOption, string?>? title)
        : base(ev.Owner!)
    {
        EventId = ev.Id.Entry;
        IsAncient = ev is AncientEventModel;
        EventVars = ev.DynamicVars.Values.Select(v => (object)new { name = v.Name, value = v.BaseValue }).ToList();
        var deck = ev.Owner!.Deck.Cards.ToList();
        var hovers = options.Select(o => HoverObject(o, (o.HoverTips ?? Enumerable.Empty<IHoverTip>()).ToList())).ToList();
        Options = options.Select((o, i) => Option(ev, o, i, title, deck, hovers)).ToList();
        ConveyorGrabs = ev is EndlessConveyor ? (int?)Get(ConveyorGrabsProp, ev) : null;
        BridgePoolDeckIndices = BridgePool(ev);
    }

    [JsonPropertyName("event_id")] public string EventId { get; }
    [JsonPropertyName("is_ancient")] public bool IsAncient { get; }
    [JsonPropertyName("event_vars")] public List<object> EventVars { get; }
    [JsonPropertyName("options")] public List<object> Options { get; }
    /// <summary>エンドレスコンベアで、これまでに料理を取った回数。ほかのイベントでは null。</summary>
    [JsonPropertyName("conveyor_grabs")] public int? ConveyorGrabs { get; }
    /// <summary>滑る橋で、「耐える」を選んだら次に失う可能性のあるデッキのカードの位置。ほかのイベントでは null。</summary>
    [JsonPropertyName("bridge_pool_deck_indices")] public List<int>? BridgePoolDeckIndices { get; }

    private static object Option(EventModel ev, EventOption o, int index, Func<EventOption, string?>? title, List<CardModel> deck, List<AbstractModel?> hovers)
    {
        var tips = (o.HoverTips ?? Enumerable.Empty<IHoverTip>()).ToList();
        var hover = hovers[index];
        int same = hover == null ? -1 : hovers.FindIndex(h => ReferenceEquals(h, hover));
        return new
        {
            text_key = o.TextKey,
            title = title?.Invoke(o),
            is_locked = o.IsLocked,
            is_proceed = o.IsProceed,
            relic_id = o.Relic?.Id.Entry,
            description_vars = o.Description.Variables
                .Select(kv => (name: kv.Key, value: NumberOf(kv.Value)))
                .Where(t => t.value != null)
                .Select(t => new { t.name, t.value }).ToList(),
            hover_card = hover is CardModel c ? Card(c) : null,
            // 前の選択肢と同じもの (同じオブジェクト) を説明に出すなら、その選択肢の位置
            hover_same_as_option = same >= 0 && same < index ? same : (int?)null,
            // 説明のカードがデッキのカードそのもの (失うカードなど) なら、そのデッキの位置
            hover_deck_index = hover is CardModel dc && deck.IndexOf(dc) is var di and >= 0 ? di : (int?)null,
            hover_relic = hover is RelicModel r ? Relic(r) : null,
            hover_potion_id = hover is PotionModel p ? p.Id.Entry : null,
            // 説明に出るレリックすべて (重複を除いた並び)。レリック交換の 2 つ目は、交換で受け取るレリック
            hover_relic_ids = tips.Select(t => t is HoverTip ht ? ht.CanonicalModel as RelicModel : null)
                .Where(m => m != null).Select(m => m!.Id.Entry).Distinct().ToList(),
            future_potion = ev is TheFutureOfPotions fp ? FuturePotion(fp, index) : null,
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
    private static AbstractModel? HoverObject(EventOption o, List<IHoverTip> tips)
    {
        foreach (var t in tips)
        {
            AbstractModel? m = t is CardHoverTip ct ? ct.Card : t is HoverTip ht ? ht.CanonicalModel : null;
            if (m is CardModel or PotionModel || (m is RelicModel r && r.Id != o.Relic?.Id)) return m;
        }
        return null;
    }

    // ゲームが private にしている値。選択肢の説明文には出ているが、公開されたプロパティが無い
    private const BindingFlags Private = BindingFlags.NonPublic | BindingFlags.Instance;
    private static readonly PropertyInfo? FuturePotionTypes = typeof(TheFutureOfPotions).GetProperty("PotionToCardType", Private);
    private static readonly MethodInfo? FuturePotionRarity = typeof(TheFutureOfPotions).GetMethod("GetCardRarity", Private);
    private static readonly PropertyInfo? ConveyorGrabsProp = typeof(EndlessConveyor).GetProperty("NumOfGrabs", Private);
    private static readonly PropertyInfo? BridgeCurrent = typeof(SlipperyBridge).GetProperty("RandomCardToLose", Private);
    private static readonly PropertyInfo? BridgeSkipped = typeof(SlipperyBridge).GetProperty("SkippedRemovals", Private);

    private static object? Get(PropertyInfo? p, object o) =>
        (p ?? throw new MissingMemberException(o.GetType().Name, "private property")).GetValue(o);

    /// <summary>「ポーションの未来？」の index 番目の選択肢で、ポーションが変わるカードの種類と稀少度。ポーションが無ければ null。</summary>
    private static object? FuturePotion(TheFutureOfPotions fp, int index)
    {
        var pots = fp.Owner!.Potions.ToList();
        if (index >= pots.Count) return null;
        var map = (IDictionary)Get(FuturePotionTypes, fp)!;
        var rarity = (CardRarity)(FuturePotionRarity ?? throw new MissingMethodException(nameof(TheFutureOfPotions), "GetCardRarity"))
            .Invoke(fp, new object[] { pots[index] })!;
        return new { card_type = ((CardType)map[pots[index]]!).ToString(), rarity = rarity.ToString() };
    }

    /// <summary>
    /// 滑る橋で、「耐える」を選んだら次に失う可能性のあるデッキのカードの位置。ゲームは、今失う候補のカードと、
    /// これまでに失わずに済んだカードと同じ種類のものを除いて、削除できるカードから次の候補を選ぶ (SlipperyBridge)。
    /// </summary>
    private static List<int>? BridgePool(EventModel ev)
    {
        if (ev is not SlipperyBridge sb || Get(BridgeCurrent, sb) is not CardModel cur) return null;
        var skipped = Get(BridgeSkipped, sb) as HashSet<CardModel> ?? new HashSet<CardModel>();
        var deck = sb.Owner!.Deck.Cards.ToList();
        var pool = deck.Select((c, i) => (c, i))
            .Where(t => t.c.GetType() != cur.GetType() && t.c.IsRemovable && t.c != cur && !skipped.Contains(t.c)).Select(t => t.i).ToList();
        return pool.Count > 0 ? pool : deck.Select((c, i) => (c, i)).Where(t => t.c.IsRemovable).Select(t => t.i).ToList();
    }
}
