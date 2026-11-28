using System;
using MegaCrit.Sts2.Core.Entities.Merchant;
using MegaCrit.Sts2.Core.Logging;
using MegaCrit.Sts2.Core.Multiplayer.Game;
using MegaCrit.Sts2.Core.Rooms;
using MegaCrit.Sts2.Core.Runs;

namespace StsStats;

/// <summary>
/// ショップで買い物を選ぶ時点の状態 (docs/spec/api.md「shop_offered」)。
/// サーバーが AI の評価の入力を作るための値を、ゲームが持っている値のまま送る。
/// </summary>
internal static class ShopRecorder
{
    /// <summary>MerchantSynchronizer.OnMerchantEntered の Postfix。ゲームはここで全員分の品ぞろえを作る。</summary>
    public static void OnMerchantEnteredPostfix(MerchantSynchronizer __instance)
    {
        try
        {
            var run = Lifecycle.Run;
            // 偽の商人のイベントは品ぞろえを別に作るので、ここでは本物のショップだけを扱う
            if (run?.CurrentRoom is not MerchantRoom) return;
            foreach (var player in run.Players) Emit(__instance.GetInventoryFor(player));
        }
        catch (Exception ex) { Log.Error($"[StsStats] MerchantSynchronizer.OnMerchantEntered postfix error: {ex.Message}"); }
    }

    /// <summary>
    /// MerchantEntry.InvokePurchaseCompleted の Postfix。ゲームは買ったものを渡し、品ぞろえを補充してから呼ぶ。
    /// 買ったあとの品ぞろえで、次の買い物を選ぶ時点の状態を送る。
    /// </summary>
    public static void PurchaseCompletedPostfix(MerchantEntry __instance)
    {
        try
        {
            var player = __instance.Player;
            if (player.RunState.CurrentRoom is not MerchantRoom) return;
            Emit(RunManager.Instance.MerchantSynchronizer.GetInventoryFor(player));
        }
        catch (Exception ex) { Log.Error($"[StsStats] MerchantEntry.InvokePurchaseCompleted postfix error: {ex.Message}"); }
    }

    private static void Emit(MerchantInventory inventory)
    {
        Lifecycle.Track(inventory.Player.RunState);
        EventBuffer.EmitGlobalEvent("shop_offered", Identity.Of(inventory.Player), new ShopPayload(inventory));
    }
}
