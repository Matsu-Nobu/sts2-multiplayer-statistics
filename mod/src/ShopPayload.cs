using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Serialization;
using MegaCrit.Sts2.Core.Entities.Merchant;
using MegaCrit.Sts2.Core.Hooks;

namespace StsStats;

/// <summary>
/// shop_offered の payload (docs/spec/api.md「shop_offered」) を、ショップの品ぞろえから組み立てる。
/// mod のほかの部分に依存しないので、サーバー側の変換を確かめるヘッドレスエンジンにも同じファイルを組み込める。
/// </summary>
internal sealed class ShopPayload : PlayerStatePayload
{
    /// <summary>inventory の Player が買い物をするプレイヤー。</summary>
    public ShopPayload(MerchantInventory inventory)
        : base(inventory.Player)
    {
        var player = inventory.Player;
        Entries = inventory.AllEntries.Select(Entry).ToList();
        CardRemovalAllowed = Hook.ShouldAllowMerchantCardRemoval(player.RunState, player);
        HasOpenPotionSlots = player.HasOpenPotionSlots;
        CanRemovePotions = player.CanUseOrRemovePotions;
    }

    /// <summary>品ぞろえ (ゲームの MerchantInventory.AllEntries の順。カード・レリック・ポーション・カードの削除)。</summary>
    [JsonPropertyName("entries")] public List<object> Entries { get; }
    /// <summary>カードの削除を許すか。レリックなどで禁じられていれば、ゲームは店に入った時点で削除を使用済みにする。</summary>
    [JsonPropertyName("card_removal_allowed")] public bool CardRemovalAllowed { get; }
    [JsonPropertyName("has_open_potion_slots")] public bool HasOpenPotionSlots { get; }
    /// <summary>ポーションを捨てられるか (Player.CanUseOrRemovePotions)。</summary>
    [JsonPropertyName("can_remove_potions")] public bool CanRemovePotions { get; }

    private static object Entry(MerchantEntry e) => e switch
    {
        MerchantCardEntry c => new { kind = "card", cost = e.Cost, is_stocked = e.IsStocked, enough_gold = e.EnoughGold,
                                     card = c.CreationResult?.Card is { } card ? Card(card) : null },
        MerchantRelicEntry r => new { kind = "relic", cost = e.Cost, is_stocked = e.IsStocked, enough_gold = e.EnoughGold,
                                      relic = r.Model is { } m ? Relic(m) : null },
        MerchantPotionEntry p => new { kind = "potion", cost = e.Cost, is_stocked = e.IsStocked, enough_gold = e.EnoughGold,
                                       potion_id = p.Model?.Id.Entry },
        MerchantCardRemovalEntry => new { kind = "card_removal", cost = e.Cost, is_stocked = e.IsStocked, enough_gold = e.EnoughGold },
        _ => (object)new { kind = e.GetType().Name, cost = e.Cost, is_stocked = e.IsStocked, enough_gold = e.EnoughGold },
    };
}
