using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Entities.Merchant;
using MegaCrit.Sts2.Core.Multiplayer.Game;
using MegaCrit.Sts2.Core.Hooks;
using MegaCrit.Sts2.Core.GameActions.Multiplayer;
using MegaCrit.Sts2.Core.ValueProps;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Nodes.Screens.CardSelection;
using MegaCrit.Sts2.Core.CardSelection;
using MegaCrit.Sts2.Core.Entities.Creatures;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Commands;
using MegaCrit.Sts2.Core.Localization;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Modding;
using MegaCrit.Sts2.Core.Runs;
using MegaCrit.Sts2.Core.Rewards;
using MegaCrit.Sts2.Core.Entities.CardRewardAlternatives;

namespace StsStats;

[ModInitializer("Initialize")]
public static class ModEntry
{
    private static Harmony? _harmony;
    private const string HarmonyId = "com.nobu.sts2.stats";

    /// <summary>HTTP クライアント。SessionConfig.HttpEnabled が false の場合 null。</summary>
    internal static IApiClient? ApiClient { get; private set; }

    /// <summary>HTTP 送信キュー。SessionConfig.HttpEnabled が false の場合 null。</summary>
    internal static HttpSender? HttpSender { get; private set; }

    /// <summary>run_key → session 永続化ストア。</summary>
    internal static RunSessionStore? SessionStore { get; private set; }

