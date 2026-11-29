<script lang="ts">
  // 1 階分の詳細 (spec run-overview.md「階の詳細」): 入手・デッキ改造・ショップ購入・選択。空のグループは出さない (CLAUDE.md §3.3)。
  import type { FloorSummary } from '../lib/runOverview';
  import { useSession } from '../lib/session';
  import { cardTip, relicTip, potionTip, enchantmentTip } from '../lib/tips';
  import CardChip from './ui/CardChip.svelte';
  import Chip from './ui/Chip.svelte';
  import EmptyState from './ui/EmptyState.svelte';
  import InfoTip from './ui/InfoTip.svelte';
  import { floorCardEvaluations, floorEventEvaluations, floorShopEvaluations, floorCardSelectEvaluations, cardSelectLabel, eventOptionLabel, formatProb, alternativeLabel, statusText, EVALUATION_HELP } from '../lib/cardEvaluations';

  interface Props { f: FloorSummary }
  let { f }: Props = $props();
  const s = useSession();
  const name = (id: string, n?: string) => n ?? s.cardNames[id] ?? id;

  let hasAcq     = $derived(f.cards_obtained.length + f.relics_obtained.length + f.potions_obtained.length > 0);
  let hasDeckMod = $derived(f.cards_upgraded.length + f.cards_enchanted.length + f.cards_transformed.length + f.cards_removed.length > 0);
  let hasShop    = $derived(f.shop_purchases.length > 0);
  let hasChoice  = $derived(f.rest_options.length + f.event_choices.length + f.card_choices.length > 0);
  let evals      = $derived(floorCardEvaluations(s.doc.card_reward_evaluations, s.player, f.floor));
  let eventEvals = $derived(floorEventEvaluations(s.doc.event_evaluations, s.player, f.floor));
  let shopEvals  = $derived(floorShopEvaluations(s.doc.shop_evaluations, s.player, f.floor));
  let selectEvals = $derived(floorCardSelectEvaluations(s.doc.card_select_evaluations, s.player, f.floor));
  let hasEval    = $derived(evals.length > 0 || eventEvals.length > 0 || shopEvals.length > 0 || selectEvals.length > 0);
  const cardLabel = (id: string, upgraded: boolean) => s.catalog?.card(id, upgraded)?.name ?? (s.cardNames[id] ?? id) + (upgraded ? '+' : '');
</script>

