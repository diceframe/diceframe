"""QQ shop: deterministic shelves and DiceFrame-authoritative settlement."""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.plugin_sdk import BridgeExtensionRuntime

import dm_shop

runtime = BridgeExtensionRuntime()
data_dir = Path(os.environ.get('DICEFRAME_PLUGIN_DATA_DIR') or '.')
TZ = timezone(timedelta(hours=8))
DEFAULT_CATALOG = {
    'shop_name': '石桥镇·杂货铺', 'owner': '老哈克',
    'note': '概不赊账，不议价；未标价商品请让店主报价。',
    'items': [
        {'name': '治疗药水', 'price': '50金/瓶', 'stock': 3, 'note': '恢复 2d4+2 生命', 'aliases': ['药水', '红药']},
        {'name': '火把', 'price': '1金/支', 'stock': 20, 'note': '燃烧 1 小时'},
        {'name': '麻绳(50尺)', 'price': '5金/捆', 'stock': 6, 'aliases': ['麻绳', '绳子']},
        {'name': '口粮(1天)', 'price': '5银/份', 'stock': 30, 'aliases': ['口粮', '干粮']},
        {'name': '铁蒺藜', 'price': '10金/袋', 'stock': 4},
        {'name': '盗贼工具', 'price': '25金/套', 'stock': 1},
    ],
}
ROTATION_POOL = [
    {'name': '粉笔', 'price': '1金/盒', 'stock': 5, 'tag': '标记'},
    {'name': '油瓶', 'price': '2金/瓶', 'stock': 4, 'tag': '燃料'},
    {'name': '空玻璃瓶', 'price': '2金/个', 'stock': 3, 'tag': '容器'},
    {'name': '铁楔', 'price': '1金/枚', 'stock': 8, 'tag': '固定'},
    {'name': '镜子', 'price': '5金/面', 'stock': 2, 'tag': '观察'},
    {'name': '铃铛', 'price': '2金/个', 'stock': 3, 'tag': '示警'},
    {'name': '小铁铲', 'price': '3金/把', 'stock': 3, 'tag': '挖掘'},
    {'name': '水袋', 'price': '2金/个', 'stock': 4, 'tag': '补给'},
]
_TAGS = {'治疗药水': ('常见', '回复'), '火把': ('普通', '照明'), '麻绳(50尺)': ('普通', '攀援'),
         '口粮(1天)': ('普通', '补给'), '铁蒺藜': ('普通', '阻滞'), '盗贼工具': ('普通', '开锁')}
_LIST = re.compile(r'(?:商店|价目表|商品|商品列表|价格|价格表|杂货铺|补给|shop|catalog|price|prices|store)', re.I)
_BUY = re.compile(r'^(?:我要买|我想买|购买|买|buy\b)\s*[:：]?\s*(.*?)$', re.I)
_QUOTE = re.compile(r'^(?:询价|报价|quote\b)\s*[:：]?\s*(\S.*?)$', re.I)
_PRICE = re.compile(r'([1-9][0-9]{0,7})\s*(金币|银币|铜币|金|银|铜)(?:\s*/[^/]+)?')
_UNITS = {'金币': '金', '银币': '银', '铜币': '铜', '金': '金', '银': '银', '铜': '铜'}
_MARKER = re.compile(r'^\[商店:([A-Z0-9]+)-([0-9a-f]{10})\]')


def catalog_data():
    setting = (os.getenv('SHOP_CATALOG_PATH') or '').strip()
    path = Path(setting) if setting else data_dir / 'catalog.json'
    if not path.exists() and not setting:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(DEFAULT_CATALOG, ensure_ascii=False, indent=2), encoding='utf-8')
    loaded = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(loaded, dict) or not isinstance(loaded.get('items'), list):
        raise ValueError('invalid catalog')
    return loaded


def digest(text, length):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:length]


