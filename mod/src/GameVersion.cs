using MegaCrit.Sts2.Core.Modding;

namespace StsStats;

/// <summary>
/// ゲームのバージョン (例 "v0.115.0")。ゲームが mod に公開している ModHelper.GetGameVersion で読む。
/// 読めなければ null で、サーバにはバージョンを送らない。
/// </summary>
internal static class GameVersion
{
    public static string? Current => ModHelper.GetGameVersion();
}
