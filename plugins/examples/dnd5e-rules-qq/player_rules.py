"""Deterministic PHB entry index for interactive player lookup; no model calls."""
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from functools import lru_cache
import re
import unicodedata

import character_rules as character
import rules_lookup as rules

KINDS = ('规则', '种族', '专长', '法术', '职业', '子职', '职业资料', '背景', '装备')
KIND_ALIAS = {'物种': '种族', '族裔': '种族', '术语': '规则', '子职业': '子职'}
CLASS_REFERENCE = {'武术范型', '奥术传承', '魔能祈唤', '魔能祈唤选项', '超魔法选项'}
OLD_SUBCLASS_HEADINGS = {'Bard College', 'Sacred Oath', 'Druid Circle', 'Martial Archetype',
                         'Sorcerous Origin', 'Monastic Tradition', 'Arcane Tradition', 'Ranger Archetype',
                         'Roguish Archtype', 'Roguish Archetype', 'Divine Domain', 'Primal Path', 'Otherworldly Patron'}
GROUPS = ('起源专长', '通用专长', '战斗风格专长', '传奇恩惠专长')
ALIASES = {
    '机会攻击': ('借机攻击', 'opportunity attack'), '趁机攻击': ('借机攻击', 'opportunity attack'),
    '先攻检定': ('initiative',), '掷先攻': ('initiative',), '投掷先攻': ('initiative',),
    '魔法导弹': ('magic missile',), '盗贼': ('rogue',), '贤者': ('sage',),
    '警觉': ('alert',), '警戒': ('alert',), '火焰箭': ('fire bolt',),
    'high elves': ('high elf',), 'wood elves': ('wood elf',),
    **{alias: (title,) for title, aliases in character.BASIC_SECTIONS.items() for alias in aliases},
}
RELATED = {'先攻': ('警戒', '警觉', '战斗流程', '突袭'), '借机攻击': ('撤离', '反应', '战斗流程')}
ELF_LINEAGES = {'卓尔': 'Drow', '高等精灵': 'High Elf', '木精灵': 'Wood Elf'}
SPELL = re.compile(r'^(?:戏法|[一二三四五六七八九0-9]+环\s)|^[^\s]{1,4}\s+戏法')


def key(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().strip().split())


def heading(line):
    line = line.strip().rstrip('*＊').rstrip()
    match = character.BILINGUAL.fullmatch(line)
    if not match or not re.search(r'[\u3400-\u9fff]', match[1]) or re.search(r'[。！？；：\t]', line):
        return ()
    return match[1].strip(), match[2].strip()


def is_class_reference(label):
    return label in CLASS_REFERENCE or label.endswith(('列表', '总览', '概述'))


def category(source, label):
    if '/种族/' in source and label != '种族':
        return '种族'
    if '/背景/' in source and label not in {'背景', '背景概述'}:
        return '背景'
    parts = source.split('/')
    if len(parts) >= 3 and parts[1] in {'角色职业', '职业'} and label not in {'职业', '职业概述'}:
        if len(parts) == 4 and label != parts[2]:
            return '职业资料' if is_class_reference(label) else '子职'
        return '职业'
    if '/装备/' in source:
        return '装备'
    return '规则'


def entry_priority(source, kind, start):
    if kind != '规则':
        return 0
    if source.endswith('/战斗流程.htm') and start:
        return 0
    if '/术语汇编/' in source and start:
        return 1
    return 2 if start else 3


@dataclass(frozen=True)
class Entry:
    page_id: str
    source: str
    title: str
    roman: str
    kind: str
    start: int
    end: int
    heading_line: int
    priority: int
    searchable: str = field(compare=False, repr=False)