    /// <summary>
    /// patch の一覧 (docs/spec/data-sources.md「mod: ゲーム内のどこから取るか」)。
    /// 1 行 = 1 patch。tools/verify-game-api がこの表を読み、ゲーム更新後の sts2.dll に対して
    /// 「対象が存在するか」「postfix の引数がすべて結び付くか」を確認する。書式を崩さないこと:
    ///   P(typeof(対象の型), "メソッド名", typeof(patch のクラス), "prefix名 or null", "postfix名 or null"[, 引数の型...]);
    /// </summary>
    private static void PatchTable()
    {
        // ラン・戦闘の始まりと終わり
        P(typeof(Hook),       "AfterRoomEntered",   typeof(Lifecycle), null, "AfterRoomEnteredPostfix");
        P(typeof(Hook),       "BeforeCombatStart",  typeof(Lifecycle), "BeforeCombatStartPrefix", null);
        P(typeof(Hook),       "AfterCombatEnd",     typeof(Lifecycle), null, "AfterCombatEndPostfix");
        P(typeof(Hook),       "AfterSideTurnEnd",   typeof(Lifecycle), null, "AfterSideTurnEndPostfix");
        P(typeof(RunManager), "OnEnded",            typeof(Lifecycle), null, "OnEndedPostfix");
        P(typeof(RunManager), "WinRun",             typeof(Lifecycle), "BeforeRunTerminatedPrefix", null);
        P(typeof(RunManager), "Abandon",            typeof(Lifecycle), "BeforeRunTerminatedPrefix", null);
        P(typeof(RunHistoryUtilities), "CreateRunHistoryEntry", typeof(MenuAbandon), null, "CreateRunHistoryEntryPostfix");
        P(typeof(LocManager), "Initialize",          typeof(BaseLibBridge), null, "LocManagerInitializePostfix");

        // ラン全体 (階ごとの記録)
        P(typeof(RunManager), "UpdatePlayerStatsInMapPointHistory", typeof(FloorRecorder), null, "UpdatePlayerStatsPostfix");
        P(typeof(Hook),       "AfterRewardTaken",   typeof(FloorRecorder), null, "AfterRunActionPostfix");
        P(typeof(Hook),       "AfterRestSiteHeal",  typeof(FloorRecorder), null, "AfterRunActionPostfix");
        P(typeof(Hook),       "AfterRestSiteSmith", typeof(FloorRecorder), null, "AfterRunActionPostfix");
        P(typeof(RewardsSet), "Offer", typeof(CardRewardRecorder), "RewardsSetOfferPrefix", null);
        P(typeof(CardReward), "OnSelect", typeof(CardRewardRecorder), "CardRewardOnSelectPrefix", null);
        P(typeof(CardRewardAlternative), "Generate", typeof(CardRewardRecorder), null, "GeneratePostfix");
        P(typeof(EventModel), "SetEventState", typeof(EventOptionsRecorder), "SetEventStatePrefix", null);
        P(typeof(MerchantSynchronizer), "OnMerchantEntered", typeof(ShopRecorder), null, "OnMerchantEnteredPostfix");
        P(typeof(MerchantEntry), "InvokePurchaseCompleted", typeof(ShopRecorder), null, "PurchaseCompletedPostfix");
        P(typeof(CardSelectCmd), "FromChooseACardScreen", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(PlayerChoiceContext), typeof(IReadOnlyList<CardModel>), typeof(Player), typeof(bool));
        P(typeof(CardSelectCmd), "FromSimpleGridForRewards", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(PlayerChoiceContext), typeof(List<CardCreationResult>), typeof(Player), typeof(CardSelectorPrefs));
        P(typeof(CardSelectCmd), "FromSimpleGrid", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(PlayerChoiceContext), typeof(IReadOnlyList<CardModel>), typeof(Player), typeof(CardSelectorPrefs));
        P(typeof(CardSelectCmd), "FromDeckForUpgrade", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(Player), typeof(CardSelectorPrefs));
        P(typeof(CardSelectCmd), "FromDeckForTransformation", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(Player), typeof(CardSelectorPrefs), typeof(Func<CardModel, CardTransformation>));
        P(typeof(CardSelectCmd), "FromDeckForEnchantment", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(Player), typeof(EnchantmentModel), typeof(int), typeof(CardSelectorPrefs));
        P(typeof(CardSelectCmd), "FromDeckForEnchantment", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(Player), typeof(EnchantmentModel), typeof(int), typeof(Func<CardModel?, bool>), typeof(CardSelectorPrefs));
        P(typeof(CardSelectCmd), "FromDeckForEnchantment", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(IReadOnlyList<CardModel>), typeof(EnchantmentModel), typeof(int), typeof(CardSelectorPrefs));
        P(typeof(CardSelectCmd), "FromDeckForRemoval", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(Player), typeof(CardSelectorPrefs), typeof(Func<CardModel, bool>));
        P(typeof(CardSelectCmd), "FromDeckGeneric", typeof(CardSelectRecorder), "CardSelectCmdPrefix", "CardSelectCmdPostfix", typeof(Player), typeof(CardSelectorPrefs), typeof(Func<CardModel, bool>), typeof(Func<CardModel, int>));
        P(typeof(NDeckUpgradeSelectScreen), "ShowScreen", typeof(CardSelectRecorder), "UpgradeScreenPrefix", null, typeof(IReadOnlyList<CardModel>), typeof(CardSelectorPrefs), typeof(IRunState));
        P(typeof(NDeckTransformSelectScreen), "ShowScreen", typeof(CardSelectRecorder), "TransformScreenPrefix", null, typeof(IReadOnlyList<CardModel>), typeof(Func<CardModel, CardTransformation>), typeof(CardSelectorPrefs));
        P(typeof(NDeckEnchantSelectScreen), "ShowScreen", typeof(CardSelectRecorder), "EnchantScreenPrefix", null, typeof(IReadOnlyList<CardModel>), typeof(EnchantmentModel), typeof(int), typeof(CardSelectorPrefs));
        P(typeof(NDeckCardSelectScreen), "Create", typeof(CardSelectRecorder), "DeckScreenPrefix", null, typeof(IReadOnlyList<CardModel>), typeof(CardSelectorPrefs));
        P(typeof(NSimpleCardSelectScreen), "Create", typeof(CardSelectRecorder), "SimpleScreenPrefix", null, typeof(IReadOnlyList<CardModel>), typeof(CardSelectorPrefs));
        P(typeof(NSimpleCardSelectScreen), "Create", typeof(CardSelectRecorder), "SimpleRewardScreenPrefix", null, typeof(IReadOnlyList<CardCreationResult>), typeof(CardSelectorPrefs));
        P(typeof(NChooseACardSelectionScreen), "ShowScreen", typeof(CardSelectRecorder), "ChooseACardScreenPrefix", null, typeof(IReadOnlyList<CardModel>), typeof(bool));
        P(typeof(MerchantCardEntry),        "OnTryPurchaseInternal", typeof(FloorRecorder), null, "MerchantCardPurchasePostfix");
        P(typeof(MerchantPotionEntry),      "OnTryPurchaseInternal", typeof(FloorRecorder), null, "MerchantPotionPurchasePostfix");
        P(typeof(MerchantRelicEntry),       "OnTryPurchaseInternal", typeof(FloorRecorder), null, "MerchantRelicPurchasePostfix");
        P(typeof(MerchantCardRemovalEntry), "OnTryPurchaseInternal", typeof(FloorRecorder), null, "MerchantCardRemovalPurchasePostfix", typeof(MerchantInventory), typeof(bool));

        // 戦闘
        P(typeof(CreatureCmd), "Damage",           typeof(ModifierLog), "DamageScopePrefix", "DamageScopePostfix", typeof(PlayerChoiceContext), typeof(IEnumerable<DamageTargetData>), typeof(decimal), typeof(ValueProp), typeof(Creature), typeof(CardModel), typeof(CardPlay), typeof(ModifyDamageHookType));
        P(typeof(CardModel), "OnPlayWrapper",      typeof(CardPlayScope), "Prefix", "Postfix", typeof(PlayerChoiceContext), typeof(Creature), typeof(bool), typeof(ResourceInfo), typeof(bool));
        P(typeof(OrbCmd), "Channel",               typeof(SourceContext), "ChannelPrefix", "ChannelPostfix", typeof(PlayerChoiceContext), typeof(OrbModel), typeof(Player));
        P(typeof(Hook), "ModifyDamage",            typeof(CombatRecorder), null, "ModifyDamagePostfix");
        P(typeof(Hook), "AfterDamageGiven",        typeof(CombatRecorder), null, "AfterDamageGivenPostfix");
        P(typeof(Hook), "AfterCurrentHpChanged",   typeof(CombatRecorder), null, "AfterCurrentHpChangedPostfix");
        P(typeof(Hook), "AfterBlockGained",        typeof(CombatRecorder), null, "AfterBlockGainedPostfix");
        P(typeof(Hook), "AfterBlockCleared",       typeof(CombatRecorder), null, "AfterBlockClearedPostfix");
        P(typeof(Hook), "ModifyHpLost",            typeof(CombatRecorder), null, "ModifyHpLostPostfix");
        P(typeof(Hook), "AfterEnergySpent",        typeof(CombatRecorder), null, "AfterEnergySpentPostfix");
        P(typeof(Hook), "AfterCardPlayed",         typeof(CombatRecorder), null, "AfterCardPlayedPostfix");
        P(typeof(Hook), "AfterCardDrawn",          typeof(CombatRecorder), null, "AfterCardDrawnPostfix");
        P(typeof(Hook), "AfterPowerAmountChanged", typeof(CombatRecorder), null, "AfterPowerAmountChangedPostfix");
        P(typeof(Hook), "AfterPotionUsed",         typeof(CombatRecorder), null, "AfterPotionUsedPostfix");
    }

