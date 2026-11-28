using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Serialization;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Entities.Potions;
using MegaCrit.Sts2.Core.Models;

namespace StsStats;

/// <summary>
/// AI の評価に使う、プレイヤーの今の状態 (docs/spec/api.md「card_reward_offered」の前半)。
/// card_reward_offered と ancient_options_offered の payload は、この項目を同じ名前で持つ。
/// mod のほかの部分に依存しないので、サーバー側の変換を確かめるヘッドレスエンジンにも同じファイルを組み込める。
/// エンジンは名前の変換をしないで JSON にするので、項目の名前は JsonPropertyName で決める。
/// </summary>
internal class PlayerStatePayload
{
    public PlayerStatePayload(Player player)
    {
        var run = player.RunState;
        var odds = run.Odds.UnknownMapPoint;
        int act = run.CurrentActIndex;
        CharacterId = player.Character.Id.Entry;
        Ascension = run.AscensionLevel;
        ActIndex = act;
        ActId = run.Act.Id.Entry;
        BossIds = new[] { run.Act.BossEncounter?.Id.Entry, run.Act.SecondBossEncounter?.Id.Entry };
        RoomType = run.CurrentRoom?.RoomType.ToString();
        Hp = player.Creature.CurrentHp;
        MaxHp = player.Creature.MaxHp;
        Gold = player.Gold;
        UnknownRoomOdds = new { monster = odds.MonsterOdds, treasure = odds.TreasureOdds, shop = odds.ShopOdds };
        PotionRewardOdds = player.PlayerOdds.PotionReward.CurrentValue;
        PotionSlots = player.PotionSlots.Count;
        Potions = player.PotionSlots.Select((p, i) => (p, i)).Where(t => t.p != null)
            .Select(t => (object)new { potion_id = t.p!.Id.Entry, slot = t.i, usable = UsableOutOfCombat(player, t.p) }).ToList();
        CardShopRemovalsUsed = player.ExtraFields.CardShopRemovalsUsed;
        Deck = player.Deck.Cards.Select(Card).ToList();
        Relics = player.Relics.Select(Relic).ToList();
        RoomsThisAct = act < run.MapPointHistory.Count
            ? run.MapPointHistory[act].SelectMany(e => e.Rooms)
                .Select(r => (object)new { room_type = r.RoomType.ToString(), model_id = r.ModelId?.Entry }).ToList()
            : null;
    }

    [JsonPropertyName("character_id")] public string CharacterId { get; }
    [JsonPropertyName("ascension")] public int Ascension { get; }
    [JsonPropertyName("act_index")] public int ActIndex { get; }
    [JsonPropertyName("act_id")] public string ActId { get; }
    [JsonPropertyName("boss_ids")] public string?[] BossIds { get; }
    [JsonPropertyName("room_type")] public string? RoomType { get; }
    [JsonPropertyName("hp")] public int Hp { get; }
    [JsonPropertyName("max_hp")] public int MaxHp { get; }
    [JsonPropertyName("gold")] public int Gold { get; }
    [JsonPropertyName("unknown_room_odds")] public object UnknownRoomOdds { get; }
    [JsonPropertyName("potion_reward_odds")] public float PotionRewardOdds { get; }
    [JsonPropertyName("potion_slots")] public int PotionSlots { get; }
    [JsonPropertyName("potions")] public List<object> Potions { get; }
    [JsonPropertyName("card_shop_removals_used")] public int CardShopRemovalsUsed { get; }
    [JsonPropertyName("deck")] public List<object> Deck { get; }
    [JsonPropertyName("relics")] public List<object> Relics { get; }
    [JsonPropertyName("rooms_this_act")] public List<object>? RoomsThisAct { get; }

    /// <summary>
    /// 戦闘の外で今すぐ使えるポーションか。ゲームの画面上部のポーションのボタンが、戦闘の外で使わせるかの判定と同じ
    /// (Player.CanUseOrRemovePotions、PotionModel の Usage が AnyTime、PassesCustomUsabilityCheck、プレイヤーか対象なしを対象にできる)。
    /// </summary>
    private static bool UsableOutOfCombat(Player player, PotionModel p) =>
        player.CanUseOrRemovePotions && !player.Creature.IsDead && !p.IsQueued && p.PassesCustomUsabilityCheck
        && p.Usage == PotionUsage.AnyTime && (p.IsValidTarget(player.Creature) || p.IsValidTarget(null));

    internal static object Card(CardModel c) => new
    {
        card_id = c.Id.Entry,
        upgrade_level = c.CurrentUpgradeLevel,
        cost = c.EnergyCost.CostsX ? (int?)null : c.EnergyCost.GetWithModifiers(CostModifiers.Local),
        star_cost = c.CurrentStarCost,
        keywords = c.GetKeywordsWithSources(KeywordSources.Local).Select(k => k.ToString()).ToList(),
        vars = c.DynamicVars.ToDictionary(kv => kv.Key, kv => kv.Value.BaseValue),
        enchantment = c.Enchantment == null ? null : new { id = c.Enchantment.Id.Entry, amount = c.Enchantment.Amount, status = c.Enchantment.Status.ToString() },
        affliction = c.Affliction == null ? null : new { id = c.Affliction.Id.Entry, amount = c.Affliction.Amount },
        tinker = c is MegaCrit.Sts2.Core.Models.Cards.MadScience ms
            ? new { type = ms.TinkerTimeType.ToString(), rider = ms.TinkerTimeRider.ToString() }
            : null,
    };

    internal static object Relic(RelicModel r) => new
    {
        relic_id = r.Id.Entry,
        counter = r.DisplayAmount,
        show_counter = r.ShowCounter,
        used_up = r.IsUsedUp,
        wax = r.IsWax,
        melted = r.IsMelted,
        status = r.Status.ToString(),
        max_hp = r is MegaCrit.Sts2.Core.Models.Relics.Wuppy w ? w.MaxHp : (int?)null,
    };
}