def build_entries(rows):
    items = []
    for row in rows:
        pid, source, label = row['id'], row['source'], row['label']
        if source == '玩家手册/职业/吟游诗人1.html':
            label = '吟游诗人'
        lines = row['text'].split('\n')
        edition = row['edition']
        is_spell = '/法术详述/' in source
        is_feat = (edition == '2014' and source.endswith('/自定义选项/专长.html')) or label in GROUPS
        page_kind = category(source, label)
        if not lines or not lines[0] or label == '术语速查':
            continue

        def add(title, roman, kind, start, end, title_line):
            if end <= start:
                return
            items.append(Entry(pid, source, title, roman, kind, start, end, title_line,
                               entry_priority(source, kind, title_line), key('\n'.join(lines[start:end]))))

        starts = []
        for i, line in enumerate(lines[:-1]):
            names = heading(line)
            if not names:
                continue
            nxt = lines[i+1].strip()
            if is_spell:
                if SPELL.match(nxt):
                    starts.append((i, names, '法术'))
            elif is_feat:
                if i and (edition == '2014' or any(nxt.startswith(group) for group in GROUPS)):
                    starts.append((i, names, '专长'))
            elif i and ('/术语汇编/' in source or '/进行游戏/' in source or '/战斗/' in source
                        or (edition == '2014' and '/属性值应用/' in source)):
                starts.append((i, names, '规则'))
        for j, (i, (title, roman), kind) in enumerate(starts):
            end = starts[j+1][0] if j+1 < len(starts) else len(lines)
            add(title, roman, kind, i+1, end, i)

        for title, roman, start, end in character.basic_sections(source, lines):
            add(title, roman, '规则', start, end, start)
        if source.endswith(('/装备/武器.htm', '/装备/武器.html')):
            for i, line in enumerate(lines):
                if '\t' in line and (names := heading(line.split('\t', 1)[0])):
                    add(*names, '装备', i, i + 1, i)
                elif edition == '2014' and (names := heading(line)) and i + 4 < len(lines) and re.match(r'^\d+\s*(?:cp|sp|ep|gp|pp)\b', lines[i+1], re.I):
                    add(*names, '装备', i, i + 5, i)
        if not is_spell:
            names = heading(lines[0])
            start = 1
            if page_kind == '子职' and (not names or names[0] != label):
                # Some 2014 pages start with a common preamble, then the actual subclass heading.
                match = next(((i, h) for i, line in enumerate(lines[:12])
                              if (h := heading(line)) and h[0] == label), None)
                if match:
                    i, names = match
                    start = i + 1
            if page_kind == '种族':
                # The traits, not flavour text, lead species results.
                trait = next((i for i, line in enumerate(lines[1:], 1)
                              if (h := heading(line)) and h[0].startswith(key(label))
                              and h[0].endswith(('特质', '特性')) and key(h[1]).endswith('traits')), None)
                if trait is not None:
                    start = trait + 1
                if edition == '2024' and label == '精灵' and trait is not None:
                    # Prefer the mechanical lineage rows over the identically named flavour headings.
                    for j, line in enumerate(lines[trait + 1:], trait + 1):
                        h = heading(line)
                        if h and ELF_LINEAGES.get(h[0]) == h[1] and j + 2 < len(lines):
                            add(*h, '种族', j + 1, j + 3, j)
            if not ('/术语汇编/' in source and starts):
                add(label, names[1] if names and key(label) == key(names[0]) else '', page_kind,
                    start, len(lines), (start - 1) if page_kind == '子职' else 0)
    return items


@lru_cache(maxsize=4)
def index(edition, revision):
    del revision
    with closing(rules.db()) as conn:
        rows = conn.execute("SELECT id,edition,source,label,text FROM page WHERE book='phb' AND edition=? ORDER BY source", (edition,))
        items = build_entries(rows)
    names = defaultdict(list)
    for entry in items:
        for name in {key(entry.title), key(entry.roman)} - {''}:
            names[name].append(entry)
    return items, names


def load(edition):
    if edition == rules.RETIRED_EDITION:
        raise ValueError(rules.RETIRED_MESSAGE)
    if edition not in rules.EDITIONS:
        raise ValueError('Unsupported edition')
    s = (rules.ROOT / 'rules.sqlite3').stat()
    return index(edition, (s.st_mtime_ns, s.st_size))


