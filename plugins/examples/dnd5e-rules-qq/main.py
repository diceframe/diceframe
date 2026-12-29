"""Explicit read-only D&D lookup in QQ private chats and addressed groups."""
from functools import lru_cache
import logging
import re

from src.plugin_sdk import BridgeExtensionRuntime

import player_rules
import rules_lookup

runtime = BridgeExtensionRuntime()
COMMAND = re.compile(r'^[/／]?(?:查规则|查规)(?=$|[\s:：\u3400-\u9fff])[\s:：]*(.*)$', re.S)
PAGE = re.compile(r'第\s*([0-9０-９]{1,4}|[零〇一二两三四五六七八九十百千]{1,8})\s*[页頁]$')
HAN_DIGITS = dict(zip('零一二三四五六七八九', range(10))) | {'〇': 0, '两': 2}
HAN_UNITS = {'十': 10, '百': 100, '千': 1000}
HAN_ORDINAL = re.compile(r'(?:[一二两三四五六七八九]千)?(?:零?[一二两三四五六七八九]百)?(?:零?[一二两三四五六七八九]?十)?(?:零?[一二两三四五六七八九])?')
HELP = ('用法：@机器人 /查规 战士；/查规 战士 专长；/查规 战士 转职。\n'
        '查子职选择条件：/查规 转职 奥法骑士。翻页：「第2页」或「第二页」。\n'
        '制卡：/查规 武器熟练；/查规 军用武器熟练；/查规 战士 武器熟练；/查规 战士 起始装备；/查规 购点。\n'
        '法术列表：/查规 法师 法表 一环。\n'
        '查词：/查规 战俑；查相关：/查规 相关 战俑；查全库：/查规 全库 战俑。\n'
        '种族：/查规 种族 人类；/查规 种族 高等精灵；/查规 种族目录。\n'
        '指定书：/查规 书:塔莎的万事坩埚 子职 符文骑士；书目：/查规 书目。')


def reply(text):
    return {'handled': True, 'outputs': [{'type': 'text', 'text': text}]}


def page_number(value):
    if value.isdecimal():
        return int(value)
    if len(value) <= 4 and all(ch in HAN_DIGITS for ch in value):
        return int(''.join(str(HAN_DIGITS[ch]) for ch in value))
    if not HAN_ORDINAL.fullmatch(value):
        return 0
    total, digit = 0, None
    for ch in value:
        if ch in HAN_UNITS:
            total += (1 if digit is None else digit) * HAN_UNITS[ch]
            digit = None
        else:
            digit = HAN_DIGITS[ch]
    return total + (digit or 0)


def parse(text):
    parts = text.split()
    edition, kind, related, selection = '', '', False, False
    while len(parts) > 1:
        token = parts[0].rstrip(':：')
        category = player_rules.KIND_ALIAS.get(token, token)
        if token in {'2014', '2024'} and not edition:
            edition = token
        elif token == '相关' and not related:
            related = True
        elif token == '转职' and not kind:
            kind, selection = '子职', True
        elif category in player_rules.KINDS and not kind:
            kind = category
        else:
            break
        parts.pop(0)
    return ' '.join(parts), edition or '2024', kind, related, selection


def display(entry):
    return entry['title'] + (f"（{entry['english']}）" if entry['english'] else '')


def category_label(row):
    kind, parent = row['kind'], row.get('class_name')
    if parent and kind in {'子职', '职业资料'}:
        return f'{parent}{kind}'
    return '基础职业' if kind == '职业' else kind


