"""Deterministic, bounded D&D character rule retrieval for local AI callers."""
from contextlib import closing
from functools import lru_cache
import importlib.util
from pathlib import Path
import re

# The QQ adapter loads its extensions by absolute path, without changing sys.path.
spec = importlib.util.spec_from_file_location('dnd5e_shared_lookup', Path(__file__).with_name('rules_lookup.py'))
rules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rules)

CORE = '玩家手册2024/创建角色/'
ABILITY = CORE + '第三步：确定属性值.htm'
ORIGIN = CORE + '第二步：确定起源.htm'
CREATION = CORE + '创建你的角色.htm'
MULTICLASS = CORE + '兼职.htm'
ALIASES = {
    '购点': ABILITY, '27点': ABILITY, '27 点': ABILITY, 'point buy': ABILITY, 'point cost': ABILITY,
    '标准数列': ABILITY, 'standard array': ABILITY, '起源': ORIGIN, '创建角色': CREATION,
    '车卡': CREATION, '制卡': CREATION, 'character creation': CREATION, '兼职': MULTICLASS,
    '多职业': MULTICLASS, 'multiclassing': MULTICLASS, 'multiclass': MULTICLASS,
}
# Short generic titles cause noisy accidental matches in natural-language concepts.
GENERIC = {'职业', '特性', '背景', '专长', '种族', '施法', '法术', '目录', '角色', '装备', '语言', '其他', 'credits'}
SCOPES = ('/角色职业/', '/角色起源/', '/角色种族/', '/种族/', '/背景/', '/专长/', '/术语汇编/', '/装备/')
MAX_TEXT = 4800
MAX_ITEMS = 6
BILINGUAL = re.compile(r"^([^\t|｜]{1,24}?)(?:\s*[|｜]\s*|\s+|(?<=[\u3400-\u9fff]))([A-Za-z][A-Za-z0-9’'(),+ /–-]{1,65})$")
TERM_ALIASES = {'魔法导弹': 'magic missile', '火焰箭': 'fire bolt', '贤者': 'sage',
                '魔能爆': 'eldritch blast', '盗贼': 'rogue', '邪术师': 'warlock', '机会攻击': '借机攻击'}


def names(line):
    mat = BILINGUAL.fullmatch(line)
    if mat and re.search(r'[\u3400-\u9fff]', mat[1]):
        return rules.norm(mat[1]), rules.norm(mat[2])
    return ()


BASIC_SECTIONS = {
    '武器熟练': ('武器熟练项', 'weapon proficiency', 'weapon proficiencies'),
    '简易近战武器': ('simple melee weapons',), '简易远程武器': ('simple ranged weapons',),
    '军用近战武器': ('martial melee weapons',), '军用远程武器': ('martial ranged weapons',),
    '护甲受训': ('护甲熟练', '护甲熟练项', 'armor training', 'armor proficiency'),
    '精通词条': ('武器精通', 'weapon mastery', 'mastery properties'),
    '技能熟练': ('skill proficiencies',), '豁免检定熟练': ('豁免熟练', 'saving throw proficiencies'),
    '装备熟练': ('工具熟练', 'equipment proficiencies', 'tool proficiency'),
    '购点法': ('购点', '27点', '27 点', 'point buy', 'point cost'),
}
CATEGORY_QUERIES = {'简易武器': ('简易近战武器', '简易远程武器', 'simple weapons'),
                    '军用武器': ('军用近战武器', '军用远程武器', 'martial weapons')}