{#snippet group(title: string, body: import('svelte').Snippet)}
  <section class="bg-bg-1 border border-bg-3 rounded-lg p-4">
    <h2 class="text-base font-semibold text-slate-100 mb-3">{title}</h2>
    {@render body()}
  </section>
{/snippet}

{#snippet kv(label: string, body: import('svelte').Snippet)}
  <div class="grid grid-cols-1 sm:grid-cols-[7rem_1fr] gap-x-3 gap-y-1 items-start py-1">
    <div class="text-xs text-slate-400 sm:pt-1">{label}</div>
    <div class="flex flex-wrap gap-1.5">{@render body()}</div>
  </div>
{/snippet}

<div class="space-y-4">
  {#if hasAcq}
    {#snippet acq()}
      {#if f.cards_obtained.length > 0}
        {#snippet b()}{#each f.cards_obtained as c}<CardChip label={name(c.card_id, c.card_name)} rarity={c.card_rarity} upgraded={!!c.is_upgraded} enchanted={!!c.enchantment_id} tip={cardTip(s.catalog, c.card_id, !!c.is_upgraded, c.enchantment_id)} />{/each}{/snippet}
        {@render kv('カード', b)}
      {/if}
      {#if f.relics_obtained.length > 0}
        {#snippet b()}{#each f.relics_obtained as r}<Chip label={r.relic_name ?? r.relic_id} tip={relicTip(s.catalog, r.relic_id)} />{/each}{/snippet}
        {@render kv('レリック', b)}
      {/if}
      {#if f.potions_obtained.length > 0}
        {#snippet b()}{#each f.potions_obtained as p}<Chip label={p.potion_name ?? p.potion_id} tip={potionTip(s.catalog, p.potion_id)} />{/each}{/snippet}
        {@render kv('ポーション', b)}
      {/if}
    {/snippet}
    {@render group('入手', acq)}
  {/if}

  {#if hasDeckMod}
    {#snippet mod()}
      {#if f.cards_upgraded.length > 0}
        {#snippet b()}{#each f.cards_upgraded as c}<CardChip label={name(c.card_id, c.card_name)} rarity={c.card_rarity} upgraded tip={cardTip(s.catalog, c.card_id, true)} />{/each}{/snippet}
        {@render kv('アップグレード', b)}
      {/if}
      {#if f.cards_enchanted.length > 0}
        {#snippet b()}{#each f.cards_enchanted as e}<Chip label={name(e.card_id, e.card_name)} sub={`← ${e.enchantment_name ?? s.catalog?.enchantment(e.enchantment_id)?.name ?? e.enchantment_id}`} tip={enchantmentTip(s.catalog, e.enchantment_id)} />{/each}{/snippet}
        {@render kv('エンチャント', b)}
      {/if}
      {#if f.cards_transformed.length > 0}
        {#snippet b()}{#each f.cards_transformed as t}
          <span class="inline-flex items-center gap-1">
            <CardChip label={name(t.from.card_id, t.from.card_name)} rarity={t.from.card_rarity} upgraded={!!t.from.is_upgraded} enchanted={!!t.from.enchantment_id} tip={cardTip(s.catalog, t.from.card_id, !!t.from.is_upgraded, t.from.enchantment_id)} />
            <span class="text-slate-500" aria-label="から">→</span>
            <CardChip label={name(t.to.card_id, t.to.card_name)} rarity={t.to.card_rarity} upgraded={!!t.to.is_upgraded} enchanted={!!t.to.enchantment_id} tip={cardTip(s.catalog, t.to.card_id, !!t.to.is_upgraded, t.to.enchantment_id)} />
          </span>
        {/each}{/snippet}
        {@render kv('変化', b)}
      {/if}
      {#if f.cards_removed.length > 0}
        {#snippet b()}{#each f.cards_removed as c}<Chip label={name(c.card_id, c.card_name)} tip={cardTip(s.catalog, c.card_id, false)} />{/each}{/snippet}
        {@render kv('除去', b)}
      {/if}
    {/snippet}
    {@render group('デッキ改造', mod)}
  {/if}

  {#if hasShop}
    {#snippet shop()}
      <div class="flex flex-wrap gap-1.5">
        {#each f.shop_purchases as p}
          {@const price = p.gold_spent != null ? `${p.gold_spent}G` : ''}
          {#if p.kind === 'card'}
            <CardChip label={p.name || name(p.id)} rarity={p.rarity} upgraded={!!p.is_upgraded} enchanted={!!p.enchantment_id} suffix={price} tip={cardTip(s.catalog, p.id, !!p.is_upgraded, p.enchantment_id)} />
          {:else if p.kind === 'relic'}
            <Chip label={p.name || p.id} sub={price} subClass="text-yellow-400" tip={relicTip(s.catalog, p.id)} />
          {:else}
            <Chip label={p.name || p.id} sub={price} subClass="text-yellow-400" tip={potionTip(s.catalog, p.id)} />
          {/if}
        {/each}
      </div>
    {/snippet}
    {@render group('ショップ購入', shop)}
  {/if}

  {#if hasChoice}
    {#snippet choice()}
      {#if f.rest_options.length > 0}
        {#snippet b()}{#each f.rest_options as o}<Chip label={s.catalog?.restSiteOption(o)?.name ?? o} />{/each}{/snippet}
        {@render kv('休憩所', b)}
      {/if}
      {#if f.event_choices.length > 0}
        {#snippet b()}{#each f.event_choices as c}<Chip label={c.title} />{/each}{/snippet}
        {@render kv('イベント', b)}
      {/if}
      {#if f.card_choices.length > 0}
        {#snippet b()}{#each f.card_choices as g}{#each g.choices as c}<CardChip label={c.card_name || name(c.card_id)} rarity={c.card_rarity} upgraded={!!c.is_upgraded} enchanted={!!c.enchantment_id} skipped={!c.was_picked} tip={cardTip(s.catalog, c.card_id, !!c.is_upgraded, c.enchantment_id)} />{/each}{/each}{/snippet}
        {@render kv('カード選択肢', b)}
      {/if}
    {/snippet}
    {@render group('選択', choice)}
  {/if}

  {#if hasEval}
    <section class="bg-bg-1 border border-bg-3 rounded-lg p-4">
      <h2 class="text-base font-semibold text-slate-100 mb-3 flex items-center gap-2">AI の評価<InfoTip text={EVALUATION_HELP} label="AI の評価の説明" align="left" /></h2>
      {#each evals as e, i (e.event_id)}
        {@const probs = e.status === 'ok' ? [...(e.card_probs ?? []), ...e.alternatives.map(a => e.alternative_probs?.[a] ?? 0)] : []}
        {@const top = probs.length > 0 ? Math.max(...probs) : -1}
        {@const sub = (p: number | undefined) => (p == null ? '' : formatProb(p))}
        {@const cls = (p: number | undefined) => (p != null && p === top ? 'text-slate-100 font-semibold' : 'text-slate-400')}
        {#snippet b()}
          {#each e.offered as c, j}
            <CardChip label={cardLabel(c.card_id, c.upgrade_level > 0)} rarity={s.catalog?.card(c.card_id)?.rarity} upgraded={c.upgrade_level > 0} enchanted={c.enchanted}
                      sub={sub(e.card_probs?.[j])} subClass={cls(e.card_probs?.[j])} tip={cardTip(s.catalog, c.card_id, c.upgrade_level > 0)} />
          {/each}
          {#if e.status === 'ok'}
            {#each e.alternatives as a}<Chip label={alternativeLabel(a)} sub={sub(e.alternative_probs?.[a])} subClass="{cls(e.alternative_probs?.[a])} text-xs tabular" />{/each}
          {:else}
            <span class="text-sm text-slate-400 self-center">{statusText(e.status)}</span>
          {/if}
        {/snippet}
        <div class="py-1.5 space-y-1">
          <div class="text-xs text-slate-400">{evals.length > 1 ? `カード報酬 ${i + 1}` : 'カード報酬'}</div>
          <div class="flex flex-wrap gap-1.5">{@render b()}</div>
        </div>
      {/each}
      {#each eventEvals as a, i (a.event_id)}
        <!-- 選べない選択肢と、AI の候補に入らない選択肢 (確率が null) は出さない (spec run-overview.md「AI の評価」) -->
        {@const shown = a.options.map((o, j) => ({ o, p: a.option_probs?.[j] ?? undefined }))
          .filter(x => !x.o.is_locked && (a.status !== 'ok' || x.p != null))}
        {@const top = a.status === 'ok' ? Math.max(...shown.map(x => x.p ?? -1)) : -1}
        {@const kind = a.is_ancient ? 'エンシェント' : 'イベント'}
        {@const sameKind = eventEvals.filter(e => e.is_ancient === a.is_ancient)}
        <div class="py-1.5 space-y-1">
          <div class="text-xs text-slate-400">{sameKind.length > 1 ? `${kind} ${sameKind.indexOf(a) + 1}` : kind}</div>
          <div class="flex flex-wrap gap-1.5">
            {#each shown as x}
              <Chip label={eventOptionLabel(x.o, id => s.catalog?.relic(id)?.name)} tip={x.o.relic_id ? relicTip(s.catalog, x.o.relic_id) : undefined}
                    sub={x.p == null ? '' : formatProb(x.p)} subClass="{x.p != null && x.p === top ? 'text-slate-100 font-semibold' : 'text-slate-400'} text-xs tabular" />
            {/each}
            {#if a.status !== 'ok'}<span class="text-sm text-slate-400 self-center">{statusText(a.status)}</span>{/if}
          </div>
        </div>
      {/each}
      {#each selectEvals as cs (cs.event_id)}
        {@const top = cs.status === 'ok' ? Math.max(cs.skip_prob ?? -1, ...(cs.card_probs ?? [])) : -1}
        {@const cls = (p: number | undefined) => `${p != null && p === top ? 'text-slate-100 font-semibold' : 'text-slate-400'} text-xs tabular`}
        <div class="py-1.5 space-y-1">
          <div class="text-xs text-slate-400">{cardSelectLabel(cs.prompt_key)}</div>
          <div class="flex flex-wrap gap-1.5">
            {#each cs.options as c, j}
              <CardChip label={cardLabel(c.card_id, c.upgrade_level > 0)} rarity={s.catalog?.card(c.card_id)?.rarity} upgraded={c.upgrade_level > 0} enchanted={c.enchanted}
                        sub={cs.card_probs?.[j] == null ? '' : formatProb(cs.card_probs[j])} subClass={cls(cs.card_probs?.[j])} tip={cardTip(s.catalog, c.card_id, c.upgrade_level > 0)} />
            {/each}
            {#if cs.status === 'ok'}
              {#if cs.skip_prob != null}<Chip label="スキップ" sub={formatProb(cs.skip_prob)} subClass={cls(cs.skip_prob)} />{/if}
            {:else}
              <span class="text-sm text-slate-400 self-center">{statusText(cs.status)}</span>
            {/if}
          </div>
        </div>
      {/each}
      {#each shopEvals as sh, i (sh.event_id)}
        <!-- 買える商品と店を出ることだけを出す。買えない商品と売り切れは出さない (spec run-overview.md「AI の評価」) -->
        {@const shown = sh.entries.map((e, j) => ({ e, p: sh.entry_probs?.[j] ?? undefined }))
          .filter(x => sh.status === 'ok' ? x.p != null : x.e.is_stocked && x.e.enough_gold)}
        {@const top = sh.status === 'ok' ? Math.max(sh.leave_prob ?? -1, ...shown.map(x => x.p ?? -1)) : -1}
        {@const cls = (p: number | undefined) => `${p != null && p === top ? 'text-slate-100 font-semibold' : 'text-slate-400'} text-xs tabular`}
        <div class="py-1.5 space-y-1">
          <div class="text-xs text-slate-400">{shopEvals.length > 1 ? `ショップ ${i + 1}` : 'ショップ'}</div>
          <div class="flex flex-wrap gap-1.5">
            {#each shown as x}
              {#if x.e.kind === 'card' && x.e.card_id}
                <CardChip label={cardLabel(x.e.card_id, x.e.upgrade_level > 0)} rarity={s.catalog?.card(x.e.card_id)?.rarity} upgraded={x.e.upgrade_level > 0} enchanted={x.e.enchanted}
                          sub={x.p == null ? '' : formatProb(x.p)} subClass={cls(x.p)} tip={cardTip(s.catalog, x.e.card_id, x.e.upgrade_level > 0)} />
              {:else if x.e.kind === 'relic' && x.e.relic_id}
                <Chip label={s.catalog?.relic(x.e.relic_id)?.name ?? x.e.relic_id} tip={relicTip(s.catalog, x.e.relic_id)} sub={x.p == null ? '' : formatProb(x.p)} subClass={cls(x.p)} />
              {:else if x.e.kind === 'potion' && x.e.potion_id}
                <Chip label={s.catalog?.potion(x.e.potion_id)?.name ?? x.e.potion_id} tip={potionTip(s.catalog, x.e.potion_id)} sub={x.p == null ? '' : formatProb(x.p)} subClass={cls(x.p)} />
              {:else}
                <Chip label="カードの削除" sub={x.p == null ? '' : formatProb(x.p)} subClass={cls(x.p)} />
              {/if}
            {/each}
            {#if sh.status === 'ok'}
              <Chip label="店を出る" sub={sh.leave_prob == null ? '' : formatProb(sh.leave_prob)} subClass={cls(sh.leave_prob)} />
            {:else}
              <span class="text-sm text-slate-400 self-center">{statusText(sh.status)}</span>
            {/if}
          </div>
        </div>
      {/each}
    </section>
  {/if}

  {#if !hasAcq && !hasDeckMod && !hasShop && !hasChoice && !hasEval}
    <div class="bg-bg-1 border border-bg-3 rounded-lg"><EmptyState title="変化なし" hint="この階に記録された入手・改造・選択はありません。" /></div>
  {/if}
</div>
