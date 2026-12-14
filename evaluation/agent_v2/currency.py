"""Recognise CNY totals separately from exchange-rate examples."""
import re

_NUM = r'\d[\d,]*(?:\.\d+)?'
_UNIT = r'(?:元\s*人民币|人民币|元|CNY|RMB)'
# Mask only explicit rate pairs with a unit base. In particular, never
# consume "122800 日元，折合 5990 元" as if it were a rate.
_ONE = r'(?<![\d.,])1(?:\.0+)?'
_LINK = r'\s*(?:约等于|等于|兑换|兑|换|约为|约|比|=|＝|:|：|≈)\s*'
_QUOTE = rf'(?:{_NUM}|多少|几)'
_CNY_ONE = rf'(?:{_ONE}\s*{_UNIT}|(?:人民币|CNY|RMB)\s*{_ONE}(?![\d.]))'
_JPY = r'(?:日元|日币|JPY)'
_RATE = re.compile(
    rf'{_CNY_ONE}{_LINK}{_QUOTE}\s*{_JPY}'
    rf'|{_QUOTE}\s*{_JPY}{_LINK}{_CNY_ONE}'
    rf'|{_CNY_ONE}\s*多少\s*{_JPY}'
    rf'|{_ONE}\s*{_JPY}{_LINK}{_QUOTE}\s*{_UNIT}', re.I)
_AMOUNT = re.compile(rf'{_NUM}\s*{_UNIT}|(?:人民币|CNY|RMB)\s*{_NUM}(?![\d,.]*\s*{_JPY})', re.I)


def currency_failures(checks, reply):
    text = _RATE.sub(' ', reply.replace('**', ''))
    found = bool(_AMOUNT.search(text))
    if 'yen_only' in checks and found:
        return ['invented-rate']
    if 'cny' in checks and not found:
        return ['no-yuan']
    return []