def format_result(query, result, kind='', related=False, selection=False):
    edition = result['edition']
    prefix = '' if edition == '2024' else f'{edition} '
    filter_name = '转职' if selection else kind
    base = '/查规 ' + prefix + ('相关 ' if related else '') + (f'{filter_name} ' if filter_name else '') + query
    if result['status'] == 'exact':
        row = result['entry']
        current, pages = row['page'], row['pages']
        meta = f'D&D 5e｜{edition} 玩家手册｜{category_label(row)}'
        if row.get('unlock_level'):
            meta += f"｜选择：{row['class_name']} {row['unlock_level']} 级"
        if pages > 1:
            meta += f'｜第 {current}/{pages} 页'
        citation = f"出处：{row['source']}"
        if row.get('selection'):
            citation += f"，第 {row['feature_line']} 行起（职业选择规则）；{row['requirement_source']}（子职原文）"
        elif row.get('assembled'):
            citation += '（按小节摘录或列目录）'
        else:
            citation += f"，正文第 {row['from_line']} 行起"
        lines = [display(row), meta, row['text'], citation]
        if row['kind'] == '种族' and current == 1:
            variants = rules_lookup.PHB_VARIANTS.get(row['title'], ())
            if variants:
                lines.append('分支：' + '、'.join(variants))
                lines.append(f"细查：/查规 种族 {row['title']} {variants[0]}")
        if pages > 1:
            nav = []
            if current > 1:
                nav.append(f'上一页：{base} 第{current-1}页')
            if current < pages:
                nav.append(f'下一页：{base} 第{current+1}页')
            lines.extend(nav)
        if row['kind'] == '子职' and len(row.get('guides', ())) == 1:
            label = '看子职正文' if row.get('selection') else '查选择条件'
            lines.append(f"{label}：/查规 {prefix}{row['guides'][0]}")
        elif row.get('guides'):
            lines.append('细查：')
            lines.extend(f'· /查规 {prefix}{tip}' for tip in row['guides'])
        return '\n'.join(lines)
    if result['status'] == 'page_out':
        return f"{result['title']}\n只有 {result['pages']} 页。请用：{base} 第1页"
    if result['status'] == 'detail_help':
        return '\n'.join([result['title'], result['message'], '可用子查询：',
                          *(f"· /查规 {prefix}{result['class']} {tip}" for tip in result['options'])])
    return candidate_list(query, player_candidates(result, selection))


CORE_NAMES = dict(phb='玩家手册', dmg='城主指南', mm='怪物图鉴')
ARCHIVE_ID = re.compile(r'^(dnd-[0-9a-f]{24})(?:\s+(\d{1,4}))?$')


def archive_name(row):
    book = row['book']
    if book == 'mm':
        return row['source'].split('/', 1)[0] if 'source' in row else CORE_NAMES[book]
    if book in CORE_NAMES:
        return f"{row['edition']} {CORE_NAMES[book]}"
    if book in {'第三方', '其他', '模组', 'DNDBeyond'} and 'source' in row:
        return ' / '.join(row['source'].split('/')[:2])
    return book


def named_command(row, category, name=None, *, exact_source=False):
    source = row['source'] if exact_source else rules_lookup.source_name(row)
    source = f'「{source}」' if any(ch.isspace() for ch in source) else source
    return f"/查规 书:{source} {category} {name or row['label']}"


def archive_category(row):
    folders = row['source'].split('/')[1:-1]
    preview, title = row.get('preview', row.get('text', '')), row['label']
    heading = '\n'.join(preview.splitlines()[:6])
    if set(folders) & rules_lookup.SPECIES_FOLDERS or any(
            (h := rules_lookup.TRAITS.match(line)) and h[1] in {title, title.split('（')[0]}
            for line in preview.splitlines()[:24]) or f'{title}特质' in preview and '生物类型' in preview:
        return '种族'
    if '背景' in folders:
        return '背景'
    if '魔法物品' in folders or '魔法物品详述' in folders:
        return '魔法物品'
    if any(player_rules.SPELL.match(line.strip()) for line in heading.splitlines()[1:3]) or '法术详述' in folders:
        return '法术'
    if '专长' in folders or title.endswith('专长') or any(group in heading for group in player_rules.GROUPS):
        return '专长'
    if f'{title}核心特质' in heading or '主要属性' in heading and '生命值骰' in heading:
        return '职业'
    if title.endswith(('注法', '法术列表', '法术表')) or ('职业' in folders and player_rules.is_class_reference(title)):
        return '职业资料'
    if '子职' in folders or re.search(r'^3级[：:]\s*\S', preview, re.M):
        return '子职'
    if '职业' in folders or '角色职业' in folders:
        parent = folders[max(i for i, name in enumerate(folders) if name in {'职业', '角色职业'}) + 1:]
        return '子职' if parent and title != parent[0].split('（')[0] else '职业'
    if '装备' in folders:
        return '装备'
    if '数据卡' in folders or re.search(r'^(?:AC\s*\d|护甲等级\s*\d)', preview, re.M) and re.search(r'^(?:HP\s*\d|生命值\s*\d)', preview, re.M):
        return '怪物'
    if any(folder in {'怪物', '生物', '图鉴', '非玩家角色'} for folder in folders):
        return '怪物'
    if row['book'] == 'dmg' or '规则' in folders:
        return '规则'
    return '资料'


