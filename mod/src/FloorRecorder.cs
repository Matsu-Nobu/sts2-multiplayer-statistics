using System;
using System.Collections.Generic;
using System.Linq;
using HarmonyLib;
using MegaCrit.Sts2.Core.Entities.Merchant;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Runs;
using MegaCrit.Sts2.Core.Runs.History;

namespace StsStats;

/// <summary>
/// ラン全体の画面のデータ (docs/spec/data-sources.md「ラン・階」)。
///
/// ゲーム自身の階ごとの記録 (MapPointHistoryEntry) をそのまま写して floor_snapshot として送る。
/// 記録は全プレイヤー分あり、マルチプレイの相手の分もホストの手元で埋まる (ロックステップ + RewardSynchronizer)。
///
///   確定 … RunManager.UpdatePlayerStatsInMapPointHistory() の後 (次の階に入る直前 / ラン終了時)
///   途中 … ライブ表示用に、部屋に入ったとき・戦闘終了・ターン終了・報酬・休憩所で送る
/// 同じ階は何度送ってもよい (web は階ごとに最後の 1 件を使う)。
/// </summary>
internal static class FloorRecorder
{
    // === 確定・途中経過 ==========================================================

    /// <summary>プレイヤーのその時点の持ち物 (floor_snapshot の deck / relics / potions)。</summary>
    private sealed record Holdings(object Deck, object Relics, object Potions);

    // 最後に確定させた階の記録と、確定させた時点の各プレイヤーの持ち物 (NetId ごと)。前の階を送り直すときに使う
    private static MapPointHistoryEntry? _finalEntry;
    private static Dictionary<ulong, Holdings> _finalHoldings = new();

    /// <summary>RunManager.UpdatePlayerStatsInMapPointHistory (private, 引数なし) の Postfix。</summary>
    public static void UpdatePlayerStatsPostfix()
    {
        try
        {
            var run = Lifecycle.Run;
            if (run?.CurrentMapPointHistoryEntry is not { } entry || run.MapPointHistory.Count == 0) return;
            _finalEntry = entry;
            _finalHoldings = run.Players.ToDictionary(p => p.NetId, HoldingsOf);
            Emit(run, entry, run.TotalFloor, run.MapPointHistory.Count - 1, isFinal: true, _finalHoldings);
        }
        catch (Exception ex) { Log.Error($"[StsStats] UpdatePlayerStats postfix error: {ex.Message}"); }
    }

    public static void EmitLive(IRunState runState)
    {
        try
        {
            if (runState.CurrentMapPointHistoryEntry is not { } entry || runState.MapPointHistory.Count == 0) return;
            Emit(runState, entry, runState.TotalFloor, runState.MapPointHistory.Count - 1, isFinal: false,
                runState.Players.ToDictionary(p => p.NetId, HoldingsOf));
        }
        catch (Exception ex) { Log.Error($"[StsStats] floor_snapshot (live) error: {ex.Message}"); }
    }

    /// <summary>
    /// 前の階の記録を、前の部屋を出たあとの内容で送り直す。部屋に入ったとき (Hook.AfterRoomEntered) に呼ぶ。
    /// ゲームは次の階へ進むとき、階を確定させてから (UpdatePlayerStatsInMapPointHistory) 前の部屋を出る (RunManager.ExitCurrentRooms)。
    /// 部屋を出るときに取らなかった報酬がスキップされ、カード報酬はそのカードを「選ばなかった」として前の階の記録に書き足す (CardReward.OnSkipped)。
    /// 確定のときに送った記録にはこの書き足しが入らないので、ここで送り直す。
    /// 新しい部屋に入ったときの効果で持ち物が変わっていることがあるので、持ち物は確定のときに写したものを使う。
    /// </summary>
    public static void EmitPreviousFinal(IRunState runState)
    {
        try
        {
            var entries = runState.MapPointHistory.SelectMany((act, i) => act.Select(e => (entry: e, act: i))).ToList();
            if (entries.Count < 2) return;
            var (entry, act) = entries[^2];
            // 確定のときに写していない階 (セーブから再開した直後など) は、確定の記録をこの mod が送っていないので送り直さない
            if (!ReferenceEquals(entry, _finalEntry)) return;
            Emit(runState, entry, runState.TotalFloor - 1, act, isFinal: true, _finalHoldings);
        }
        catch (Exception ex) { Log.Error($"[StsStats] floor_snapshot (previous floor) error: {ex.Message}"); }
    }

