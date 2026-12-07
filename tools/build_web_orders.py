"""Add verified Web orders and update all-store receipt metrics for reconciled months."""
import argparse
import calendar
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = '<!-- web-orders:start -->'
END = '<!-- web-orders:end -->'
TYPES = ['結婚指輪', '婚約指輪', 'アニバーサリー', 'プロポーズ']
STATUSES = ['見積中', '入金待ち', '製作中', '納品済み', 'キャンセル']


def summarize(month):
    counts = month['counts']
    if any(r['type'] not in TYPES or r['status'] not in STATUSES
           or type(r['count']) is not int or r['count'] < 0 for r in counts):
        raise ValueError('Unsupported order type, status, or count')
    statuses = {s: sum(r['count'] for r in counts if r['status'] == s) for s in STATUSES}
    confirmed = statuses['製作中'] + statuses['納品済み']
    by_type = {t: sum(r['count'] for r in counts if r['type'] == t
                     and r['status'] in ['製作中', '納品済み']) for t in TYPES}
    assert confirmed == sum(by_type.values())
    return dict(total=sum(statuses.values()), confirmed=confirmed, by_type=by_type,
                statuses=statuses, excluded_tests=month['excluded_tests'])


def include_web_orders(data, source, month):
    months, days = source['months'], source['days']
    trend = data['new_monthly_trend']
    cost_trend = data['monthly_cost_trend']
    cpa = data['bridal_cpa_trend']
    media = data['advertising_trend']
    for prefix in ('current', 'previous'):
        for i, meta in enumerate(cost_trend[prefix + '_meta']):
            if trend[prefix + '_bridal'][i] is None:
                continue
            row = months[meta['month']]
            count = row['store_bridal'] + row['web']
            trend[prefix + '_bridal'][i] = count
            if 'store_fashion' in row:
                trend[prefix + '_fashion'][i] = row['store_fashion']
            trend[prefix + '_reservations'][i] = row['store_total'] + row['web']
            cost = cost_trend[prefix + '_cost'][i]
            spend = media[prefix + '_spend'][i]
            cpa[prefix + '_cpa'][i] = round(cost / count) if count and cost is not None else None
            media[prefix + '_cpa'][i] = spend / count if count and spend is not None else None

    daily = data['daily_trend']
    last_year = str(daily['previous_year']) + month[4:]
    last_month = daily['previous_month']
    for prefix, key in [('current', month), ('previous', last_year), ('previous_month', last_month)]:
        row = days[key]
        if not all(len(series) == len(daily['dates']) for series in row.values()):
            raise ValueError('Daily receipt series does not match the chart dates')
        for category, baseline in [('bridal', 'store_bridal'), ('reservations', 'store_total')]:
            daily[prefix + '_new_' + category] = [None if n is None else n + web
                                                  for n, web in zip(row[baseline], row['web'])]
        data['daily_media'][prefix + '_bridal'] = daily[prefix + '_new_bridal']

    summary = data['cost_roas']
    for block, key in [(summary, month), (summary['prev_month'], last_month), (summary['prev_year'], last_year)]:
        cost_records = zip(cost_trend['current_meta'] + cost_trend['previous_meta'],
                           cost_trend['current_cost'] + cost_trend['previous_cost'])
        cost = next(v for m, v in cost_records if m and m['month'] == key)
        count = months[key]['store_bridal'] + months[key]['web']
        block.update(bridal_count=count, cost=cost, cpa=round(cost / count) if count and cost is not None else None)
    summary['observed_bridal_count'] = summary['bridal_count']
    note = '受付日基準の店頭ブライダル予約＋有効Webオーダー。全店の掲載費込み費用を合計件数で割っています。'
    summary['cpa_note'] = note
    cpa['note'] = note
    data['meta']['web_orders_included'] = True
    rank = data['new_reservation_ranking']
    label = 'Webオーダー（ブライダル）'
    if label not in rank['labels']:
        rank['labels'].append(label)
        for field in ('data', 'prev_month_data', 'prev_year_data'):
            rank[field].append(0)
    index = rank['labels'].index(label)
    for field, key in [('data', month), ('prev_month_data', last_month), ('prev_year_data', last_year)]:
        rank[field][index] = months[key]['web']
    rank['total'] = sum(rank['data'])


