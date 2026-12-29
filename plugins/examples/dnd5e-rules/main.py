"""DiceFrame read-only tools backed by the local D&D 5e archive."""
from copy import deepcopy
from functools import lru_cache
from time import monotonic

from src.plugin_sdk import ToolRuntime

import character_rules
import rules_lookup

runtime = ToolRuntime()


def schema(properties, *required):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


def result(data, text):
    return {'data': data, 'content': [{'type': 'text', 'text': text}]}


def public_citation(row):
    return {key: value for key, value in row.items() if key != 'original_file'}


@runtime.tool(name='search_rules', title='检索 D&D 全库', agent_effect='read_only',
              description='检索本地 CHM；默认修订版。edition=all 查全库，book 可用书目名称。',
              input_schema=schema({'query': {'type': 'string', 'minLength': 1, 'maxLength': 160},
                                   'edition': {'enum': ['2024', 'all', 'supplement']},
                                   'book': {'type': 'string', 'minLength': 1, 'maxLength': 72},
                                   'limit': {'type': 'integer', 'minimum': 1, 'maximum': 10}}, 'query'))
def search_rules(arguments, _context):
    if not (rules_lookup.ROOT / 'rules.sqlite3').is_file():
        return result({'status': 'unavailable', 'hits': []}, '未配置本地规则库。')
    found = rules_lookup.search(**arguments)
    found['hits'] = [public_citation(row) for row in found['hits']]
    text = '\n'.join(f"{row['label']} | {row['source']} | {row['id']} | 第 {row['part']} 段"
                     for row in found['hits'])
    return result(found, text or '无匹配。可试正式名称或其他译名。')


@runtime.tool(name='read_rule', title='读取已校验的规则原文', agent_effect='read_only',
              description='使用检索所得页 ID 和段号读取原文，带校验与出处。',
              input_schema=schema({'page_id': {'type': 'string', 'pattern': '^dnd-[0-9a-f]{24}$'},
                                   'part': {'type': 'integer', 'minimum': 1}}, 'page_id'))
def read_rule(arguments, _context):
    if not (rules_lookup.ROOT / 'rules.sqlite3').is_file():
        return result({'status': 'unavailable'}, '未配置本地规则库。')
    data = public_citation(rules_lookup.read_rule(**arguments))
    return result(data, f"{data['source']}（{data['part']}/{data['parts']}）\n{data['text']}")


@lru_cache(maxsize=64)
def _round_evidence_cached(revision, window, request, terms):
    return character_rules.lookup(request=request, terms=terms, include_basics=False, max_items=3, max_text=2800)


@runtime.tool(name='round_evidence', title='D&D 回合规则证据', agent_effect='read_only',
              description='从行动文本或至多三个明确术语定位修订版玩家手册原文；不包含车卡基础章节。',
              input_schema=schema({'request': {'type': 'string', 'maxLength': 2400},
                                   'terms': {'type': 'array', 'maxItems': 3,
                                             'items': {'type': 'string', 'minLength': 2, 'maxLength': 48}}}))
def round_evidence(arguments, _context):
    try:
        stat = (character_rules.rules.ROOT / 'rules.sqlite3').stat()
    except FileNotFoundError:
        return result({'status': 'unavailable', 'snippets': []}, '未配置本地规则库。')
    revision = (stat.st_mtime_ns, stat.st_size)
    data = deepcopy(_round_evidence_cached(
        revision, int(monotonic() // 30), arguments.get('request', ''), tuple(arguments.get('terms', ())),
    ))
    text = '\n\n'.join(f"{row['source']}:{row['from_line']} [{row['page_id']}]\n{row['text']}"
                        for row in data['snippets'])
    return result(data, text or '当前行动未命中修订版玩家手册。')


if __name__ == '__main__':
    runtime.run()