def shelf(catalog, game_key, day):
    fixed = {}
    for row in catalog['items']:
        if isinstance(row, dict) and str(row.get('name') or '').strip():
            fixed.setdefault(str(row['name']).strip(), row)
    hidden = set(catalog.get('hidden_items') or [])
    fixed = {name: row for name, row in fixed.items() if name not in hidden}
    pool = {}
    rotation_items = catalog.get('rotation_items', ROTATION_POOL)
    if not isinstance(rotation_items, list):
        raise ValueError('rotation_items must be an array')
    for row in rotation_items:
        if isinstance(row, dict) and str(row.get('name') or '').strip():
            name = str(row['name']).strip()
            if name not in fixed and name not in hidden:
                pool.setdefault(name, row)
    count = catalog.get('rotation_count', 3)
    count = max(0, min(count, 8)) if type(count) is int else 3
    chosen = random.Random(f'{game_key}:{day}').sample(sorted(pool), min(count, len(pool))) if game_key else []
    rows = []
    for name, row, rotated in [(k, v, False) for k, v in list(fixed.items())[:40]] + [(n, pool[n], True) for n in chosen]:
        sku = ('R' + day if rotated else 'S') + digest(name, 10).upper()
        grade, tag = _TAGS.get(name, ('普通', '杂货'))
        rows.append({**row, 'name': name, 'sku': sku, 'rotation': rotated,
                     'display': f"[{row.get('grade') or grade}] {name} · {row.get('tag') or tag}"})
    return rows


def find_item(rows, query):
    needle = query.casefold().strip()
    exact = [row for row in rows if needle in {row['sku'].casefold(), row['name'].casefold()}]
    if exact:
        return exact[0] if len(exact) == 1 else None
    found = [row for row in rows if isinstance(row.get('aliases'), list) and any(
        isinstance(alias, str) and alias.strip().casefold() == needle for alias in row['aliases'])]
    return found[0] if len(found) == 1 else None


