using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Serialization;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Models;

namespace StsStats;

/// <summary>
/// card_select_offered の payload (docs/spec/api.md「card_select_offered」) を、カードを選ぶ画面の値から組み立てる。
/// mod のほかの部分に依存しないので、サーバー側の変換を確かめるヘッドレスエンジンにも同じファイルを組み込める。
/// </summary>
internal sealed class CardSelectPayload : PlayerStatePayload
{
    /// <summary>
    /// method は画面を開いたゲームの CardSelectCmd のメソッド名、promptTable と promptKey は画面の説明文
    /// (CardSelectorPrefs.Prompt)、source は選ばせたカードやレリック、enchantment はエンチャントを付ける画面のエンチャント。
    /// </summary>
    public CardSelectPayload(Player player, IReadOnlyList<CardModel> options, int minSelect, int maxSelect, bool cancelable,
        string method, string? promptTable, string? promptKey, AbstractModel? source, EnchantmentModel? enchantment)
        : base(player)
    {
        var deck = player.Deck.Cards.ToList();
        bool upgrade = method.Contains("ForUpgrade");
        Options = options.Select(c => (object)new
        {
            deck_index = deck.IndexOf(c) is var i and >= 0 ? i : (int?)null,
            card = Card(c),
            // 鍛える画面では、画面が鍛えたあとのカードを見せる。デッキのカードを複製して強化したもので、デッキは変わらない
            upgraded = upgrade && c.IsUpgradable ? Card(UpgradedCopy(c)) : null,
        }).ToList();
        MinSelect = minSelect;
        MaxSelect = maxSelect;
        Cancelable = cancelable;
        Method = method;
        PromptTable = promptTable;
        PromptKey = promptKey;
        SourceId = source == null ? null : $"{source.Id.Category}.{source.Id.Entry}";
        EnchantmentId = enchantment == null ? null : $"{enchantment.Id.Category}.{enchantment.Id.Entry}";
    }

    [JsonPropertyName("options")] public List<object> Options { get; }
    [JsonPropertyName("min_select")] public int MinSelect { get; }
    [JsonPropertyName("max_select")] public int MaxSelect { get; }
    [JsonPropertyName("cancelable")] public bool Cancelable { get; }
    [JsonPropertyName("method")] public string Method { get; }
    [JsonPropertyName("prompt_table")] public string? PromptTable { get; }
    [JsonPropertyName("prompt_key")] public string? PromptKey { get; }
    [JsonPropertyName("source_id")] public string? SourceId { get; }
    [JsonPropertyName("enchantment_id")] public string? EnchantmentId { get; }

    private static CardModel UpgradedCopy(CardModel c)
    {
        var copy = (CardModel)c.ClonePreservingMutability();
        copy.UpgradeInternal();
        return copy;
    }
}
