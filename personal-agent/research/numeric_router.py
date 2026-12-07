"""Deterministic, narrow benchmark router; never authorizes side effects."""
import re
PATTERN = re.compile(r'(큰 수 선택|작은 수 선택|짝수 선택): A=(-?[0-9]{1,9}), B=(-?[0-9]{1,9})')

def numeric_answer(question):
    if not isinstance(question, str): return None
    m = PATTERN.fullmatch(question.strip())
    if not m: return None
    kind, a, b = m.group(1), int(m.group(2)), int(m.group(3))
    if kind == '짝수 선택':
        if a % 2 == b % 2: return None
        return 'A' if a % 2 == 0 else 'B'
    if a == b: return None
    return 'A' if ((a > b) if kind == '큰 수 선택' else (a < b)) else 'B'