def _api(method, path, actor, body=None, *, timeout=4):
    base = os.environ.get('TRPG_API_BASE') or ''
    token = os.environ.get('TRPG_BOT_TOKEN') or ''
    if not base or not token or not actor:
        raise OSError('shop API unavailable')
    headers = {'X-Bot-Token': token, 'X-Bot-Actor': actor, 'Accept': 'application/json'}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(base.rstrip('/') + path, method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if 400 <= exc.code < 500:
            return {'ok': False, 'rejected': True}
        raise


def group_binding(payload):
    """Use the QQ adapter's actual session mapping, never price or identity from chat."""
    if payload.get('scope') != 'group':
        return '', ''
    caller = payload.get('_caller') or {}
    if caller.get('plugin_id') != 'qq-napcat' or caller.get('managed') is not True:
        return '', ''
    group, qq = str(payload.get('stream_id') or ''), str(payload.get('user_id') or '')
    path = data_dir.parents[1] / 'qq-napcat' / 'runtime' / 'sessions.json'
    try:
        sessions = json.loads(path.read_text(encoding='utf-8'))
        game = str((sessions.get('groups', {}).get(group) or {}).get('game_key') or '')
        player = sessions.get('players', {}).get(f'{group}:{qq}') or {}
        actor = str(player.get('user_id') or '')
        if game == payload.get('game_key'):
            return game, actor if player.get('game_key') == game and actor == payload.get('actor') else ''
    except (OSError, ValueError, AttributeError):
        pass
    return '', ''


def room_detail(game, actor):
    path = '/api/games/' + urllib.parse.quote(game, safe='')
    result = _api('GET', path, actor)
    if (result.get('game_key') != game or not result.get('run_id') or
            (result.get('viewer') or {}).get('uid') != actor or
            not all(isinstance(result.get(k), list) for k in ('economy_proposals', 'economy_transactions'))):
        raise OSError('no authoritative ledger')
    return path, result


def ledger_rows(detail):
    for row in detail['economy_proposals']:
        match = _MARKER.match(str(row.get('reason') or ''))
        if match and row.get('status') == 'pending' and row.get('kind') == 'purchase' and row.get('source') == 'player_self':
            yield match[1], row, True
    for row in detail['economy_transactions']:
        match = _MARKER.match(str(row.get('reason') or ''))
        if match and row.get('status') == 'committed' and row.get('kind') == 'purchase' and row.get('settlement_stage') == 'final':
            yield match[1], row, False


def available(item, ledger):
    stock = item.get('stock')
    if type(stock) is not int or stock < 0:
        return None
    return max(0, stock - sum(sku == item['sku'] for sku, _, _ in ledger))


def amount_in_ledger(price, rule):
    match = _PRICE.fullmatch(str(price or '').strip())
    if not match:
        return None
    spec = rule.get('currency_system') or {}
    units = spec.get('units') or []
    # Explicit rates are integer base-unit multipliers. Never round a fraction.
    unit_map = {_UNITS.get(str(unit.get('name'))): unit.get('rate') for unit in units
                if isinstance(unit, dict) and _UNITS.get(str(unit.get('name')))}
    rate = unit_map.get(_UNITS[match[2]])
    if type(rate) is not int or rate < 1:
        return None
    return int(match[1]) * rate


@contextmanager
def _uncertain_orders():
    data_dir.mkdir(parents=True, exist_ok=True)
    store = sqlite3.connect(data_dir / 'orders.sqlite3', timeout=3)
    try:
        with store:
            store.execute('CREATE TABLE IF NOT EXISTS uncertain (run TEXT, sku TEXT, marker TEXT, PRIMARY KEY (run, sku))')
            yield store
    finally:
        store.close()


def order(game, actor, item):
    path, detail = room_detail(game, actor)
    run, sku = str(detail['run_id']), item['sku']
    ledger = list(ledger_rows(detail))
    for seen, row, pending in ledger:
        if seen == sku and pending and row.get('payer_uid') == actor:
            return '你已有该商品的待付款账单。群里发「@我 /支付」查看，不重复开单。'
    count = available(item, ledger)
    if count is None:
        return '该商品没有可核验的库存设置，暂不支持自动下单。'
    if count == 0:
        return '该商品已售罄或已被待付款账单预留。'
    if item.get('quote_only'):
        return '该商品仅报价，未开单。请联系 GM 交付。'
    if item.get('item_ref') or item.get('requires_rule_item') or (item['name'] == '治疗药水' and detail.get('rule_id') == 'dnd2024_srd'):
        return '该商品需要 D&D 规则物品身份；目前的开单接口只接受物品名称。未开单，请 GM 在规则物品栏处理。'
    chars = _api('GET', path + '/characters', actor)
    amount = amount_in_ledger(item.get('price'), chars.get('rule_meta') or {})
    if not amount:
        return '该标价无法精确换算为本团账本整数金额，未开单。请 GM 手动处理。'
    marker = f'[{sku}-{digest(run + chr(0) + actor + chr(0) + sku, 10)}]'
    reason = '[商店:' + marker[1:] + ' ' + item['name']
    # The payment API lacks idempotency keys. Persist uncertainty before POST, and
    # never blindly resend when the server may already have received the request.
    with _uncertain_orders() as db:
        prior = db.execute('SELECT marker FROM uncertain WHERE run=? AND sku=?', (run, sku)).fetchone()
        if prior:
            if any(str(row.get('reason') or '') == prior[0] for _, row, _ in ledger):
                db.execute('DELETE FROM uncertain WHERE run=? AND sku=?', (run, sku))
            else:
                return '该商品有一笔状态未核实的请求，已暂停自动开单；请 GM 先检查账单。'
        try:
            db.execute('INSERT INTO uncertain VALUES (?, ?, ?)', (run, sku, reason))
        except sqlite3.IntegrityError:
            return '该商品正在开单，请先查看「/支付」。'
    try:
        result = _api('POST', path + '/payments', actor, {'payer_uid': actor, 'recipient_uid': actor,
                      'amount': amount, 'reason': reason, 'source': 'player_self', 'items': [item['name']]})
    except (OSError, ValueError):
        return '暂未确认开单结果。请先用「@我 /支付」检查，不要重复提交。'
    proposal = result.get('proposal') or {}
    if result.get('ok') and proposal.get('id') and proposal.get('reason') == reason:
        with _uncertain_orders() as db:
            db.execute('DELETE FROM uncertain WHERE run=? AND sku=?', (run, sku))
        return f"已为「{item['name']}」创建待付款账单（{str(item['price']).split('/')[0]}）。群里发「@我 /支付」查看，再按提示确认。未确认不扣款、不发货。"
    if result.get('rejected'):
        with _uncertain_orders() as db:
            db.execute('DELETE FROM uncertain WHERE run=? AND sku=?', (run, sku))
        return '本团未批准开单，未扣款；请检查房间模式或联系 GM。'
    return '暂未确认开单结果。请先用「@我 /支付」检查，不要重复提交。'


def _font(size):
    from PIL import ImageFont
    for candidate in (Path(os.getenv('WINDIR', 'C:/Windows')) / 'Fonts/msyh.ttc',
                      Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')):
        if candidate.is_file():
            return ImageFont.truetype(str(candidate), size)
    raise OSError('CJK font unavailable')


def render_shelf(title, subtitle, items, ledger, footer, page):
    from PIL import Image, ImageDraw
    width, top, step = 820, 146, 108
    height = top + step * len(items) + 65
    image = Image.new('RGB', (width, height), '#10241f')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((14, 14, width - 14, height - 14), 20, outline='#a88d52', width=2)
    header, regular, small = _font(36), _font(24), _font(17)

    def fit(text, font, maximum):
        text = str(text).replace('\n', ' ')
        out = text
        while out and draw.textlength(out, font=font) > maximum:
            out = out[:-1]
        if out == text:
            return out
        while out and draw.textlength(out + '…', font=font) > maximum:
            out = out[:-1]
        return out + '…'

    draw.text((42, 34), fit(title, header, 720), '#f9ebc7', font=header)
    draw.text((44, 91), fit(subtitle, small, 720), '#e3c58b', font=small)
    for index, item in enumerate(items):
        y = top + index * step
        draw.rounded_rectangle((34, y, width - 34, y + 94), 12, fill='#203a31')
        draw.text((53, y + 10), fit(item['display'], regular, 488), '#fcf1d4', font=regular)
        draw.text((53, y + 50), fit(f"{item['sku']}  ｜  {item.get('note') or ' '}", small, 500), '#c5d6c4', font=small)
        available_stock = available(item, ledger) if ledger is not None else None
        stock = f'可售 {available_stock}' if available_stock is not None else f"标配 {item['stock']}" if type(item.get('stock')) is int else '库存待核验'
        price = fit(item.get('price') or '询价', regular, 170)
        draw.text((width - 54, y + 10), price, '#ffe19b', font=regular, anchor='ra')
        draw.text((width - 54, y + 52), ('轮换 · ' if item['rotation'] else '') + stock,
                  '#c5d6c4', font=small, anchor='ra')
    draw.text((43, height - 47), fit(footer, small, 730), '#e3c58b', font=small)
    cache = data_dir / 'shelves'
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"shelf_{digest(repr((title, subtitle, items, ledger, footer, page)), 20)}.png"
    image.save(path, 'PNG')
    for old in sorted(cache.glob('shelf_*.png'), key=lambda p: p.stat().st_mtime, reverse=True)[48:]:
        old.unlink(missing_ok=True)
    return path


def item_line(item, ledger):
    remaining = available(item, ledger) if ledger is not None else None
    stock = f'可售 {remaining}' if remaining is not None else f"标配 {item['stock']}" if type(item.get('stock')) is int else '库存待核验'
    return f"{item['sku']}  {item['display']} ｜ {item.get('price') or '询价'} ｜ {stock}" + (f" ｜ {item['note']}" if item.get('note') else '')


def reply(text):
    return {'handled': True, 'outputs': [{'type': 'text', 'text': text}]}


@runtime.extension(name='dm-shop', title='GM 私聊商城', description='按团管理货架；显式咨询才查三宝书并调用模型。',
                   stages=['before_message'], kinds=['command'], platforms=['qq'], priority=61, timeout_sec=100)
def dm_shop_command(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    raw = str(payload.get('text') or '').strip().lstrip('/／').strip()
    match = dm_shop.COMMAND.fullmatch(raw)
    choice = int(raw) if dm_shop.CHOICE.fullmatch(raw) and dm_shop.has_pending(payload) else None
    if not match and choice is None:
        return {'handled': False}
    try:
        base = catalog_data()
        base = {**base, 'shop_name': (os.getenv('SHOP_NAME') or '').strip() or base.get('shop_name')}
        text = dm_shop.handle(match, payload, data_dir, base, ROTATION_POOL, _api, choice=choice)
    except (OSError, ValueError, TypeError, AttributeError):
        text = '商城目录暂不可用；未执行命令。'
    if text.startswith('商城建议 · '):
        # This direct extension output bypasses the standard render hook.
        # Render advice as a native card; keep its text usable if image delivery fails.
        title, _, body = text.partition('\n')
        clean = re.sub(r'!?(\[[^\]\n]+\])\([^\n)]*\)', r'\1', body)
        clean = re.sub(r'^[ \t]*(?:#{1,6}|>)\s+', '', clean, flags=re.M)
        clean = clean.replace('**', '').replace('__', '').replace('`', '')
        return {'handled': True, 'outputs': [{'type': 'card', 'title': '商城建议',
                'subtitle': title.partition(' · ')[2], 'lines': clean.splitlines(),
                'fallback_text': title + '\n' + clean}]}
    return reply(text)


@runtime.extension(name='shop-catalog', title='轮换杂货铺', description='本地货架、报价及待付款订单；0 模型调用。',
                   stages=['before_message'], kinds=['command'], platforms=['qq'], priority=60, timeout_sec=18)
def shop_catalog(_stage: str, payload: dict[str, Any]) -> dict[str, Any]:
    raw = re.sub(r'^(?:@\S+\s+)+', '', str(payload.get('text') or '').strip()).lstrip('/／').strip()
    buy, quote = _BUY.fullmatch(raw), _QUOTE.fullmatch(raw)
    listing = bool(_LIST.fullmatch(raw))
    if not (buy or quote or listing):
        return {'handled': False}
    try:
        catalog = catalog_data()
        game, actor = group_binding(payload)
        if game:
            catalog = dm_shop.overlay(catalog, dm_shop.load(data_dir, game), ROTATION_POOL)
        day = datetime.now(TZ).strftime('%y%m%d')
        rows = shelf(catalog, game, day)
    except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error):
        return reply('商城目录暂不可用，未创建账单。请 GM 检查配置。')
    if not listing:
        query = (buy or quote)[1].strip()
        if not query:
            return reply('请先发「@我 /商店」，再发「@我 /买 商品编号」或「@我 /询价 商品编号」。每次购买一件。')
        item = find_item(rows, query)
        if not item:
            return reply('未找到唯一在售商品，或轮换编号已过期。请发「@我 /商店」查看当前货架。')
        if quote:
            try:
                ledger = list(ledger_rows(room_detail(game, actor)[1])) if game and actor else None
            except (OSError, ValueError):
                ledger = None
            return reply(item_line(item, ledger))
        if not game or not actor:
            return reply(item_line(item, None) + '\n未开单。请在已绑定的跑团群中，用已认领角色的 QQ 账号下单。')
        try:
            return reply(order(game, actor, item))
        except (OSError, ValueError, sqlite3.Error):
            return reply('商城暂无法核对账本，请先用「@我 /支付」查看已有账单。')
    try:
        ledger = list(ledger_rows(room_detail(game, actor)[1])) if game and actor else None
    except (OSError, ValueError):
        ledger = None
    title = (os.getenv('SHOP_NAME') or '').strip() or str(catalog.get('shop_name') or '杂货铺')
    location = f"{catalog['location']} · " if catalog.get('location') else ''
    subtitle = f"{location}{catalog.get('owner') or '杂货铺'}  /  " + (f'{day[:2]}/{day[2:4]}/{day[4:]} · 北京时间每日 00:00 换档' if game else '常驻商品预览 · 群内查看轮换')
    footer = '群内 /买 编号 · /询价 编号 · /支付  ｜  每单一件' if ledger is not None else '标配非实时库存 · 已认领角色可在团群查询可售库存'
    outputs = []
    if not rows:
        return reply('当前没有在售商品。')
    for offset in range(0, min(len(rows), 48), 8):
        items = rows[offset:offset+8]
        fallback = '\n'.join([title, subtitle, *(item_line(item, ledger) for item in items), footer])
        try:
            image = render_shelf(title, subtitle, items, ledger, footer, offset // 8)
            outputs.append({'type': 'image', 'path': image.relative_to(data_dir).as_posix(), 'alt': title, 'fallback_text': fallback})
        except (OSError, ValueError):
            outputs.append({'type': 'text', 'text': fallback})
    return {'handled': True, 'outputs': outputs}


if __name__ == '__main__':
    runtime.run()
