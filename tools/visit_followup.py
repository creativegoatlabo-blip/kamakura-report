"""Render recent tour conversion rates and full-history booking durations."""

import argparse
import html
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from string import Template


START = "<!-- visit-bridal-conversion:start -->"
END = "<!-- visit-bridal-conversion:end -->"
REPEATER_MARKER = "        <!-- Repeater Analysis Section -->"
COURSES = (
    "結婚指輪手作りコース",
    "結婚・婚約指輪手作りコース（３本制作）",
    "婚約指輪手作りコース",
    "ダイヤモンドプロポーズコース",
)
STORES = {
    "kamakura_course_report": "鎌倉本店",
    "yokohama_course_report": "横浜元町",
    "course_report": "大阪中崎町",
    "kuramae_course_report": "東京蔵前",
    "all_course_report": "全店",
}


def normalize_kana(value):
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")))
    return "".join(chr(ord(c) - 96) if "ァ" <= c <= "ヶ" else c for c in text)


def normalize_name(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")))


def normalize_phone(value):
    phone = re.sub(r"\D", "", normalize_name(value))
    if phone.startswith("81") and len(phone) in (11, 12):
        phone = "0" + phone[2:]
    return phone if len(phone) >= 9 and not re.fullmatch(r"(\d)\1+", phone) else ""


def normalize_email(value):
    email = normalize_name(value).lower()
    return email if re.fullmatch(r"[^@]+@[^@]+\.[^@]+", email) else ""


def match_reasons(first, second):
    def parties(row):
        return [{**row, "partner": False}] + [
            {**person, "partner": True} for person in row.get("partners", [])
        ]

    reasons = set()
    for a in parties(first):
        for b in parties(second):
            companion = a["partner"] or b["partner"]
            for field, normalizer, reason in (
                ("kana", normalize_kana, "companion_kana" if companion else "primary_kana"),
                ("phone", normalize_phone, "companion_phone" if companion else "phone"),
                ("email", normalize_email, "email"),
            ):
                value = normalizer(a.get(field))
                if value and value == normalizer(b.get(field)):
                    reasons.add(reason)
            name = normalize_name(a.get("name"))
            if companion and len(name) >= 3 and name == normalize_name(b.get("name")):
                reasons.add("companion_name")
    return reasons


def parse_date(value):
    match = re.match(r"^(\d{4})[-/](\d{2})[-/](\d{2})", str(value or ""))
    return date(*map(int, match.groups())) if match else None


def cohort_start(as_of):
    """The first day of the report month and its preceding two months."""
    month_index = as_of.year * 12 + as_of.month - 3
    return date(month_index // 12, month_index % 12 + 1, 1)


def timing_order(case):
    return (-case["days"], case["tour_date"], case["bridal_accepted_date"],
            case["origin_store"], case["destination_store"], case["course"])


def timing_metrics(day_counts, top5):
    days = sorted(day for day, count in day_counts.items() for _ in range(count))
    return {
        "count": len(days), "total_days": sum(days),
        "mean_days": round(sum(days) / len(days), 1) if days else None,
        "median_days": median(days) if days else None,
        "max_days": max(days) if days else None,
        "same_day_count": day_counts.get(0, 0),
        "day_counts": [{"days": d, "count": c} for d, c in sorted(day_counts.items())],
        "top5": sorted(top5, key=timing_order)[:5],
    }


def summarize_timing(cases, end_field="bridal_accepted_date"):
    """Keep only anonymous scheduling fields, durations, and aggregate counts."""
    ranked = []
    for case in cases:
        days = (parse_date(case[end_field]) - parse_date(case["tour_date"])).days
        if days < 0:
            raise ValueError("Booking must follow the tour date")
        ranked.append({**{key: case[key] for key in (
            "origin_store", "destination_store", "tour_date", "bridal_accepted_date",
            "bridal_production_date", "course"
        )}, "days": days, **({"match_basis": case["match_basis"]} if "match_basis" in case else {})})
    return timing_metrics(Counter(c["days"] for c in ranked), ranked)


def aggregate_timing(summaries):
    counts = Counter()
    for summary in summaries:
        counts.update({c["days"]: c["count"] for c in summary["day_counts"]})
    return timing_metrics(counts, [c for s in summaries for c in s["top5"]])


def identity_tokens(row):
    tokens = set()
    for companion, person in [(False, row)] + [(True, p) for p in row.get("partners", [])]:
        for field, normalizer in (("kana", normalize_kana), ("phone", normalize_phone), ("email", normalize_email)):
            value = normalizer(person.get(field))
            if value:
                tokens.add((field, value))
        name = normalize_name(person.get("name"))
        if len(name) >= 3:
            tokens.add(("partner_name" if companion else "primary_name", name))
    return tokens


def matching_indices(tokens, index):
    matched = set()
    for kind, value in tokens:
        kinds = ("partner_name",) if kind == "primary_name" else (
            ("primary_name", "partner_name") if kind == "partner_name" else (kind,)
        )
        for lookup in kinds:
            matched.update(index.get((lookup, value), ()))
    return matched


def matched_groups(rows, cutoff, start='2026-07-01'):
    """Existing exact identity rules, with all eligibility bounded by the cutoff."""
    end, begin = parse_date(cutoff), parse_date(start)
    visits, bookings, seen = [], [], set()
    for row in rows:
        key = (row.get('source_store', row['store']), row['no'])
        if key in seen:
            raise ValueError('Duplicate source reservation')
        seen.add(key)
        accepted, booked = parse_date(row.get('accepted')), parse_date(row.get('booked'))
        if row.get('cancel') or row.get('test') or not accepted or not booked or accepted > end:
            continue
        if '見学' in row['course'] and begin <= booked <= end:
            if not match_reasons(row, row):
                raise ValueError('Tour identity is unavailable')
            visits.append((row, booked, accepted))
        elif row['course'] in COURSES and begin <= accepted <= end:
            bookings.append((row, booked, accepted))
    parents = list(range(len(visits)))
    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    def join(indices):
        ids = sorted(indices)
        for i in ids[1:]:
            parents[root(i)] = root(ids[0])
    index = defaultdict(set)
    for i, (row, _, _) in enumerate(visits):
        tokens = identity_tokens(row)
        join(matching_indices(tokens, index) | {i})
        for token in tokens:
            index[token].add(i)
    candidates = defaultdict(set)
    for j, (row, _, _) in enumerate(bookings):
        matches = matching_indices(identity_tokens(row), index)
        join(matches)
        for i in matches:
            candidates[i].add(j)
    grouped = defaultdict(list)
    for i in range(len(visits)):
        grouped[root(i)].append(i)
    result = []
    for ids in grouped.values():
        first_i = min(ids, key=lambda i: (visits[i][1], visits[i][0].get('booked',''), visits[i][2], visits[i][0]['store'], visits[i][0]['no']))
        first, visited, _ = visits[first_i]
        eligible = [j for j in set().union(*(candidates[i] for i in ids))
                    if bookings[j][2] >= visited and bookings[j][1] >= visited]
        booking = min((bookings[j] for j in eligible), key=lambda b: (b[2], b[0]['no'], b[0]['store'], b[0]['course']), default=None)
        result.append({'origin_store': first['store'], 'tour_date': visited.isoformat(),
                       'first_accepted': booking[2].isoformat() if booking else None,
                       'destination_store': booking[0]['store'] if booking else None,
                       'lag_days': (booking[2]-visited).days if booking else None,
                       'elapsed_days': (end-visited).days})
    return result


def summarize_groups(groups, cutoff, start, store=None):
    selected = [g for g in groups if store is None or g['origin_store'] == store]
    begin, end = parse_date(start), parse_date(cutoff)
    months = []
    for idx in range(begin.year*12+begin.month-1, end.year*12+end.month):
        month = f'{idx//12:04}-{idx%12+1:02}'
        cohort = [g for g in selected if g['tour_date'].startswith(month)]
        row = {'month': month, 'total_groups': len(cohort)}
        for days in (30, 90):
            mature = [g for g in cohort if g['elapsed_days'] >= days]
            converted = sum(g['lag_days'] is not None and 0 <= g['lag_days'] <= days for g in mature)
            pending = len(cohort)-len(mature)
            row[f'days_{days}'] = {'eligible': len(mature), 'converted': converted, 'pending': pending,
                'rate': round(converted/len(mature)*100,1) if mature else None,
                'status': 'no_cohort' if not cohort else 'tracking' if pending else 'complete'}
        months.append(row)
    return {'months': months}


def calculate_followup(rows, cutoff, start='2026-07-01'):
    groups = matched_groups(rows, cutoff, start)
    names = list(STORES.values())[:4]
    result = {'schema_version':1, 'cutoff':cutoff, 'cohort_start':start,
              'basis':'scheduled_visit_date_to_bridal_accepted_date',
              'stores':{name:summarize_groups(groups,cutoff,start,name) for name in names},
              'all':summarize_groups(groups,cutoff,start)}
    validate_followup(result)
    return result


def validate_followup(result):
    for stats in [result['all'], *result['stores'].values()]:
        for row in stats['months']:
            for days in (30,90):
                v=row[f'days_{days}'];den=v['eligible'];num=v['converted'];pending=v['pending']
                assert den+pending==row['total_groups']
                assert 0 <= num <= den
                assert v['rate']==(round(num/den*100,1) if den else None)
                assert v['status']==('no_cohort' if not row['total_groups'] else 'tracking' if pending else 'complete')
    for i,row in enumerate(result['all']['months']):
        assert row['total_groups']==sum(s['months'][i]['total_groups'] for s in result['stores'].values())
        for days in (30,90):
            for key in ('eligible','converted','pending'):
                assert row[f'days_{days}'][key]==sum(s['months'][i][f'days_{days}'][key] for s in result['stores'].values())


def format_window(window):
    status = window['status']
    label = {'no_cohort':'対象なし','tracking':'追跡中・暫定','complete':'追跡完了・確定'}[status]
    quality = window.get('quality')
    if quality == 'unverified':
        label = ('追跡中・暫定／' if window['pending'] else '') + '取消時点未確認'
    elif quality == 'reference':
        label = {'complete':'追跡完了・参考値','tracking':'追跡中・暫定（参考）','no_cohort':'対象なし'}[status]
    uncertain = set(window.get('uncertain_fields', ['rate','converted','eligible','pending'] if quality == 'unverified' else []))
    rate = '—' if window['rate'] is None or 'rate' in uncertain else f'{window["rate"]:.1f}%'
    counts = ['—' if key in uncertain else str(window[key]) for key in ('converted', 'eligible', 'pending')]
    return (rate, *counts, label)


def format_total(row):
    return '—' if row.get('display_total', row['total_groups']) is None else f'{row["total_groups"]}組'


def render_method(result):
    start, cutoff = parse_date(result['cohort_start']), parse_date(result['cutoff'])

    def date_label(day):
        return f'{day.month}/{day.day}' if start.year == cutoff.year else day.strftime('%Y/%m/%d')

    values = {'start_label': date_label(start), 'cutoff_label': date_label(cutoff)}
    for days in (30, 90):
        last = cutoff - timedelta(days=days)
        values[f'days_{days}_range'] = '対象なし'
        values[f'days_{days}_length'] = '0%'
        if last >= start:
            values[f'days_{days}_range'] = date_label(start) if last == start else f'{date_label(start)}〜{date_label(last)}'
            percentage = 100 * (last - start).days / (cutoff - start).days
            values[f'days_{days}_length'] = f'{percentage:.4f}%' if percentage else '7px'
    template = Path(__file__).with_name('visit_followup_method.html').read_text(encoding='utf-8')
    return Template(template).substitute(values).strip()


def render_store_comparison(result):
    months = result['all']['months'][::-1]
    if not months:
        return ''
    default = next(
        (month['month'] for days in (90, 30) for month in months if month[f'days_{days}']['status'] == 'complete'),
        months[0]['month'],
    )
    options = []
    tables = []
    for index, month in enumerate(months):
        key = month['month']
        year, number = key.split('-')
        label = f'{year}年{int(number)}月'
        selected = ' selected' if key == default else ''
        options.append(f'<option value="{key}"{selected}>{label}見学分</option>')
        rows = []
        for name, stats in result['stores'].items():
            row = stats['months'][-1 - index]
            cells = [f'<th scope="row">{html.escape(name)}</th>', f'<td>{format_total(row)}</td>']
            for days in (30, 90):
                rate, num, den, pending, status = format_window(row[f'days_{days}'])
                tracking = f'（{pending}組追跡中）' if pending not in ('0', '—') else ''
                cells.append(
                    f'<td><strong class="followup-rate">{rate}</strong>'
                    f'<span class="followup-store-counts">{num} / {den}組</span>'
                    f'<span class="followup-store-status">{status}{tracking}</span></td>'
                )
            rows.append('<tr>' + ''.join(cells) + '</tr>')
        tables.append(f'''<div data-followup-month="{key}">
<table><caption>{label}の見学分</caption>
<thead><tr><th scope="col">見学店舗</th><th scope="col">見学組数</th><th scope="col">30日以内</th><th scope="col">90日以内</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>''')

    return f'''<section class="followup-stores" aria-labelledby="visitFollowupStoresTitle">
<h3 id="visitFollowupStoresTitle" class="text-xl font-bold text-gray-800 mb-2">店舗別の30日・90日ブライダル予約率</h3>
<p class="text-sm text-gray-600 mb-3">最初に見学した店舗で集計します。他店舗でのブライダル予約も含みます。</p>
<div class="followup-stores-filter" hidden><label for="visitFollowupMonth">見学月</label>
<select id="visitFollowupMonth" aria-controls="visitFollowupStoreTables">{''.join(options)}</select></div>
<div id="visitFollowupStoreTables">{''.join(tables)}</div>
</section>
<script>
(() => {{
    const month = document.getElementById('visitFollowupMonth');
    const tables = document.querySelectorAll('#visitFollowupStoreTables [data-followup-month]');
    const showMonth = () => {{
        for (const table of tables) table.hidden = table.dataset.followupMonth !== month.value;
    }};
    month.addEventListener('change', showMonth);
    showMonth();
    month.parentElement.hidden = false;
}})();
</script>'''


def render_followup(result, store='全店'):
    stats=result['all'] if store=='全店' else result['stores'][store]
    rows=[]
    for row in stats['months']:
        cells=[f'<th scope="row">{row["month"].replace("-","/")}</th>',f'<td>{format_total(row)}</td>']
        for days in (30,90):
            v=row[f'days_{days}']
            rate, num, den, pending, label = format_window(v)
            cells += [f'<td class="followup-rate">{rate}</td>',f'<td>{num} / {den}組</td>',f'<td>{pending}組</td>',f'<td><span class="followup-status {v["status"]}">{label}</span></td>']
        rows.append('<tr>'+''.join(cells)+'</tr>')
    payload={'cutoff':result['cutoff'],'cohort_start':result['cohort_start'],'store':store,**stats}
    note=result.get('status_note','キャンセルは確認時点の状態。')
    comparison = render_store_comparison(result) if store == '全店' else ''
    return '''<!-- visit-followup:start -->
<section id="visitFollowupSection" class="glass-card p-6 mb-8" aria-labelledby="visitFollowupTitle">
<h2 id="visitFollowupTitle" class="text-2xl font-bold text-gray-800 mb-3">見学月別の30日・90日ブライダル予約率</h2>
<p class="text-sm text-gray-600 mb-4">集計締切 CUTOFF ／ 予約管理に登録された見学予定日で集計</p>
METHOD
<div class="overflow-x-auto"><table class="followup-table"><thead><tr><th rowspan="2" scope="col">見学月</th><th rowspan="2" scope="col">見学組数</th><th colspan="4" scope="colgroup">30日以内（0〜30日）</th><th colspan="4" scope="colgroup">90日以内（0〜90日）</th></tr><tr>HEADERS</tr></thead><tbody>ROWS</tbody></table></div>
<p class="text-xs text-gray-600 mt-4">「転換 / 対象」は分子 / 分母です。対象が0組のときは「—」、未経過の組が残る月は「追跡中・暫定」と表示します。</p>
<p class="text-xs text-gray-600 mt-2">対象は結婚指輪・3本制作・婚約指輪・ダイヤモンドプロポーズの4コースです。予約受付日で判定し、見学前の受付とキャンセル済みの見学・ブライダル予約を除外します。START以降の照合対象期間内で同じ組は最初の見学月・店舗に1組として計上します。</p>
<p class="text-xs text-gray-600 mt-2">STATUSNOTE</p>
COMPARISON
</section><style>.followup-table{width:100%;min-width:1000px;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}.followup-table th,.followup-table td{padding:12px 10px;border-bottom:1px solid #e5e7eb;text-align:right;white-space:nowrap}.followup-table th:first-child{text-align:left}.followup-table thead{background:#f0fdfa}.followup-table thead th[colspan]{text-align:center}.followup-table tbody th{font-weight:500}.followup-rate{font-size:18px;font-weight:700;color:#0f766e}.followup-status{font-size:12px;padding:4px 8px;border-radius:5px;background:#f3f4f6}.followup-status.tracking{background:#fffbeb;color:#92400e}.followup-status.complete{background:#ecfdf5;color:#065f46}</style>
<script type="application/json" id="visitFollowupData">PAYLOAD</script>
<!-- visit-followup:end -->'''.replace('CUTOFF',html.escape(result['cutoff'])).replace('HEADERS',''.join('<th scope="col">'+x+'</th>' for x in ['率','転換 / 対象','追跡未完了','判定']*2)).replace('ROWS',''.join(rows)).replace('START',html.escape(result['cohort_start'])).replace('STATUSNOTE',html.escape(note)).replace('METHOD',render_method(result)).replace('COMPARISON',comparison).replace('PAYLOAD',json.dumps(payload,ensure_ascii=False))


def apply_to_report(source, result, store):
    """Update the monthly report sections while retaining the existing chart data."""
    source = re.sub(r'(?m)^[ \t]*' + START + r'.*?' + END + r'\n\n?', '', source, flags=re.S)
    source = re.sub(r'(?m)^[ \t]*<section id="ledgerSalesSection"[^>]*>.*?</section>\n', '', source, flags=re.S)
    section = render_followup(result, store)
    existing = r'<!-- visit-followup:start -->.*?<!-- visit-followup:end -->'
    if re.search(existing, source, flags=re.S):
        return re.sub(existing, lambda _: section, source, count=1, flags=re.S)
    if REPEATER_MARKER not in source:
        raise ValueError('Report has no follow-up section or repeater marker')
    return source.replace(REPEATER_MARKER, section + '\n\n' + REPEATER_MARKER, 1)
