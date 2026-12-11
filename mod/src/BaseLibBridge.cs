using System;
using System.Linq;
using System.Reflection;
using System.Runtime.Loader;
using MegaCrit.Sts2.Core.Logging;

namespace StsStats;

/// <summary>
/// BaseLib 用の DLL (StsStatsBaseLib.dll) の mod 設定画面を登録する。
/// ゲームはマニフェストの extra_dlls にある StsStatsBaseLib.dll を StsStats.dll と同じ場所に読み込む。
/// StsStatsBaseLib.dll は StsStats.dll を参照するので、StsStats.dll からは型の名前で呼ぶ。
/// </summary>
internal static class BaseLibBridge
{
    private const string AdapterAssembly = "StsStatsBaseLib";
    private const string AdapterType = "StsStatsBaseLib.Entry";
    private static bool _done;

    /// <summary>
    /// LocManager.Initialize の後。設定画面の文言を翻訳の表に足すので、翻訳を読み込んだ後に呼ぶ。
    /// </summary>
    public static void LocManagerInitializePostfix()
    {
        if (_done) return;
        _done = true;
        try
        {
            var context = AssemblyLoadContext.GetLoadContext(typeof(BaseLibBridge).Assembly)
                ?? throw new InvalidOperationException("no AssemblyLoadContext for StsStats");
            var adapter = context.Assemblies.FirstOrDefault(a => a.GetName().Name == AdapterAssembly)
                ?? throw new InvalidOperationException($"{AdapterAssembly} is not loaded (extra_dlls in StsStats.json)");
            adapter.GetType(AdapterType, throwOnError: true)!
                .GetMethod("Register", BindingFlags.Public | BindingFlags.Static)!
                .Invoke(null, null);
            Log.Info("[StsStats] BaseLib mod config registered");
        }
        catch (Exception ex) { Log.Error($"[StsStats] BaseLib mod config failed: {ex}"); }
    }
}