def player_candidates(result, selection=False):
    edition = result['edition']
    candidates = result.get('candidates', ())
    for item in candidates:
        duplicate = any(c != item and (c['title'], c['kind']) == (item['title'], item['kind']) for c in candidates)
        name = (item['english'] or item['title']) if duplicate else item['title']
        kind = '转职' if selection and item['kind'] == '子职' else item['kind']
        yield (display(item), f'{edition} 玩家手册', category_label(item), f'/查规 {kind} {name}',
               player_rules.key(item['title']), item.get('match', '同名'))


@lru_cache(maxsize=128)
def archive_hits(query, edition, book, limit, revision):
    return rules_lookup.search(query, edition, book, limit, with_preview=True)['hits']


def archive_candidates(query, edition='all', book='all', kind=''):
    stat = (rules_lookup.ROOT / 'rules.sqlite3').stat()
    hits = archive_hits(query, edition, book, 24 if kind else 8, (stat.st_mtime_ns, stat.st_size))
    for hit in hits:
        category = archive_category(hit)
        if kind and category != kind and not (kind == '职业' and category in {'职业资料', '子职'}):
            continue
        yield (hit['title'], rules_lookup.source_name(hit), category, named_command(hit, category),
               player_rules.key(hit['label']), '标题' if hit['match'] == 'name' else '正文提及')


def candidate_list(query, candidates, *, near=False, page=1, base=''):
    graded = {'同名': 0, '标题': 1, '关联': 2, '正文提及': 3}
    ranked = sorted(candidates, key=lambda item: graded[item[5]])
    blocks, seen = [], set()
    for title, book, category, command, name, match in ranked:
        identity = name, book, category
        if identity in seen:
            continue
        seen.add(identity)
        blocks.append(f'{title}\n来源：{book}｜分类：{category}\n{command}')
    if not blocks:
        return f'未找到「{query}」。'
    size = 6
    count = (len(blocks) + size - 1) // size
    head = f'「{query}」未命中，近似条目：' if near else f'「{query}」｜相关条目'
    if page > count:
        return f'{head}｜只有 {count} 页。\n{base} 第1页'
    if base and count > 1:
        head += f'｜第 {page}/{count} 页'
    content = head + '\n\n' + '\n\n'.join(blocks[(page-1)*size:page*size])
    if base and page > 1:
        content += f'\n上一页：{base} 第{page-1}页'
    if base and page < count:
        content += f'\n下一页：{base} 第{page+1}页'
    return content


# Suggestions, not aliases: the original term has no exact local source.
NEAR_TERMS = {'冰枪术': ('冰刃', '寒冰锥', '冰风暴')}


def near_candidates(query, edition, kind):
    if kind not in {'', '法术'}:
        return
    for term in NEAR_TERMS.get(player_rules.key(query), ()):
        result = player_rules.lookup(term, edition, '法术', related=True, limit=1)
        yield from player_candidates(result)


def species_results(query, book='all'):
    scope = rules_lookup.norm(book)
    return [(row, var) for row, var in rules_lookup.species_hits(query)
            if scope == 'all' or scope in {rules_lookup.norm(row[x]) for x in ('work', 'book', 'source')}]