    /// <summary>Hook.AfterRewardTaken / AfterRestSiteHeal / AfterRestSiteSmith の Postfix (途中経過の送信)。</summary>
    public static void AfterRunActionPostfix(IRunState? runState)
    {
        if (runState != null) EmitLive(runState);
    }

    private static Holdings HoldingsOf(Player p) => new(
        p.Deck.Cards.Select(ModelInfo.Card).ToList(),
        p.Relics.Select(r => ModelInfo.Relic(r.Id)).ToList(),
        p.Potions.Select(po => ModelInfo.Potion(po.Id)).ToList());

    /// <summary>entry は floor 階の記録、actIndex はその階の幕、holdings は送る持ち物 (プレイヤーの NetId ごと)。</summary>
    private static void Emit(IRunState runState, MapPointHistoryEntry entry, int floor, int actIndex, bool isFinal, Dictionary<ulong, Holdings> holdings)
    {
        Lifecycle.Track(runState);

        EventBuffer.EmitGlobalEvent("floor_snapshot", null, new
        {
            floor          = floor,
            act_index      = actIndex,
            is_final       = isFinal,
            map_point_type = entry.MapPointType.ToString(),
            rooms          = entry.Rooms.Select(r => new
            {
                room_type   = r.RoomType.ToString(),
                model_id    = r.ModelId?.Entry,
                model_name  = ModelInfo.RoomModelName(r.ModelId),
                monster_ids = r.MonsterIds.Select(m => m.Entry).ToList(),
                turns_taken = r.TurnsTaken,
            }).ToList(),
            players = entry.PlayerStats.Select(e =>
            {
                var h = holdings.GetValueOrDefault(e.PlayerId);
                return BuildPlayer(e, Identity.OfNetId(e.PlayerId), h?.Deck, h?.Relics, h?.Potions);
            }).ToList(),
        });
    }

    /// <summary>
    /// 1 プレイヤーの階の記録を floor_snapshot の players[] の要素にする。ゲーム中の送信とセーブデータの履歴の取り込みで共通。
    /// deck / relics / potions はその時点の持ち物 (無ければ null)。
    /// </summary>
    internal static object BuildPlayer(PlayerMapPointHistoryEntry e, string playerId, object? deck, object? relics, object? potions) => new
    {
        player_id = playerId,
        hp = new
        {
            current      = e.CurrentHp,
            max          = e.MaxHp,
            damage_taken = e.DamageTaken,
            healed       = e.HpHealed,
            max_gained   = e.MaxHpGained,
            max_lost     = e.MaxHpLost,
        },
        gold = new
        {
            current = e.CurrentGold,
            gained  = e.GoldGained,
            spent   = e.GoldSpent,
            lost    = e.GoldLost,
            stolen  = e.GoldStolen,
        },
        cards_gained      = e.CardsGained.Select(ModelInfo.Card).ToList(),
        cards_removed     = e.CardsRemoved.Select(ModelInfo.Card).ToList(),
        cards_transformed = e.CardsTransformed.Select(t => new { from = ModelInfo.Card(t.OriginalCard), to = ModelInfo.Card(t.FinalCard) }).ToList(),
        cards_upgraded    = e.UpgradedCards.Select(ModelInfo.CardRef).ToList(),
        cards_downgraded  = e.DowngradedCards.Select(ModelInfo.CardRef).ToList(),
        cards_enchanted   = e.CardsEnchanted.Select(c => new
        {
            card             = ModelInfo.Card(c.Card),
            enchantment_id   = c.Enchantment?.Entry,
            enchantment_name = ModelInfo.EnchantmentName(c.Enchantment),
        }).ToList(),
        card_choices      = e.CardChoices.Select(c => new { card = ModelInfo.Card(c.Card), was_picked = c.wasPicked }).ToList(),
        relic_choices     = e.RelicChoices.Select(c => ModelInfo.Relic(c.choice, c.wasPicked)).ToList(),
        potion_choices    = e.PotionChoices.Select(c => ModelInfo.Potion(c.choice, c.wasPicked)).ToList(),
        potions_used      = e.PotionUsed.Select(id => ModelInfo.Potion(id)).ToList(),
        potions_discarded = e.PotionDiscarded.Select(id => ModelInfo.Potion(id)).ToList(),
        relics_removed    = e.RelicsRemoved.Select(id => ModelInfo.Relic(id)).ToList(),
        event_choices     = e.EventChoices.Select(c => ModelInfo.Text(c.Title)).ToList(),
        ancient_choices   = e.AncientChoices.Select(c => new { title = ModelInfo.Text(c.Title), was_chosen = c.WasChosen }).ToList(),
        rest_site_choices = e.RestSiteChoices.ToList(),
        bought = new
        {
            relics    = e.BoughtRelics.Select(id => ModelInfo.Relic(id)).ToList(),
            potions   = e.BoughtPotions.Select(id => ModelInfo.Potion(id)).ToList(),
            colorless = e.BoughtColorless.Select(ModelInfo.CardRef).ToList(),
        },
        completed_quests = e.CompletedQuests.Select(ModelInfo.Generic).ToList(),
        // その時点のデッキ・レリック・ポーション (ラン全体の画面用。spec run-overview.md「プレイヤーの最終状態 (ラン全体の画面)」)
        deck,
        relics,
        potions,
    };