    private static int _patchOk, _patchFailed;

    public static void Initialize()
    {
        if (_harmony != null) return;

        try
        {
            _harmony = new Harmony(HarmonyId);

            PatchTable();
            if (FloorRecorder.PlayerField == null) { _patchFailed++; }
            if (Lifecycle.StateGetter == null)     { _patchFailed++; }
            Log.Info($"[StsStats] Patch table: {_patchOk} ok, {_patchFailed} failed");

            SourceContext.AutoPatch(_harmony);
            SourceContext.PatchHookDispatch(_harmony);

            StatsLogger.Initialize();

            string sessionDir = Path.Combine(SafeUserDataDir(), "sts_stats_sessions");
            SessionStore = new RunSessionStore(sessionDir);
            Log.Info($"[StsStats] Session store: {sessionDir}");

            SessionConfig.Load();
            if (SessionConfig.HttpEnabled)
            {
                ApiClient  = new ApiClient(SessionConfig.BackendUrl);
                HttpSender = new HttpSender(ApiClient);
                Log.Info($"[StsStats] HTTP enabled, backend: {SessionConfig.BackendUrl}");
            }
            else
            {
                Log.Info("[StsStats] HTTP disabled (backend URL is empty), JSONL only");
            }

            Log.Info("[StsStats] Initialized successfully");

            // ModelDb が準備済みなら起動直後にカタログを書き出す (未準備なら部屋に入ったときに再試行)
            try { CatalogDumper.DumpOnce(); } catch { }
        }
        catch (Exception ex)
        {
            Log.Error($"[StsStats] Initialization failed: {ex}");
        }
    }

    /// <summary>patch を 1 件当てる。見つからない・当たらない場合はエラーログを出して数える (黙って続けない)。</summary>
    private static void P(Type target, string method, Type patchClass, string? prefix, string? postfix, params Type[] args)
    {
        string label = $"{target.Name}.{method}";
        try
        {
            MethodBase? original = args.Length > 0
                ? AccessTools.Method(target, method, args)
                : AccessTools.Method(target, method);
            if (original == null) throw new MissingMethodException(target.Name, method);

            HarmonyMethod? pre  = prefix  != null ? new HarmonyMethod(AccessTools.Method(patchClass, prefix)  ?? throw new MissingMethodException(patchClass.Name, prefix))  : null;
            HarmonyMethod? post = postfix != null ? new HarmonyMethod(AccessTools.Method(patchClass, postfix) ?? throw new MissingMethodException(patchClass.Name, postfix)) : null;
            _harmony!.Patch(original, prefix: pre, postfix: post);
            _patchOk++;
            Log.Info($"[StsStats] Patched: {label}");
        }
        catch (Exception ex)
        {
            _patchFailed++;
            Log.Error($"[StsStats] PATCH FAILED: {label}: {ex.Message}");
        }
    }

    private static string SafeUserDataDir()
    {
        try { return OS.GetUserDataDir(); }
        catch { return "/tmp"; }
    }
}