def cite(entry):
    item = {'title': entry.title, 'english': entry.roman, 'kind': entry.kind,
            'source': entry.source, 'line': entry.heading_line + 1, 'page_id': entry.page_id}
    if entry.kind in {'子职', '职业资料'}:
        item['class_name'] = entry.source.split('/')[2]
    return item


def order(entry):
    return (entry.priority, entry.source, entry.heading_line)


def mentions(term, text):
    if term.isascii():
        return re.search(r'(?<![a-z0-9])' + re.escape(term) + r'(?![a-z0-9])', text) is not None
    return term in text


TOPICS = {
    '职业表': '职业表', '等级表': '职业表', '升级表': '职业表', '法术位': '职业表',
    '特性': '职业特性', '职业特性': '职业特性', '专长': '专长',
    '转职': '子职', '子职': '子职', '子职业': '子职', '分支': '子职',
    '兼职': '兼职', '多职业': '兼职', '法表': '法表', '法术表': '法表', '法术列表': '法表',
    '熟练': '熟练', '武器熟练': '武器熟练', '军用武器熟练': '武器熟练',
    '技能熟练': '技能熟练', '豁免熟练': '豁免熟练', '工具熟练': '工具熟练',
    '护甲受训': '护甲受训', '护甲熟练': '护甲受训', '起始装备': '起始装备', '装备': '起始装备',
    '核心特质': '核心特质', '武器精通': '武器精通',
}
RINGS = '零一二三四五六七八九'
RING_QUERY = re.compile(r'^([0-9零一二三四五六七八九])\s*环$')
CLASS_LEVEL = re.compile(r'^\d+级[：:]')


