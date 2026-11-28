using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using MegaCrit.Sts2.Core.CardSelection;
using MegaCrit.Sts2.Core.Combat;
using MegaCrit.Sts2.Core.Context;
using MegaCrit.Sts2.Core.Entities.Cards;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Models;
using MegaCrit.Sts2.Core.Runs;

namespace StsStats;

/// <summary>
/// 戦闘の外でカードを選ぶ画面を開いた時点の状態 (docs/spec/api.md「card_select_offered」)。
/// 画面の目的 (CardSelectCmd のメソッド名) と選ばせたものは CardSelectCmd の入口で覚え、選択肢は画面を作る関数の入口で受け取る。
/// 画面は自分の分しか開かないので、マルチプレイでもホストのプレイヤーの分だけを送る。
/// </summary>
internal static class CardSelectRecorder
{
    private sealed record Purpose(string Method, AbstractModel? Source, EnchantmentModel? Enchantment);

    // CardSelectCmd のメソッドは入れ子に呼ばれる (FromDeckForRemoval が FromDeckGeneric を呼ぶなど)。一番外の呼び出しの目的を使う
    private static Purpose? _purpose;
    private static int _depth;

    /// <summary>CardSelectCmd の各メソッドの Prefix。画面は最初の await より前に同期で開くので、Postfix で消すまでの間に使われる。</summary>
    public static void CardSelectCmdPrefix(object[] __args, MethodBase __originalMethod)
    {
        try
        {
            if (_depth++ > 0) return;
            var ps = __originalMethod.GetParameters();
            int si = Array.FindIndex(ps, q => q.Name == "source");
            _purpose = new Purpose(__originalMethod.Name,
                si >= 0 && si < __args.Length ? __args[si] as AbstractModel : null,
                __args.OfType<EnchantmentModel>().FirstOrDefault());
        }
        catch (Exception ex) { Log.Error($"[StsStats] CardSelectCmd prefix error: {ex.Message}"); }
    }

    /// <summary>CardSelectCmd の各メソッドの Postfix。async のメソッドは最初の await で戻るので、画面を開いたあとに呼ばれる。</summary>
    public static void CardSelectCmdPostfix()
    {
        if (--_depth <= 0) { _depth = 0; _purpose = null; }
    }

    // 画面を作る関数の Prefix。引数は各関数の引数の名前に結び付く
    public static void UpgradeScreenPrefix(IReadOnlyList<CardModel> cards, CardSelectorPrefs prefs) => Emit(cards, prefs.MinSelect, prefs.MaxSelect, prefs);
    public static void TransformScreenPrefix(IReadOnlyList<CardModel> cards, CardSelectorPrefs prefs) => Emit(cards, prefs.MinSelect, prefs.MaxSelect, prefs);
    public static void EnchantScreenPrefix(IReadOnlyList<CardModel> cards, CardSelectorPrefs prefs) => Emit(cards, prefs.MinSelect, prefs.MaxSelect, prefs);
    public static void DeckScreenPrefix(IReadOnlyList<CardModel> cards, CardSelectorPrefs prefs) => Emit(cards, prefs.MinSelect, prefs.MaxSelect, prefs);
    public static void SimpleScreenPrefix(IReadOnlyList<CardModel> cards, CardSelectorPrefs prefs) => Emit(cards, prefs.MinSelect, prefs.MaxSelect, prefs);
    public static void SimpleRewardScreenPrefix(IReadOnlyList<CardCreationResult> cards, CardSelectorPrefs prefs) =>
        Emit(cards.Select(c => c.Card).ToList(), prefs.MinSelect, prefs.MaxSelect, prefs);

    /// <summary>3 枚から 1 枚を選ぶ画面。飛ばせるときは 0 枚でもよい。説明文と閉じるボタンは無い。</summary>
    public static void ChooseACardScreenPrefix(IReadOnlyList<CardModel> cards, bool canSkip) => Emit(cards, canSkip ? 0 : 1, 1, null);

    private static void Emit(IReadOnlyList<CardModel> cards, int minSelect, int maxSelect, CardSelectorPrefs? prefs)
    {
        try
        {
            if (CombatManager.Instance.IsInProgress) return;
            var run = Lifecycle.Run;
            if (run == null || LocalContext.GetMe(run) is not { } me) return;
            var purpose = _purpose ?? new Purpose(prefs == null ? "FromChooseACardScreen" : "", null, null);
            bool cancelable = prefs?.Cancelable ?? false;
            int max = Math.Min(maxSelect, cards.Count);
            int min = Math.Min(minSelect, max);
            // 鍛える画面は、鍛えられるカードがあれば閉じられず、1 枚は選ぶ扱いにする (AI の学習に使ったエンジンと同じ)
            bool upgrade = purpose.Method == "FromDeckForUpgrade" && max > 0;
            if (upgrade) min = Math.Max(min, 1);
            // 選べるものが無いか、全部を選ぶしかないときは、選ぶ判断ではない (エンジンも判断にしない)
            if (max == 0 || (min == max && max == cards.Count && !(cancelable && !upgrade))) return;
            Lifecycle.Track(run);
            EventBuffer.EmitGlobalEvent("card_select_offered", Identity.Of(me), new CardSelectPayload(me, cards, minSelect, maxSelect, cancelable,
                purpose.Method, prefs?.Prompt?.LocTable, prefs?.Prompt?.LocEntryKey, purpose.Source, purpose.Enchantment));
        }
        catch (Exception ex) { Log.Error($"[StsStats] card selection screen prefix error: {ex.Message}"); }
    }
}