def basic_sections(source, lines):
    """Yield exact spans of equipment and character-creation sections in either PHB."""
    if source.endswith('/装备/护甲与盾牌.html'):
        for i, line in enumerate(lines):
            if line.startswith('护甲熟练项Armor Proficiency'):
                yield '护甲受训', 'armor proficiency', i, i + 1
    if source.endswith('/装备/工具.html') and len(lines) > 1:
        yield '装备熟练', 'tool proficiency', 1, 2
    if source.endswith('/第一章：一步步创建你的角色.htm'):
        for i, line in enumerate(lines):
            if '总计27点' in line:
                yield '购点法', 'point cost', max(0, i - 1), min(i + 9, len(lines))
                break
    if source.endswith(('/装备/武器.htm', '/装备/武器.html', '/装备/护甲.htm', '/装备/护甲.html')):
        for i, line in enumerate(lines):
            h = names(line)
            if not h or '\t' in line:
                continue
            zh = next((label for label, aliases in BASIC_SECTIONS.items() if h[0] in (label, *aliases)), '')
            if zh:
                end = next((j for j in range(i + 1, len(lines)) if '\t' not in lines[j] and names(lines[j])), len(lines))
                yield zh, h[1], i, end
    if source.endswith('/装备/精通词条.htm'):
        yield '精通词条', 'mastery properties', 0, len(lines)
        starts = [(i, h) for i, line in enumerate(lines[1:], 1) if (h := names(line))]
        for j, (i, (zh, en)) in enumerate(starts):
            yield zh, en, i, starts[j + 1][0] if j + 1 < len(starts) else len(lines)
    if source.endswith('/进行游戏/熟练.htm'):
        starts = [(i, h) for i, line in enumerate(lines[1:], 1) if '\t' not in line and (h := names(line))]
        for j, (i, (zh, en)) in enumerate(starts):
            if zh in BASIC_SECTIONS:
                yield zh, en, i, starts[j + 1][0] if j + 1 < len(starts) else len(lines)
    if source == ABILITY:
        for i, line in enumerate(lines):
            if line.startswith('购点法'):
                end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith('分配属性值')), min(i + 8, len(lines)))
                yield '购点法', 'point cost', i, end
                break


PLAY_TERMS = {
    '躲藏': ('躲藏动作', 'hide', 'hiding'),
    '撤离': ('撤离动作', 'disengage'), '搜索': ('搜索动作', 'search action'),
    '研究': ('研究动作', 'study action'), '回避': ('回避动作', 'dodge'),
    '借机攻击': ('机会攻击', '趁机攻击', 'opportunity attack', 'opportunity attacks'),
    '突袭': ('被突袭', '被伏击', '受惊袭', 'surprise'),
    '擒抱': ('grappling',), '专注': ('维持专注', 'concentration'),
    '被动察觉': ('passive perception',), '困难地形': ('difficult terrain',),
    '掩护': ('半身掩护', '四分之三掩护', '全身掩护', 'half cover', 'three-quarters cover', 'total cover'),
    '死亡豁免检定': ('死亡豁免', 'death save', 'death saving throw'),
}
PLAY_SOURCES = {'动作.htm', '状态.htm', '其他术语.htm'}
NARRATIVE_HEADING = re.compile(r'^[\u3400-\u9fff\s]+\s+[A-Za-z][A-Za-z’\' /+\-]+(?:【(?:动作|状态)】)?$')


def play_sections(source, lines):
    """Index verified PHB heading spans rather than broad page-name hits."""
    section = source.rsplit('/', 1)[-1]
    glossary = '/术语汇编/' in source and section in PLAY_SOURCES
    if not glossary and not ('/进行游戏/' in source and section in {'发动攻击.htm', '生命值降至0点.htm'}):
        return
    starts = [(i, names(line.split('【', 1)[0])) for i, line in enumerate(lines) if NARRATIVE_HEADING.fullmatch(line)]
    for pos, (start, keys) in enumerate(starts):
        if not keys:
            continue
        zh, en = keys
        if glossary and section == '其他术语.htm' and (zh not in PLAY_TERMS or zh in {'掩护', '死亡豁免检定'}):
            continue
        if not glossary and zh != {'发动攻击.htm': '掩护', '生命值降至0点.htm': '死亡豁免检定'}[section]:
            continue
        if section == '动作.htm' and not lines[start].endswith('【动作】'):
            continue
        if section == '状态.htm' and not lines[start].endswith('【状态】'):
            continue
        end = starts[pos + 1][0] if pos + 1 < len(starts) else len(lines)
        yield (zh, en, *PLAY_TERMS.get(zh, ())), start, end


