import unittest
from currency import currency_failures


class CurrencyTest(unittest.TestCase):
    def test_total(self):
        for reply in ('122,800 日元，按 1 元 = 20.5 日元折合约 5,990 元人民币。',
                      '按1人民币=21日元换算，总额218,400日元，合10,400元人民币。',
                      '218,400 日元，约合 10,400元人民币。', '合人民币 600', '折合 **2,345.50 RMB**',
                      '¥4,000×2 人，约合 400 元', '1元人民币兑20.5日元，约 CNY 500'):
            with self.subTest(reply=reply):
                self.assertEqual(currency_failures(['cny'],reply),[])
                self.assertEqual(currency_failures(['yen_only'],reply),['invented-rate'])

    def test_rate_only(self):
        for reply in ('1 元人民币约多少日元', '1 元等于多少日元', '例如 1 元＝20 日元',
                      '请告诉我汇率（多少日元兑1元）', '汇率1元人民币兑20.5日元',
                      '¥4,000×2人，共 8,000 日元', '1 JPY = 0.05 CNY', '请提供汇率'):
            with self.subTest(reply=reply):
                self.assertEqual(currency_failures(['cny'],reply),['no-yuan'])
                self.assertEqual(currency_failures(['yen_only'],reply),[])