def render(source, month):
    current = source['months'][month]
    s = summarize(current)
    y, m = map(int, month.split('-'))
    through = current['through']
    observed_on = current.get('observed_on', source['observed_on'])
    partial = int(through[-2:]) != calendar.monthrange(y, m)[1]
    period = f'{m}月1〜{int(through[-2:])}日受付分' + ('（月途中）' if partial else '')
    if current.get('through_time'):
        period = f'{m}月1〜{int(through[-2:])}日 {current["through_time"]} 時点の受付分'
    cards = [('有効受付（製作中・納品済み）', f'{s["confirmed"]}件'),
             ('見積中', f'{s["statuses"]["見積中"]}件'),
             ('キャンセル', f'{s["statuses"]["キャンセル"]}件'), ('WEBオーダー売上', '未取得')]
    if s['statuses']['入金待ち']:
        cards.insert(2, ('入金待ち', f"{s['statuses']['入金待ち']}件"))
    card_html = ''.join(f'<div class="rounded-lg bg-gray-50 p-4"><p class="text-xs text-gray-600">{label}</p><p class="text-2xl font-bold text-gray-800 mt-2">{value}</p></div>' for label, value in cards)
    type_rows = ''.join(f'<tr><th scope="row">{t}</th><td>{s["by_type"][t]}件</td></tr>' for t in TYPES)
    show_pending = any(
        row['status'] == '入金待ち' and row['count'] for key, entry in source['months'].items()
        if key <= month for row in entry['counts']
    )
    pending_header = '<th scope="col">入金待ち</th>' if show_pending else ''
    monthly_rows = []
    for key, entry in sorted(source['months'].items()):
        if key > month:
            continue
        v = summarize(entry)
        label = key.replace('-', '/')
        if entry.get('through_time'):
            label += f'（{int(entry["through"][-2:])}日 {entry["through_time"]} 時点）'
        elif key == '2026-11' or int(entry['through'][-2:]) < calendar.monthrange(*map(int, key.split('-')))[1]:
            label += f'（{int(entry["through"][-2:])}日まで）'
        values = [v['confirmed'], v['confirmed'] - v['by_type']['プロポーズ'], v['by_type']['プロポーズ'], v['statuses']['見積中'], v['statuses']['キャンセル']]
        if show_pending:
            values.insert(-1, v['statuses']['入金待ち'])
        selected = ' class="web-orders-current"' if key == month else ''
        monthly_rows.append(f'<tr{selected}><th scope="row">{label}</th>' + ''.join(f'<td>{n}</td>' for n in values) + '</tr>')
    payload = {'month': month, 'through': through, 'observed_on': observed_on, **s, 'sales_jpy': None}
    combined = current.get('combined_reporting')
    headline = 'WEBオーダーの成果'
    explanation = ''
    source_note = '本店のWEBオーダー専用管理一覧を集計しています。'
    footnote = '納品済みはこの受付月の注文の現在の状態であり、当月に納品した件数ではありません。月途中の数値は翌日以降を含まず、前年値は未取得です。売上・見積依頼からの成約率は未取得。店舗予約の合計・ブライダルCPAには加算していません。'
    store_bridal = current.get('store_bridal')
    if combined:
        row = combined['months'][month]
        assert row['web'] == s['confirmed']
        store_bridal = row['store_bridal']
    if store_bridal is not None:
        web = s['confirmed']
        source_note = '店頭は4店舗の予約台帳、Webは専用管理一覧の有効受付を集計しています。'
        headline = f'新規ブライダル予約 {store_bridal + web}件'
        explanation = f'<p class="text-lg mb-2">店頭 {store_bridal}件 ＋ Webオーダー {web}件</p>'
        footnote = '全店の新規予約・新規ブライダル予約・CPAには有効Webオーダーを含みます。来店予定日・店舗別の指標は店頭予約が対象です。'
        if current.get('expenses_carried_forward'):
            footnote = '全店の新規予約・新規ブライダル予約には有効Webオーダーを含みます。来店予定日・店舗別の指標は店頭予約が対象です。CPAは当月の媒体費確認後に算出します。'
        payload['store_bridal'] = store_bridal
        payload['total_bridal'] = store_bridal + web
    return f'''{START}
<section id="webOrdersSection" class="glass-card p-6 mb-8" aria-labelledby="webOrdersHeading">
  <h2 id="webOrdersHeading" class="text-xl font-bold text-gray-800 mb-3">{headline}</h2>{explanation}
  <p class="text-sm text-gray-600 mb-4">{period} ／ 管理画面確認：{observed_on}。{source_note}</p>
  <div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-4">{card_html}</div>
  <p class="text-sm text-gray-600 mb-4">有効受付の現在の状態：製作中 {s['statuses']['製作中']}件・納品済み {s['statuses']['納品済み']}件。テスト登録 {s['excluded_tests']}件を除外。</p>
  <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
    <div><h3 class="font-bold text-gray-800 mb-2">種類別の有効受付（{m}月）</h3><table class="web-orders-table"><thead><tr><th scope="col">種類</th><th scope="col">件数</th></tr></thead><tbody>{type_rows}</tbody></table></div>
    <div class="lg:col-span-2 min-w-0"><h3 class="font-bold text-gray-800 mb-2">月別推移（受付日基準）</h3><div class="overflow-x-auto"><table class="web-orders-table whitespace-nowrap"><thead><tr><th scope="col">受付月</th><th scope="col">有効受付</th><th scope="col">通常WEB</th><th scope="col">プロポーズ</th><th scope="col">見積中</th>{pending_header}<th scope="col">取消</th></tr></thead><tbody>{''.join(monthly_rows)}</tbody></table></div></div>
  </div>
  <p class="text-xs text-gray-600 mt-4">有効受付は「製作中＋納品済み」。見積中・キャンセル・テスト登録を含みません。通常WEBは結婚指輪・婚約指輪・アニバーサリーの合計です。「別途見積」欄の印は見積中の件数とは別です。1登録を1件として数え、指輪本数・人数には換算していません。</p>
  <p class="text-xs text-gray-600 mt-2">{footnote}</p>
</section>
<style>.web-orders-table{{width:100%;font-size:14px;border-collapse:collapse}}.web-orders-table th,.web-orders-table td{{padding:10px 8px;border-bottom:1px solid #e5e7eb;text-align:right}}.web-orders-table th:first-child{{text-align:left}}.web-orders-table thead{{background:#f9fafb}}.web-orders-table tbody th{{font-weight:400}}.web-orders-current{{background:#eef2ff}}</style>
<script type="application/json" id="webOrdersData">{json.dumps(payload, ensure_ascii=False)}</script>
{END}'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--month', help='Limit regeneration to this YYYY-MM report')
    args = parser.parse_args()
    source = json.loads((args.root/'assets/web-orders-summary.json').read_text())
    changed = []
    for path in sorted(args.root.glob('all_course_report*.html')):
        text = path.read_text()
        match = re.search(r'<title>(\d{4})年(\d+)月', text)
        if not match:
            continue
        month = f'{match[1]}-{int(match[2]):02}'
        if month not in source['months'] or (args.month and month != args.month):
            continue
        text = re.sub(re.escape(START)+r'.*?'+re.escape(END)+r'\n?', '', text, flags=re.S)
        marker = '        <!-- Cost & ROAS KPI Cards -->'
        if text.count(marker) != 1:
            raise ValueError(f'Missing unique insertion point: {path.name}')
        text = text.replace(marker, render(source, month)+'\n'+marker, 1)
        combined = source['months'][month].get('combined_reporting')
        if combined:
            pattern = r'(const reportData\s*=\s*)(\{.*?\})(;)'
            match = re.search(pattern, text, flags=re.S)
            if not match:
                raise ValueError(f'Missing report data: {path.name}')
            data = json.loads(match[2])
            include_web_orders(data, combined, month)
            text = text[:match.start(2)] + json.dumps(data, ensure_ascii=False, allow_nan=False) + text[match.end(2):]
            text = text.replace('新規予約ランキングの前月比較は10月1〜31日の再集計値、月次推移の10月は公開時の値です。',
                                '新規予約とCPAは有効Webオーダー込み。10月は取消を再確認した受付件数です。来店予定は店頭予約のみです。')
        path.write_text(text)
        changed.append(path.name)
    print(json.dumps({'updated': changed}, ensure_ascii=False))


if __name__ == '__main__':
    main()