@lru_cache(maxsize=4)
def index(revision, gameplay=False):
    del revision
    with closing(rules.db()) as conn:
        rows = conn.execute("SELECT id,source,label,title,text FROM page WHERE edition='2024' AND book='phb' ORDER BY source")
        entries, sources = {}, {}
        for row in rows:
            source, pid = row['source'], row['id']
            lines = row['text'].split('\n')
            sources[source] = (pid, 0, min(len(lines), 48))
            if '/法术详述/' in source or '/专长/' in source:
                starts = []
                for i, line in enumerate(lines[:-1]):
                    keys = names(line)
                    if not keys:
                        continue
                    nxt = lines[i + 1]
                    if ('/法术详述/' in source and re.match(r'^(?:戏法|[一二三四五六七八九0-9]+环)\s*', nxt)
                            or '/专长/' in source and ('专长' in nxt[:24] or nxt.startswith(('先决条件', '前置条件')))):
                        starts.append((i, keys))
                for n, (start, keys) in enumerate(starts):
                    end = starts[n+1][0] if n+1 < len(starts) else len(lines)
                    for alias in keys:
                        entries.setdefault(alias, (pid, start, end))
            if source.endswith('/装备/武器.htm') or source.endswith('/装备/护甲.htm'):
                for i, line in enumerate(lines):
                    key = rules.norm(line.split('\t', 1)[0])
                    if '\t' in line and 2 <= len(key) <= 22 and key not in GENERIC | {'名称', '护甲等级', '武器名称'}:
                        for alias in (names(key) or (key,)):
                            entries.setdefault(alias, (pid, i, i+1))
            for title, roman, start, end in basic_sections(source, lines):
                for alias in (title, roman, *BASIC_SECTIONS.get(title, ())):
                    entries[rules.norm(alias)] = (pid, start, end)
            if gameplay:
                for aliases, start, end in play_sections(source, lines):
                    for alias in aliases:
                        entries[rules.norm(alias)] = (pid, start, end)
            if any(scope in source for scope in SCOPES):
                for alias in (rules.norm(row['label']), *names(row['title'])):
                    if alias not in GENERIC and len(alias) >= 2 and len(alias) <= 50:
                        entries.setdefault(alias, sources[source])
        for alias, source in ALIASES.items():
            if source in sources:
                entries.setdefault(alias, sources[source])
        for alias, target in TERM_ALIASES.items():
            if target in entries:
                entries[alias] = entries[target]
        return entries, sources


def _match(term, text):
    if re.search('[a-z]', term) and term.isascii():
        return re.search(r'(?<![a-z0-9])' + re.escape(term) + r'(?![a-z0-9])', text) is not None
    return term in text


def _fragment(row, ref, term, remaining):
    _, start, end = ref
    lines = row['text'].split('\n')
    block = '\n'.join(lines[start:end])
    if len(block) > remaining:
        cut = block.rfind('\n', 0, remaining + 1)
        cut = cut if cut > remaining // 2 else remaining
        excerpt = block[:cut]
    else:
        excerpt = block
    return {'term': term, 'page_id': row['id'], 'source': row['source'], 'title': lines[start],
            'edition': row['edition'], 'book': row['book'],
            'reference_only': row['edition'] != '2024' or row['book'] != 'phb',
            'from_line': start + 1, 'text': excerpt, 'truncated': len(excerpt) != len(block)}


