"""Deterministic shop regression: no live bills or QQ messages."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT)]
from PIL import Image
import main as shop

GAME = 'web|test|bot'
BUYER = 'buyer'
GOLD = {'currency_system': {'units': [{'name': '金币', 'rate': 1}]}}


class ShopTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.data = self.root / 'shop-catalog/runtime'
        self.data.mkdir(parents=True)
        self.addCleanup(patch.stopall)
        patch.object(shop, 'data_dir', self.data).start()
        self.item = shop.find_item(shop.shelf(shop.DEFAULT_CATALOG, GAME, '261228'), '火把')
        self.detail = {'game_key': GAME, 'run_id': 'run-1', 'viewer': {'uid': BUYER}, 'economy_proposals': [], 'economy_transactions': []}

    def test_shelf_stable_and_png(self):
        rows = shop.shelf(shop.DEFAULT_CATALOG, GAME, '261228')
        self.assertEqual(rows, shop.shelf(shop.DEFAULT_CATALOG, GAME, '261228'))
        self.assertEqual(sum(r['rotation'] for r in rows), 3)
        newer = shop.shelf(shop.DEFAULT_CATALOG, GAME, '261229')
        self.assertEqual(rows[:6], newer[:6])
        self.assertIsNone(shop.find_item(newer, rows[-1]['sku']))
        with patch.object(shop, '_api', side_effect=AssertionError('private listing uses no API')):
            result = shop.shop_catalog('before_message', {'scope': 'private', 'text': '商店'})
            self.assertEqual(result['outputs'][0]['type'], 'image')
        with Image.open(self.data / result['outputs'][0]['path']) as img:
            self.assertEqual(img.format, 'PNG')
            self.assertEqual(img.width, 820)
        self.assertFalse(shop.shop_catalog('before_message', {'text': '走进商店'})['handled'])

    def test_trusted_current_game_binding(self):
        path = self.root / 'qq-napcat/runtime/sessions.json'
        path.parent.mkdir(parents=True)
        state = {'groups': {'g': {'game_key': GAME}}, 'players': {'g:u': {'game_key': GAME, 'user_id': BUYER}}}
        path.write_text(json.dumps(state), encoding='utf-8')
        payload = {'scope': 'group', 'stream_id': 'g', 'user_id': 'u', 'actor': BUYER, 'game_key': GAME,
                   '_caller': {'plugin_id': 'qq-napcat', 'managed': True}}
        self.assertEqual(shop.group_binding(payload), (GAME, BUYER))
        self.assertEqual(shop.group_binding({**payload, 'actor': 'somebody'}), (GAME, ''))
        self.assertEqual(shop.group_binding({**payload, '_caller': {'plugin_id': 'external'}}), ('', ''))
        state['players']['g:u']['game_key'] = 'old'
        path.write_text(json.dumps(state), encoding='utf-8')
        self.assertEqual(shop.group_binding(payload), (GAME, ''))

    def test_create_reuse_settle_and_restore_stock(self):
        made = []
        def api(method, path, actor, body=None):
            self.assertEqual(actor, BUYER)
            if method == 'GET':
                return {'rule_meta': GOLD} if path.endswith('/characters') else self.detail
            self.assertTrue(path.endswith('/payments'))
            self.assertEqual((body['payer_uid'], body['recipient_uid'], body['source'], body['amount'], body['items']),
                             (BUYER, BUYER, 'player_self', 1, ['火把']))
            proposal = {**body, 'kind': 'purchase', 'status': 'pending', 'id': 'eco_test'}
            self.detail['economy_proposals'].append(proposal)
            made.append(proposal)
            return {'ok': True, 'proposal': proposal}
        item = {**self.item, 'stock': 1}
        with patch.object(shop, '_api', side_effect=api):
            self.assertIn('创建待付款', shop.order(GAME, BUYER, item))
            self.assertIn('不重复开单', shop.order(GAME, BUYER, item))
            self.assertEqual(len(made), 1)
            self.detail['economy_proposals'].clear()
            self.detail['economy_transactions'] = [{**made[0], 'status': 'committed', 'settlement_stage': 'final'}]
            self.assertIn('售罄', shop.order(GAME, BUYER, item))
            self.detail['economy_transactions'][0]['status'] = 'reversed'
            self.assertIn('创建待付款', shop.order(GAME, BUYER, item))
            self.assertEqual(len(made), 2)

    def test_fractional_unit_and_missing_item_identity(self):
        called = []
        def api(method, path, actor):
            called.append(method)
            return {'rule_meta': GOLD} if path.endswith('/characters') else self.detail
        with patch.object(shop, '_api', side_effect=api):
            self.assertIn('无法精确换算', shop.order(GAME, BUYER, {**self.item, 'price': '5银/份'}))
            self.detail['rule_id'] = 'dnd2024_srd'
            self.assertIn('规则物品身份', shop.order(GAME, BUYER, {**self.item, 'name': '治疗药水'}))
        self.assertEqual(set(called), {'GET'})
        self.assertEqual(shop.amount_in_ledger('5银/份', {'currency_system': {'units': [{'name': '银币', 'rate': 10}]}}), 50)

    def _dm_setup(self):
        path = self.root / 'qq-napcat/runtime/sessions.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'groups': {
            '100': {'gm_platform_id': '9', 'gm_uid': 'dm', 'game_key': GAME},
            '200': {'gm_platform_id': '9', 'gm_uid': 'dm2', 'game_key': 'second'},
        }}), encoding='utf-8')
        return {'scope': 'private', 'user_id': '9', 'stream_id': '9',
                '_caller': {'plugin_id': 'qq-napcat', 'managed': True}}

    def _dm(self, payload, text):
        output = shop.dm_shop_command('before_message', {**payload, 'text': text})['outputs'][0]
        return output.get('text') or output['fallback_text']

    def test_dm_authorization_and_group_isolation(self):
        payload = self._dm_setup()
        command = '商城管理 群=100 上架 防水布｜3金/张｜5｜防潮'
        with patch.object(shop, '_api') as api:
            for unsafe, denial in [({**payload, 'scope': 'group'}, '仅'), ({**payload, '_caller': {}}, '仅'),
                                   ({**payload, 'user_id': '8', 'stream_id': '8'}, '没有找到')]:
                self.assertIn(denial, self._dm(unsafe, command))
            api.assert_not_called()
            api.return_value = {'ok': True, 'state': 'bound', 'group_id': '200'}
            self.assertIn('无法确认', self._dm(payload, command))
            self.assertFalse((self.data / 'dm-shop.sqlite3').exists())
            api.return_value['group_id'] = '100'
            self.assertIn('已更新', self._dm(payload, command))
            self.assertIn('已更新', self._dm(payload, '商城管理 群=100 店址 港区'))
            self.assertIn('已更新', self._dm(payload, '商城管理 群=100 调价 火把｜2金/支'))
            self.assertIn('已更新', self._dm(payload, '商城管理 群=100 下架 口粮(1天)'))
            self.assertIn('价格应为', self._dm(payload, '商城管理 群=100 调价 火把｜-3金'))
            with patch.object(shop, 'group_binding', return_value=(GAME, '')):
                out = shop.shop_catalog('before_message', {'scope': 'group', 'text': '询价 火把'})
                self.assertIn('2金/支', out['outputs'][0]['text'])
                self.assertIn(self.item['sku'], out['outputs'][0]['text'])
                out = shop.shop_catalog('before_message', {'scope': 'group', 'text': '询价 口粮'})
                self.assertIn('未找到', out['outputs'][0]['text'])
            self.assertTrue(shop.dm_shop.load(self.data, GAME)['items']['防水布']['quote_only'])
            self.assertEqual(shop.dm_shop.load(self.data, 'second'), {})
            self.assertEqual(shop.catalog_data(), shop.DEFAULT_CATALOG)
            self.assertTrue(all(call.args[0] == 'GET' for call in api.call_args_list))

    def test_numbered_dm_menu_applies_only_once_to_selected_group(self):
        payload = self._dm_setup()
        def api(method, path, actor):
            if path.endswith('/bot-binding'):
                return {'ok': True, 'state': 'bound', 'group_id': '100' if actor == 'dm' else '200'}
            return {'world_name': '晨星团' if actor == 'dm' else '灯塔团'}
        with patch.object(shop, '_api', side_effect=api):
            menu = self._dm(payload, '商城管理 店址 港区')
            self.assertIn('1. 晨星团', menu)
            self.assertIn('2. 灯塔团', menu)
            self.assertFalse((self.data / 'dm-shop.sqlite3').exists())
            self.assertIn('2. 灯塔团', self._dm(payload, '9'))
            for event in ({**payload, 'user_id': '8', 'stream_id': '8'}, {**payload, 'scope': 'group'}):
                self.assertFalse(shop.dm_shop_command('before_message', {**event, 'text': '2'})['handled'])
            self.assertIn('已更新', self._dm(payload, '2'))
            self.assertFalse(shop.dm_shop_command('before_message', {**payload, 'text': '2'})['handled'])
            self.assertEqual(shop.dm_shop.load(self.data, GAME), {})
            self.assertEqual(shop.dm_shop.load(self.data, 'second')['location'], '港区')
            self._dm(payload, '商城管理 店址 东门')
            with patch.object(shop.dm_shop, 'gm_candidates', return_value=[]):
                self.assertIn('绑定已变化', self._dm(payload, '2'))
            self.assertEqual(shop.dm_shop.load(self.data, 'second')['location'], '港区')

    def test_advice_queries_rules_first_and_never_writes(self):
        payload = self._dm_setup()
        seen = []
        pid = 'dnd-' + 'a' * 24
        def rules(data_dir, edition, terms):
            seen.append('rules')
            self.assertEqual(edition, '2024')
            self.assertIn(('聚落', 'dmg'), terms)
            self.assertIn(('火把', 'all'), terms)
            self.assertIn(('冒险装备', 'phb'), terms)
            return [{'page_id': pid, 'part': 1, 'title': '聚落', 'source': '测试出处', 'excerpt': '资料'}]
        def api(method, path, actor, body=None, **kwargs):
            if method == 'GET':
                return {'ok': True, 'state': 'bound', 'group_id': '100'}
            seen.append('model')
            self.assertEqual(path, '/api/generate-text')
            self.assertIn(pid, body['prompt'])
            return {'ok': True, 'text': '建议店面靠近码头。'}
        command = '商城建议 火把卖多少钱，店开在东码头合适吗？'
        with patch.object(shop, '_api', side_effect=api), patch.object(shop.dm_shop, 'rules_evidence', side_effect=rules):
            self.assertIn('回复序号', self._dm(payload, command))
            result = self._dm(payload, '1')
            self.assertIn(pid, result)
            self.assertIn('未修改货架', result)
        self.assertEqual(seen, ['rules', 'model'])
        with patch.object(shop, '_api', side_effect=api), patch.object(shop.dm_shop, 'rules_evidence', return_value=[]):
            self.assertIn('未调用模型', self._dm(payload, '商城建议 群=100 火把卖多少钱？'))
        self.assertEqual(seen, ['rules', 'model'])
        self.assertFalse((self.data / 'dm-shop.sqlite3').exists())

    def test_transport_timeout_never_reposts(self):
        requests = []
        def api(method, path, actor, body=None):
            if method == 'POST':
                requests.append(body)
                raise TimeoutError
            return {'rule_meta': GOLD} if path.endswith('/characters') else self.detail
        with patch.object(shop, '_api', side_effect=api):
            self.assertIn('暂未确认', shop.order(GAME, BUYER, self.item))
            self.assertIn('暂停自动开单', shop.order(GAME, BUYER, self.item))
        self.assertEqual(len(requests), 1)


if __name__ == '__main__':
    unittest.main()