def named_result(row, variant, category, base, page):
    data = rules_lookup.read_named_text(row['id'], variant)
    text = data['text'].strip()
    title = (variant[0] + '（' + row['label'] + '）') if variant else row['title']
    size = 620
    count = max(1, (len(text) + size - 1) // size)
    if page > count:
        return f'{title}｜只有 {count} 页。\n{base} 第1页'
    lines = [title, f"来源：{rules_lookup.source_name(row)}｜分类：{category}｜第 {page}/{count} 页", '',
             text[(page-1)*size:page*size].strip(), f"出处：{row['source']}"]
    if not variant and page == 1 and row.get('variants'):
        lines.extend(f"{item[0]}：{named_command(row, '种族', row['label'] + ' ' + item[0])}" for item in row['variants'])
    if page > 1:
        lines.append(f'上一页：{base} 第{page-1}页')
    if page < count:
        lines.append(f'下一页：{base} 第{page+1}页')
    return '\n'.join(lines)


def named_matches(query, book='all', kind='', edition='all'):
    species = species_results(query, book) if kind in {'', '种族'} else []
    hits = [(row, variant, '种族') for row, variant in species]
    if kind != '种族':
        known = {row['id'] for row, _, _ in hits}
        for row in rules_lookup.named_pages(query, book):
            category = archive_category(row)
            if row['id'] not in known and (not kind or category == kind):
                hits.append((row, None, category))
    return [hit for hit in hits if edition == 'all' or hit[0]['edition'] == edition]


def named_candidates(hits):
    source_count = {}
    for row, variant, category in hits:
        identity = rules_lookup.source_name(row), category, variant[0] if variant else row['label']
        source_count[identity] = source_count.get(identity, 0) + 1
    for row, variant, category in hits:
        title = variant[0] if variant else row['label']
        name = row['label'] + ' ' + title if variant else title
        source = rules_lookup.source_name(row)
        duplicate = source_count[(source, category, title)] > 1
        yield (f'{title}（{row["label"]}）' if variant else row['title'], row['source'] if duplicate else source,
               category, named_command(row, category, name, exact_source=duplicate), player_rules.key(title), '同名')


def species_directory(page):
    rows = rules_lookup.species_catalog()
    size = 9
    count = (len(rows) + size - 1) // size
    if not 1 <= page <= count:
        return f'种族目录共 {count} 页。\n/查规 种族目录 第1页'
    result = [f'本地种族目录｜{len(rows)} 个来源条目｜第 {page}/{count} 页',
              '细查：/查规 种族 人类；扩展资料能否使用请问 GM。', '']
    for row in rows[(page-1)*size:page*size]:
        variants = '（' + '、'.join(item[0] for item in row['variants']) + '）' if row['variants'] else ''
        result.append(f"{row['label']}{variants}｜{row['work']}")
    if page > 1:
        result.append(f'上一页：/查规 种族目录 第{page-1}页')
    if page < count:
        result.append(f'下一页：/查规 种族目录 第{page+1}页')
    return '\n'.join(result)


def archive_page(page_id, part):
    # Keep chat replies bounded; browse each verified passage in smaller numbered slices.
    try:
        row = rules_lookup.read_rule(page_id, (part - 1) // 6 + 1)
    except rules_lookup.RetiredRuleError as exc:
        if not exc.replacement_id:
            return str(exc)
        newer = rules_lookup.read_rule(exc.replacement_id)
        return f'该规则页已移出现行库。\n新版：{named_command(newer, archive_category(newer))}'
    except ValueError:
        return '没有可验证的规则页或该段不存在，请重新查关键词。'
    start = ((part - 1) % 6) * 600
    if start and start >= len(row['text']):
        return '该段不存在。请从索引给出的段号进入，按提示翻段。'
    text = row['text'][start:start + 600].strip()
    category = archive_category(row)
    nav = f'\n按名称阅读及翻页：{named_command(row, category, exact_source=True)}'
    return f"{row['title']}\n来源：{archive_name(row)}｜分类：{category}\n\n{text or '本页没有正文。'}\n出处：{row['source']}{nav}"


def parsed_archive_query(text):
    head, _, tail = text.partition(' ')
    category = player_rules.KIND_ALIAS.get(head, head)
    categories = {*player_rules.KINDS, '怪物', '魔法物品', '资料'}
    return (tail.strip(), category) if tail.strip() and category in categories else (text, '')


@runtime.extension(name='dnd-rules-command', title='D&D 查规则',
                   description='查询本地玩家手册、扩展书及其他资料，附独立来源。',
                   stages=['before_message'], platforms=['qq'], kinds=['command'], priority=100)
def command(_stage, payload):
    scope = payload.get('scope')
    if scope != 'private' and not (scope == 'group' and payload.get('mentioned_bot')):
        return {'handled': False}
    match = COMMAND.fullmatch(str(payload.get('text') or '').strip())
    if not match:
        return {'handled': False}
    raw = match[1].strip()
    if len(raw) > 120 or '\n' in raw:
        return reply(HELP)
    if re.match(r'^2014(?:\s|[:：]|$)', raw):
        return reply(rules_lookup.RETIRED_MESSAGE)
    suffix = PAGE.search(raw)
    page = page_number(suffix[1]) if suffix else 1
    if page == 0:
        return reply('页码须为正整数，例如「第二页」或「第2页」。')
    raw = raw[:suffix.start()].strip() if suffix else raw
    try:
        if raw in {'种族目录', '物种目录', '种族', '物种'}:
            return reply(species_directory(page))
        if raw in {'书目', '资料目录'}:
            books = rules_lookup.status()['pages']
            return reply('本地资料目录｜可用 /查规 书:书名 关键词\n' + '\n'.join(
                f"· {archive_name(row)}：{row['pages']} 页" for row in books))
        if ref := ARCHIVE_ID.fullmatch(raw):
            number = int(ref[2] or 1)
            return reply(archive_page(ref[1], number) if number > 0 else '段号须为正整数。')
        archive = re.fullmatch(r'(?:全库\s+(.+)|书[:：](?:「([^」]+)」|(\S+))\s+(.+))', raw)
        if archive:
            book = archive[2] or archive[3] or 'all'
            book = {'玩家手册': 'phb', '城主指南': 'dmg', '怪物图鉴': 'mm'}.get(book, book)
            query, kind = parsed_archive_query(archive[1] or archive[4])
            core = ()
            if book in {'all', 'phb'} and 2 <= len(player_rules.key(query)) <= 48 and kind in (*player_rules.KINDS, ''):
                data = player_rules.lookup(query, '2024', kind, related=True)
                core = tuple(player_candidates(data))
            if book == 'all':
                return reply(candidate_list(query, (*core, *named_candidates(named_matches(query, kind=kind)),
                                                     *archive_candidates(query, kind=kind)), page=page, base='/查规 ' + raw))
            if book in {'phb', '玩家手册2024'} and kind in (*player_rules.KINDS, '') and 2 <= len(query) <= 48:
                data = player_rules.lookup(query, '2024', kind, page=page)
                if data['status'] in {'exact', 'page_out'}:
                    return reply(format_result(query, data, kind))
            hits = named_matches(query, book, kind)
            if not hits and kind != '种族':
                hits = named_matches(query, book)  # Older classifications need not round-trip exactly.
            if len(hits) == 1:
                row, variant, category = hits[0]
                name = row['label'] + ' ' + variant[0] if variant else row['label']
                return reply(named_result(row, variant, category, named_command(row, category, name, exact_source=book == row['source']), page))
            if hits:
                return reply(candidate_list(query, named_candidates(hits), page=page, base='/查规 ' + raw))
            return reply(candidate_list(query, archive_candidates(query, book=book, kind=kind)) if len(book) <= 72
                         else f'未找到「{query}」。')
    except (OSError, ValueError, rules_lookup.sqlite3.Error):
        logging.exception('D&D archive lookup failed')
        return reply('本地规则库暂不可用，未改动当前对局。')
    query, edition, kind, related, selection = parse(raw)
    if edition == rules_lookup.RETIRED_EDITION:
        return reply(rules_lookup.RETIRED_MESSAGE)
    if not 2 <= len(query) <= 72:
        return reply(HELP)
    try:
        data = None if related or kind not in {'', '职业'} else player_rules.class_lookup(query, edition, page)
        if data is None:
            if len(query) > 48:
                return reply(HELP)
            data = player_rules.lookup(query, edition, kind, related, page=page, selection=selection)
        if data['status'] in {'not_exact', 'related'} and not selection:
            explicit_edition = '2024' in raw.split()[:len(raw.split()) - len(query.split())]
            archive_edition = edition if explicit_edition else 'all'
            hits = named_matches(query, kind=kind, edition=archive_edition)
            if not related and len(hits) == 1 and (kind == '种族' or explicit_edition or page > 1):
                row, variant, category = hits[0]
                name = row['label'] + ' ' + variant[0] if variant else row['label']
                return reply(named_result(row, variant, category, named_command(row, category, name), page))
            candidates = [*player_candidates(data), *named_candidates(hits),
                          *archive_candidates(query, archive_edition, kind=kind)]
            if candidates:
                return reply(candidate_list(query, candidates, page=page, base='/查规 ' + raw))
            return reply(candidate_list(query, near_candidates(query, edition, kind), near=True))
        return reply(format_result(query, data, kind, related, selection))
    except Exception:
        logging.exception('D&D QQ rules lookup failed')
        return reply('本地规则库暂不可用，未改动当前对局。')


if __name__ == '__main__':
    runtime.run()