def lookup(request='', terms=(), current=(), *, include_basics=True, max_items=MAX_ITEMS, max_text=MAX_TEXT):
    """Prioritize 2024 PHB; broader sources are reference-only, never build authority."""
    if isinstance(terms, (str, bytes)) or not isinstance(terms, (list, tuple)):
        raise ValueError('terms must be a list of rule names')
    if len(terms) > 3 or any(not isinstance(x, str) or not 2 <= len(x.strip()) <= 48 for x in terms):
        raise ValueError('Provide at most three rule names, 2–48 characters each')
    stat = (rules.ROOT / 'rules.sqlite3').stat()
    entries, sources = index((stat.st_mtime_ns, stat.st_size), gameplay=not include_basics)
    text = rules.norm(str(request)[:2400])
    explicit = list(dict.fromkeys(rules.norm(x) for x in terms))
    def category_refs(term):
        for label, (melee, ranged, english) in CATEGORY_QUERIES.items():
            if term in (label, label + '熟练', label + '熟练项', english) and melee in entries and ranged in entries:
                yield term, entries.get('武器熟练')
                yield melee, entries[melee]
                yield ranged, entries[ranged]

    selected = [row for q in explicit for row in (list(category_refs(q)) or [(q, entries.get(q))])]
    if not explicit:
        broad = {'动作', '搜索', '研究', '回避', '撤离', 'search', 'study', 'dodge', 'disengage', 'hide', 'cover'}
        auto = [(q, ref) for q, ref in entries.items() if (include_basics or q not in broad) and _match(q, text)]
        if not include_basics:
            specific = {q for q, _ in auto if q != '攻击' and q.endswith('攻击')}
            if specific and '攻击' not in re.sub('|'.join(map(re.escape, sorted(specific, key=len, reverse=True))), '', text):
                auto = [(q, ref) for q, ref in auto if q != '攻击']
        auto.sort(key=lambda pair: (pair[1][1] == 0, text.find(pair[0]), -len(pair[0]), pair[0]))
        if not include_basics:
            seen_refs = set()
            distinct = []
            for term, ref in auto:
                if ref not in seen_refs:
                    distinct.append((term, ref))
                    seen_refs.add(ref)
            auto = distinct
        for label, (_, _, english) in CATEGORY_QUERIES.items():
            term = next((q for q in (label + '熟练项', label + '熟练', label, english) if _match(q, text)), '')
            if term:
                selected.extend(category_refs(term))
        if include_basics:
            # Prefer named species and lineage evidence before broad creation excerpts.
            # Exact catalog names only; never scan every source body per request.
            species = []
            for row in rules.species_catalog():
                names_in_row = [(row['label'], (row['id'], 0, 18), False)]
                names_in_row += [(alias, (row['id'], start, end), True)
                                 for name, roman, start, end in row['variants'] for alias in (name, roman) if alias]
                for name, ref, variant in names_in_row:
                    q = rules.norm(name)
                    if q and _match(q, text):
                        species.append((q, ref, row['book'] != 'phb', not variant))
            species.sort(key=lambda x: (x[2], x[3], -len(x[0]), text.find(x[0])))
            chosen = {}
            for q, ref, _, _ in species:
                chosen.setdefault(q, ref)
            selected.extend(list(chosen.items())[:4])
        selected.extend(auto[:12])
        selected.extend((q, entries[q]) for x in current[:4] if (q := rules.norm(str(x))) in entries)
        if include_basics:
            selected.extend((label, sources[path]) for label, path in [('创建角色', CREATION), ('购点', ABILITY), ('起源', ORIGIN)] if path in sources)
    snippets, missed, seen = [], [], set()
    remaining = max_text
    if not selected:
        return {'status': 'no_match', 'edition': '2024', 'book': 'phb',
                'snippets': [], 'missing_terms': []}
    with closing(rules.db()) as conn:
        verified_pages = {}

        def verified_page(page_id):
            if page_id not in verified_pages:
                verified_pages[page_id] = rules.page(conn, page_id)
            return verified_pages[page_id]

        for term, ref in selected:
            if len(snippets) >= max_items or remaining < 300:
                break
            if ref is None and include_basics and (matches := rules.species_hits(term)):
                species, variant = matches[0]
                ref = (species['id'], *variant[2:]) if variant else (species['id'], 0, 18)
            if ref is None:
                # Literal full-text fallback is only used on focused, explicit requests.
                scopes = [('2024', 'phb', False)]
                if include_basics:
                    scopes = [('supplement', 'all', True), *scopes, ('all', 'all', False)]
                for edition, book, exact_label in scopes:
                    found = rules.search(term, edition, book, 6)
                    for hit in found['hits']:
                        if exact_label and rules.norm(hit['label']) != term:
                            continue
                        row = verified_page(hit['id'])
                        lines = row['text'].split('\n')
                        match = next((i for i, line in enumerate(lines)
                                      if _match(found['matched_term'], rules.norm(line))), None)
                        if match is None and rules.norm(hit['label']) == term and row['text']:
                            match = 0
                        if match is not None:
                            ref = (hit['id'], max(0, match-1), min(len(lines), match+7))
                            break
                    if ref is not None:
                        break
                if ref is None:
                    missed.append(term)
                    continue
            if ref in seen:
                continue
            seen.add(ref)
            row = verified_page(ref[0])
            cap = min(remaining, 1550 if explicit else 1050)
            item = _fragment(row, ref, term, cap)
            remaining -= len(item['text'])
            snippets.append(item)
    return {'status': 'ok' if snippets else 'no_match', 'edition': '2024', 'book': 'phb',
            'snippets': snippets, 'missing_terms': missed}