def pagination(text, cap):
    """Prefer whole paragraphs/table rows; split only overlong lines, without dropping text."""
    parts, start = [], 0
    while len(text) - start > cap:
        cut = text.rfind('\n', start + 1, start + cap + 1)
        if cut < 0:
            cut = max(text.rfind(mark, start + cap // 2, start + cap) for mark in '。！？；') + 1
            if cut <= start:
                cut = start + cap
        else:
            cut = min(cut + 1, start + cap)
        parts.append((start, text[start:cut]))
        start = cut
    tail = text[start:]
    if parts and len(tail) < cap // 4:
        last_start, last = parts[-1]
        combined = last + tail
        mid = len(combined) // 2
        boundary = combined.rfind('\n', max(0, len(combined)-cap-1), min(mid+1, cap))
        if boundary >= 0 and 0 < boundary + 1 < len(combined):
            split = boundary + 1
            parts[-1] = (last_start, combined[:split])
            parts.append((last_start + split, combined[split:]))
            return parts
    parts.append((start, tail))
    return parts


def page_result(entry, edition, page, cap, *, body=None, from_line=None, **extra):
    if body is None:
        with closing(rules.db()) as conn:
            row = rules.page(conn, entry.page_id)
        body = '\n'.join(row['text'].split('\n')[entry.start:entry.end])
    parts = pagination(body, cap)
    if not 1 <= page <= len(parts):
        return {'status': 'page_out', 'edition': edition, 'title': entry.title, 'pages': len(parts)}
    start, text = parts[page-1]
    row = {**cite(entry), 'text': text.strip('\n'), 'page': page, 'pages': len(parts),
           'from_line': (from_line or entry.start + 1) + body.count('\n', 0, start), **extra}
    return {'status': 'exact', 'entry': row, 'edition': edition}


def class_root(entry):
    if entry.kind != '职业':
        return False
    source = entry.source.split('/')
    return ((len(source) == 4 and source[1] == '角色职业' and source[2] == entry.title
             and source[-1] == entry.title + '.htm')
            or (len(source) == 3 and source[1] == '职业' and
                (source[-1] == entry.title + '.html' or source[-1] == '吟游诗人1.html')))


def spell_list(edition, name):
    return (f'玩家手册2024/角色职业/{name}/{name}法术列表.htm' if edition == '2024'
            else f'玩家手册/魔法/法术列表/{name}.html')


def class_sources(entry, edition):
    name = entry.title
    parent = entry.source.rsplit('/', 1)[0]
    prefix = parent if edition == '2024' else parent + '/' + name
    path = spell_list(edition, name)
    with closing(rules.db()) as conn:
        rows = conn.execute("SELECT id,source,label FROM page WHERE book='phb' AND edition=? AND (source=? OR instr(source,?)=1) ORDER BY source",
                            (edition, path, prefix + '/')).fetchall()
    return path, rows


def is_subclass(row, entry, path):
    return row['source'] not in {path, entry.source} and category(row['source'], row['label']) == '子职'


def subclass_feature(lines, edition):
    intro = next((i for i, line in enumerate(lines) if
                  (edition == '2024' and CLASS_LEVEL.match(line) and '子职' in line)
                  or (edition == '2014' and (h := heading(line)) and h[1] in OLD_SUBCLASS_HEADINGS)), None)
    if intro is None:
        return None
    finish = next((i for i in range(intro + 1, len(lines)) if CLASS_LEVEL.match(lines[i]) or
                   (edition == '2014' and heading(lines[i]))), len(lines))
    return intro, finish


@lru_cache(maxsize=64)
def subclass_unlock(parent, edition, edition_index):
    roots = [item for item in load(edition)[1].get(key(parent), ()) if class_root(item)]
    if len(roots) != 1:
        return None
    with closing(rules.db()) as conn:
        row = rules.page(conn, roots[0].page_id)
    lines = row['text'].split('\n')
    span = subclass_feature(lines, edition)
    if span is None:
        return None
    start, end = span
    body = '\n'.join(lines[start:end])
    level = re.search(r'^([0-9]+)级[：:]|第([0-9]+)级(?:时|起)', body, re.M)
    # The original level-1 table rows also establish the initial choice when the prose omits it.
    table_tokens = {'术士': '施法，术法起源', '牧师': '施法，选择领域'}
    level_value = int(level[1] or level[2]) if level else None
    line_number = start + 1
    if edition == '2014' and parent in table_tokens:
        table = next((i for i, value in enumerate(lines[:start]) if table_tokens[parent] in value), None)
        if table is not None:
            ordinal = next(((i, match) for i in range(table - 1, max(-1, table - 8), -1)
                            if (match := re.fullmatch(r'([0-9]+)(?:st|nd|rd|th)', lines[i].strip()))), None)
            if ordinal:
                i, match = ordinal
                level_value, line_number = int(match[1]), i + 1
    return {'level': level_value, 'source': row['source'], 'line': line_number, 'text': body,
            'feature_line': start + 1, 'page_id': row['id']}


def unlocked(parent, edition):
    s = (rules.ROOT / 'rules.sqlite3').stat()
    return subclass_unlock(parent, edition, (s.st_mtime_ns, s.st_size))


def subclass_details(entry, edition, page, cap, *, selection=False):
    parent = cite(entry)['class_name']
    unlock = unlocked(parent, edition)
    info = {'unlock_level': unlock['level'] if unlock else None}
    if not selection:
        return page_result(entry, edition, page, cap, **info, guides=[f'转职 {entry.title}'])
    if not unlock:
        return {'status': 'detail_help', 'edition': edition, 'title': entry.title,
                'message': f'这是{parent}子职，但本地手册未定位到选择规则。', 'class': parent, 'options': ['转职']}
    with closing(rules.db()) as conn:
        child = rules.page(conn, entry.page_id)
    child_lines = child['text'].split('\n')
    requires = [(i + 1, line.strip()) for i, line in enumerate(child_lines)
                if re.match(r'^\s*[（(]?先[决決](?:条件)?[：:]', line)]
    if requires:
        extra = '子职页列有先决条款（请区分对子职本身或后续特性的要求）：\n' + '\n'.join(
            f'第 {i} 行：{line}' for i, line in requires)
    else:
        extra = '子职原文未另列先决条件。'
    level_note = '' if unlock['line'] == unlock['feature_line'] else f"选择等级见职业表第 {unlock['line']} 行。\n"
    body = level_note + unlock['text'] + '\n\n' + extra
    choice = Entry(unlock['page_id'], unlock['source'], entry.title, entry.roman, '子职',
                   unlock['feature_line']-1, 0, unlock['feature_line']-1, 0, '')
    result = page_result(choice, edition, page, cap, body=body, assembled=True, selection=True,
                         guides=[f'子职 {entry.title}'], **info)
    if result['status'] == 'exact':
        result['entry'].update(class_name=parent, requirement_source=entry.source,
                               feature_line=unlock['feature_line'])
    return result


def class_options(entry, edition):
    path, rows = class_sources(entry, edition)
    options = ['熟练', '武器熟练', '起始装备', '职业特性', '职业表', '专长', '转职']
    if edition == '2024' or entry.title in {'战士', '法师'}:
        options.append('兼职')
    if any(row['source'] == path for row in rows):
        options.extend(['法表', '法表 一环'])
    return options


def class_lookup(query, edition, page=1, cap=700):
    normalized = key(query)
    tokens = normalized.split()
    if len(tokens) < 2:
        _, names = load(edition)
        for suffix in sorted(TOPICS, key=len, reverse=True):
            prefix = normalized[:-len(suffix)] if normalized.endswith(suffix) else ''
            if prefix and any(class_root(item) for item in names.get(prefix, ())):
                tokens = [prefix, suffix]
                break
        else:
            return None
    # Resolve the whole class name first, not a substring of a different class.
    position = next((i for i, word in enumerate(tokens[1:], 1) if word in TOPICS), None)
    if position is None:
        return None
    name = ' '.join(tokens[:position])
    items, names = load(edition)
    del items
    roots = [item for item in names.get(name, ()) if class_root(item)]
    if len(roots) != 1:
        return None
    entry, raw_topic = roots[0], tokens[position]
    topic, tail = TOPICS[raw_topic], ' '.join(tokens[position+1:])
    path, sources = class_sources(entry, edition)
    title = f'{entry.title}｜{topic}'

    def missing(message):
        return {'status': 'detail_help', 'edition': edition, 'title': title, 'message': message,
                'options': class_options(entry, edition), 'class': entry.title}

    def section(row, start, end, *, suffix='', guides=(), body=None, assembled=False):
        if start >= end and body is None:
            return missing('本版原文中没有找到这个独立小节。')
        target = Entry(row['id'], row['source'], title + suffix, '', '职业', start, end, start, 0, '')
        if body is None:
            body = '\n'.join(row['text'].split('\n')[start:end])
        return page_result(target, edition, page, cap, body=body, guides=list(guides), assembled=assembled,
                           class_name=entry.title, subsection=topic)

    with closing(rules.db()) as conn:
        row = rules.page(conn, entry.page_id)
        lines = row['text'].split('\n')
        features = [i for i, line in enumerate(lines) if CLASS_LEVEL.match(line)]
        features_at = next((i for i, line in enumerate(lines) if 'Class Features' in line and len(line) < 66), None)
        if topic == '法表':
            list_row = next((r for r in sources if r['source'] == path), None)
            if list_row is None:
                return missing('本版没有该职业的通用法表；若是子职施法，请查该子职。')
            spell = rules.page(conn, list_row['id'])
            sl = spell['text'].split('\n')
            rings = {}
            for i, line in enumerate(sl):
                if '\t' in line:
                    continue
                line = line.strip()
                match = re.fullmatch(rf'([{RINGS}0-9])环(?:{entry.title}法术|\s*戏法)?', line)
                if line.startswith('戏法（'):
                    rings[0] = i
                elif match:
                    marker = match[1]
                    rings[int(marker) if marker.isascii() else RINGS.index(marker)] = i
            ring_names = ['戏法' if n == 0 else f'{RINGS[n]}环' for n in sorted(rings)]
            guides = [f'{entry.title} 法表 {label}' for label in ring_names]
            if not tail:
                return section(spell, 0, 1, body='可查环阶：' + '、'.join(ring_names), guides=guides, assembled=True)
            m = RING_QUERY.fullmatch(tail)
            if tail != '戏法' and not m:
                return missing('请指定戏法或一至九环，例如「法师 法表 一环」。')
            ring = 0 if tail == '戏法' else int(m[1]) if m[1].isascii() else RINGS.index(m[1])
            if ring not in rings:
                return missing('该职业的本版法表没有这个环阶。')
            start = rings[ring]
            end = min((i for i in rings.values() if i > start), default=len(sl))
            suffix = '｜戏法' if not ring else f'｜{RINGS[ring]}环'
            adjacent = [f'{entry.title} 法表 ' + ('戏法' if n == 0 else f'{RINGS[n]}环')
                        for n in (ring-1, ring+1) if n in rings]
            return section(spell, start+1, end, suffix=suffix, guides=adjacent)

        if topic == '子职':
            if tail:
                sub = next((r for r in sources if is_subclass(r, entry, path)
                            and (key(r['label']) == tail or any(x.page_id == r['id'] for x in names.get(tail, ())))), None)
                if sub is None:
                    return missing('没有找到该职业下的这个子职。先查「' + entry.title + ' 转职」看列表。')
                child = next(x for x in names[key(sub['label'])] if x.page_id == sub['id'] and x.kind == '子职')
                result = subclass_details(child, edition, page, cap)
                if result['status'] == 'exact':
                    result['entry'].update(title=title + '｜' + child.title, english='')
                return result
            candidates = [r['label'] for r in sources if is_subclass(r, entry, path)]
            span = subclass_feature(lines, edition)
            intro, finish = span or (0, 0)
            text = '\n'.join(lines[intro:finish]) + '\n\n' if span else ''
            text += '本地手册子职：' + ('、'.join(candidates) or '未找到独立子职页面')
            return section(row, intro or 0, (intro or 0)+1, body=text,
                           guides=[f'{entry.title} 转职 {label}' for label in candidates], assembled=True)

        if tail and topic != '职业特性':
            return missing('这个子查询不接受额外关键词。')
        if topic in {'熟练', '武器熟练', '技能熟练', '豁免熟练', '工具熟练', '护甲受训', '起始装备', '核心特质'}:
            guides = ['武器熟练', '军用武器'] if topic in {'熟练', '武器熟练'} else []
            if edition == '2024':
                words = {'武器熟练': ('武器熟练',), '技能熟练': ('技能熟练',), '豁免熟练': ('豁免熟练',),
                         '工具熟练': ('工具熟练',), '护甲受训': ('护甲受训', '护甲训练'), '起始装备': ('起始装备',),
                         '熟练': ('豁免熟练', '技能熟练', '武器熟练', '工具熟练', '护甲受训', '护甲训练'),
                         '核心特质': ('主要属性', '生命值骰', '豁免熟练', '技能熟练', '武器熟练', '工具熟练', '护甲受训', '护甲训练', '起始装备')}[topic]
                hits = [i for i, l in enumerate(lines[:30]) if '\t' in l and l.strip().startswith(words)]
                if hits:
                    return section(row, hits[0], hits[-1] + 1, body='\n'.join(lines[i] for i in hits), guides=guides, assembled=len(hits) > 1)
            else:
                first = next((i for i, l in enumerate(lines) if (h := heading(l)) and h[1].casefold() == 'proficiencies'), None)
                equip = next((i for i, l in enumerate(lines) if (h := heading(l)) and h[1].casefold() in {'equipment', 'starting equipment'}), None)
                if topic == '起始装备' and equip is not None:
                    end = next((i for i in range(equip + 1, len(lines)) if heading(lines[i])), len(lines))
                    return section(row, equip + 1, end)
                if first is not None and topic != '起始装备':
                    end = next((i for i in range(first + 1, len(lines)) if heading(lines[i])), len(lines))
                    prefix = {'武器熟练': '武器', '技能熟练': '技能', '豁免熟练': '豁免', '工具熟练': '工具', '护甲受训': '护甲'}.get(topic)
                    if prefix:
                        hits = [i for i in range(first + 1, end) if lines[i].lstrip().startswith((prefix + '：', prefix + ':'))]
                        if hits:
                            return section(row, hits[0], hits[0] + 1, guides=guides)
                    elif topic == '熟练':
                        return section(row, first + 1, end, guides=guides)
            return missing('本版职业原文没有列出这项独立信息。')
        if topic == '武器精通':
            first = next((i for i in features if '武器精通' in lines[i]), None)
            if first is not None:
                return section(row, first, next((i for i in features if i > first), len(lines)), guides=['精通词条', f'{entry.title} 武器熟练'])
            return missing('本版没有找到该职业的武器精通特性；可以查该职业的武器熟练。')
        if topic == '职业表':
            if edition == '2024' and features:
                first = next((i for i in range(features[0]) if re.match(r'^等级\s*\t', lines[i])), None)
                if first is not None:
                    return section(row, first, features[0])
            if edition == '2014':
                first = next((i for i, line in enumerate(lines) if line.strip() == entry.title + '职业表'), None)
                if first is not None:
                    end = next((i for i in range(first+1, len(lines)) if heading(lines[i])), len(lines))
                    return section(row, first+1, end)
        if topic == '职业特性':
            first = features[0] if features else features_at
            if first is not None:
                starts = features or [i for i in range(first + 1, len(lines)) if heading(lines[i])]
                sections = [(i, heading(CLASS_LEVEL.sub('', lines[i]).strip())) for i in starts]
                if tail:
                    hits = [(i, h) for i, h in sections if h and tail in {key(n) for n in h}]
                    if len(hits) == 1:
                        i, h = hits[0]
                        end = next((j for j in starts if j > i), len(lines))
                        return section(row, i, end, suffix='｜' + h[0])
                    return missing('未找到同名职业特性。可不加名称查看全部，或按原文标题查询。')
                guides = [f'{entry.title} 特性 {h[0]}' for _, h in sections if h][:4]
                return section(row, first, len(lines), guides=guides)
        if topic == '兼职':
            first = next((i for i, line in enumerate(lines) if 'As a Multiclass Character' in line), None)
            if first is not None and features_at is not None and features_at > first:
                return section(row, first, features_at, guides=['规则 兼职'])
            general = next((item for item in [*names.get('兼职', ()), *names.get('multiclassing', ())]
                            if item.kind == '规则'), None)
            if general:
                fallback = rules.page(conn, general.page_id)
                return section(fallback, general.start, general.end, suffix='｜通用规则')
        if topic == '专长':
            starts = [i for i, line in enumerate(lines) if (CLASS_LEVEL.match(line) if features else
                      (i > (features_at or 0) and heading(line)))]
            spans = [(start, starts[j+1] if j+1 < len(starts) else len(lines))
                     for j, start in enumerate(starts)]
            selected = [(a, b) for a, b in spans if any(k in lines[a] for k in ('战斗风格', '属性值提升', '传奇恩惠'))]
            if selected:
                text = '\n\n'.join('\n'.join(lines[a:b]) for a, b in selected)
                guides = ['专长 属性值提升', '规则 战斗风格专长'] if edition == '2024' else ['规则 专长']
                return section(row, selected[0][0], selected[-1][1], body=text, guides=guides, assembled=True)
        return missing('本版原文中没有找到这个独立小节。')


def lookup(query, edition='2024', kind='', related=False, limit=7, text_limit=700, page=1, *, selection=False):
    q = key(query)
    if len(q) < 2 or len(q) > 48 or kind not in (*KINDS, ''):
        raise ValueError('Invalid rule query or category')
    items, names = load(edition)
    if not related and kind in {'', '规则', '装备'}:
        for label, (melee, ranged, english) in character.CATEGORY_QUERIES.items():
            if q not in {label, label + '熟练', label + '熟练项', english, english + ' proficiency'}:
                continue
            entries = [next((e for e in names.get(key(n), ()) if e.kind == '规则'), None)
                       for n in ('武器熟练', melee, ranged)]
            rule, near, far = entries
            if rule and near and far:
                with closing(rules.db()) as conn:
                    lines = rules.page(conn, rule.page_id)['text'].split('\n')
                heading_line = near.heading_line
                description = f'{label}分为近战与远程两类。拥有该类武器熟练时，用该类武器发动攻击，攻击检定加熟练加值。'
                excerpt = '\n'.join(lines[rule.start + 1:rule.end]).strip()
                example = '、'.join(value.split('\t')[0].strip() for value in lines[heading_line + 1:near.end] if '\t' in value)[:170]
                return page_result(rule, edition, page, text_limit, body='\n'.join(filter(None, (description, excerpt, '近战条目：' + example if example else ''))),
                                   title=label + ('熟练' if '熟练' in q or 'proficiency' in q else ''),
                                   guides=[melee, ranged, '战士 武器熟练'] + (['武器精通'] if edition == '2024' else []), assembled=True)
    if not related and not kind and q in {'武器精通', 'weapon mastery'} and edition == '2024':
        return lookup('精通词条', edition, '规则', text_limit=text_limit, page=page)
    terms = tuple(dict.fromkeys((q, *ALIASES.get(q, ()))))
    def matches_kind(item):
        return not kind or item.kind == kind or (kind == '职业' and item.kind in {'子职', '职业资料'})
    exact = {item for item in names.get(q, ()) if matches_kind(item)}
    if not exact or related:
        exact.update(item for t in terms for item in names.get(t, ()) if matches_kind(item))
    # Different categories are genuinely ambiguous. Same rules term in rules/glossary
    # is one concept: prefer the procedural definition, retain the glossary as related.
    concepts = defaultdict(list)
    for item in sorted(exact, key=order):
        identity = (item.kind, key(item.title), item.roman if item.kind != '规则' else '')
        concepts[identity].append(item)
    roots = [group[0] for group in concepts.values()]
    if not related and len(roots) == 1:
        entry = roots[0]
        if entry.kind == '子职':
            return subclass_details(entry, edition, page, text_limit, selection=selection)
        guides = [f'{entry.title} {topic}' for topic in class_options(entry, edition)] if class_root(entry) else []
        return page_result(entry, edition, page, text_limit, guides=guides)
    if roots and not related:
        return {'status': 'ambiguous', 'edition': edition, 'candidates': [cite(x) for x in roots[:limit]]}

    def rank(item):
        title, en = key(item.title), key(item.roman)
        if item in exact:
            return 0
        if any(title.startswith(t) or en.startswith(t) for t in terms):
            return 1
        if any(t in title or (en and mentions(t, en)) for t in terms):
            return 2
        if related and item.title in RELATED.get(q, ()):
            return 3
        if related and any(mentions(t, item.searchable) for t in terms):
            return 4
        return 5

    ranked = []
    for item in items:
        if not matches_kind(item):
            continue
        level = rank(item)
        if level < 5:
            ranked.append((level, item))
    ranked.sort(key=lambda pair: (pair[0], *order(pair[1])))
    unique = {}
    for level, item in ranked:
        identity = (item.kind, key(item.title), item.roman if item.kind != '规则' else '')
        unique.setdefault(identity, {**cite(item), 'match': ('同名' if level == 0 else '标题' if level <= 2 else '关联' if level == 3 else '正文提及')})
        if len(unique) >= limit:
            break
    return {'status': 'related' if related else 'not_exact', 'edition': edition, 'candidates': list(unique.values())}