    // === ショップの値段 ===========================================================
    // 購入処理 (OnTryPurchaseInternal) は全員の PC で実行されるので、全プレイヤーの購入が取れる。
    // 品物そのものは階の記録 (cards_gained 等) に全員分入る。

    /// <summary>MerchantEntry._player (protected readonly)。起動時に存在を確認する (ModEntry.RequiredMembers)。</summary>
    internal static readonly AccessTools.FieldRef<MerchantEntry, Player>? PlayerField =
        TryFieldRef();

    private static AccessTools.FieldRef<MerchantEntry, Player>? TryFieldRef()
    {
        try { return AccessTools.FieldRefAccess<MerchantEntry, Player>("_player"); }
        catch (Exception ex) { Log.Error($"[StsStats] MerchantEntry._player not found: {ex.Message}"); return null; }
    }

    public static void MerchantCardPurchasePostfix(MerchantCardEntry __instance)
    {
        var card = __instance.CreationResult?.Card;
        var item = new System.Collections.Generic.Dictionary<string, object?>();
        if (card != null)
        {
            item["card_id"]     = card.Id.Entry;
            item["card_name"]   = ModelInfo.SafeTitle(card);
            item["card_rarity"] = card.Rarity.ToString();
            item["is_upgraded"] = card.IsUpgraded;
        }
        EmitPurchase(__instance, "MerchantCardEntry", item);
    }

    public static void MerchantPotionPurchasePostfix(MerchantPotionEntry __instance)
    {
        var m = __instance.Model;
        var item = new System.Collections.Generic.Dictionary<string, object?>();
        if (m != null) { item["potion_id"] = m.Id.Entry; item["potion_name"] = ModelInfo.Text(m.Title); }
        EmitPurchase(__instance, "MerchantPotionEntry", item);
    }

    public static void MerchantRelicPurchasePostfix(MerchantRelicEntry __instance)
    {
        var m = __instance.Model;
        var item = new System.Collections.Generic.Dictionary<string, object?>();
        if (m != null) { item["relic_id"] = m.Id.Entry; item["relic_name"] = ModelInfo.Text(m.Title); }
        EmitPurchase(__instance, "MerchantRelicEntry", item);
    }

    public static void MerchantCardRemovalPurchasePostfix(MerchantCardRemovalEntry __instance)
    {
        EmitPurchase(__instance, "MerchantCardRemovalEntry", new System.Collections.Generic.Dictionary<string, object?>());
    }

    /// <summary>payload は api.md どおり平らな形: item_kind, (card_* | potion_* | relic_*), gold_spent。</summary>
    private static void EmitPurchase(MerchantEntry entry, string kind, System.Collections.Generic.Dictionary<string, object?> payload)
    {
        try
        {
            var run = Lifecycle.Run;
            if (run != null) Lifecycle.Track(run);
            Player? player = PlayerField != null ? PlayerField(entry) : null;
            payload["item_kind"]  = kind;
            payload["gold_spent"] = entry.Cost;
            EventBuffer.EmitGlobalEvent("item_purchased", player != null ? Identity.Of(player) : null, payload);
            if (run != null) EmitLive(run);
        }
        catch (Exception ex) { Log.Error($"[StsStats] {kind}.OnTryPurchaseInternal postfix error: {ex.Message}"); }
    }
}
