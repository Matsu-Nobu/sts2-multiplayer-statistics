using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Serialization;
using MegaCrit.Sts2.Core.Entities.CardRewardAlternatives;
using MegaCrit.Sts2.Core.Rewards;

namespace StsStats;

/// <summary>
/// card_reward_offered の payload (docs/spec/api.md「card_reward_offered」) を、ゲームの値から組み立てる。
/// mod のほかの部分に依存しないので、サーバー側の変換を確かめるヘッドレスエンジンにも同じファイルを組み込める。
/// </summary>
internal sealed class CardRewardPayload : PlayerStatePayload
{
    /// <summary>set はカード報酬を提示した報酬画面。分からなければ null。</summary>
    public CardRewardPayload(CardReward reward, IReadOnlyList<CardRewardAlternative> alternatives, RewardsSet? set)
        : base(reward.Player)
    {
        Offered = reward.Cards.Select(Card).ToList();
        Alternatives = alternatives.Select(a => a.OptionId).ToList();
        Rewards = BuildRewards(reward, set);
    }

    [JsonPropertyName("offered")] public List<object> Offered { get; }
    [JsonPropertyName("alternatives")] public List<string> Alternatives { get; }
    [JsonPropertyName("rewards")] public List<object> Rewards { get; }

    /// <summary>同じ報酬画面の報酬すべて。カード報酬がその画面に無ければ (イベントが直接開いたとき)、そのカード報酬だけ。</summary>
    private static List<object> BuildRewards(CardReward reward, RewardsSet? set)
    {
        var list = set != null && set.Rewards.Contains(reward)
            ? set.Rewards.ToList()
            : new List<Reward> { reward };
        return list.Select(r => (object)(r switch
        {
            CardReward cr => new { type = "CardReward", taken = cr.SuccessfullySelected, linked = cr.ParentRewardSet != null, is_this = cr == reward, cards = cr.Cards.Select(Card).ToList() },
            GoldReward g => new { type = "GoldReward", taken = g.SuccessfullySelected, linked = g.ParentRewardSet != null, is_this = false, amount = g.Amount },
            PotionReward { Potion: { } p } pr => new { type = "PotionReward", taken = pr.SuccessfullySelected, linked = pr.ParentRewardSet != null, is_this = false, potion_id = p.Id.Entry },
            RelicReward { Relic: { } rel } rr => new { type = "RelicReward", taken = rr.SuccessfullySelected, linked = rr.ParentRewardSet != null, is_this = false, relic = Relic(rel) },
            _ => (object)new { type = r.GetType().Name, taken = r.SuccessfullySelected, linked = r.ParentRewardSet != null, is_this = false },
        })).ToList();
    }
}
