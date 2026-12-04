"""Eval case set v2: 중1~고3 전 범위 49건. 모든 oracle은 sympy로 계산 후 문법 문자열로 변환, 재파싱 왕복 assert."""
import itertools
import json
import os
import re

import sympy as sp
from sympy import FiniteSet, Interval, S, Symbol, oo, pi, sqrt
from sympy import Rational as Q

x = Symbol("x", real=True)

# ---------- oracle 변환 / 파싱 ----------
class P(sp.printing.str.StrPrinter):
    def _print_log(self, e):
        return f"ln({self._print(e.args[0])})"
def to_str(v):
    s = P().doprint(v).replace("**", "^").replace(" ", "")
    s = re.sub(r"\bI\b", "i", s); s = re.sub(r"\bE\b", "e", s)
    return s

def _log(a, b=10): return sp.log(a, b)
LD = {"sqrt": sp.sqrt, "root": sp.root, "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "ln": sp.log,
      "log": _log, "exp": sp.exp, "abs": sp.Abs, "factorial": sp.factorial, "C": sp.binomial,
      "P": lambda n, k: sp.factorial(n)/sp.factorial(n-k), "H": lambda n, k: sp.binomial(n+k-1, k),
      "pi": sp.pi, "e": sp.E, "i": sp.I, "oo": sp.oo, "x": x}
def parse_expr(s):
    return sp.parse_expr(s.replace("^", "**"), local_dict=LD, evaluate=True)

def value_oracle(v):
    s = to_str(v); assert sp.simplify(parse_expr(s) - v) == 0, (s, v); return s
def point_oracle(*vs):
    s = "(" + ", ".join(to_str(v) for v in vs) + ")"
    back = parse_expr(s); assert all(sp.simplify(a-b) == 0 for a, b in zip(back, vs)), s; return s

def _key(v): c = complex(sp.N(v)); return (c.real, c.imag)
def set_to_str(st):
    parts = []
    def one(s):
        if isinstance(s, sp.FiniteSet):
            for v in sorted(s, key=_key): parts.append("x=" + to_str(v))
        elif isinstance(s, sp.Interval):
            a, b = s.start, s.end
            lo = "<" if s.left_open else "<="; hi = "<" if s.right_open else "<="
            if a == -oo: parts.append(f"x{hi}{to_str(b)}")
            elif b == oo: parts.append(f"x{'>' if s.left_open else '>='}{to_str(a)}")
            else: parts.append(f"{to_str(a)}{lo}x{hi}{to_str(b)}")
        elif isinstance(s, sp.Union):
            for a in sorted(s.args, key=lambda t: _key(t.start) if isinstance(t, sp.Interval) else _key(min(t))): one(a)
        else: raise ValueError(s)  # noqa: TRY004 - callers expect ValueError for unhandled set types
    one(st); return " or ".join(parts)
def parse_solutions(s):
    out = S.EmptySet
    for seg in s.split(" or "):
        if re.fullmatch(r"x=[^<>=!]+", seg):
            out = out | FiniteSet(parse_expr(seg[2:])); continue
        t = re.split(r"(<=|>=|!=|<|>|=)", seg); ops = t[1::2]; vals = t[0::2]
        rels = []
        for k, op in enumerate(ops):
            a, b = parse_expr(vals[k]), parse_expr(vals[k+1])
            rels.append({"<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge, "!=": sp.Ne, "=": sp.Eq}[op](a, b, evaluate=False))
        out = out | sp.And(*rels).as_set()
    return out
def solutions_oracle(st):
    s = set_to_str(st); back = parse_solutions(s)
    assert back.symmetric_difference(st) == S.EmptySet, (s, st); return s

# ---------- 케이스 ----------
C = []
def add(id, level, subject, unit, text, kind, oracle):
    C.append({"id": id, "level": level, "subject": subject, "unit": unit, "text": text, "kind": kind, "oracle": oracle})

# 중학
a, b = sp.symbols("a b")
sol = sp.solve([a + b - 7, a - b - 1], [a, b])
add("mid-E1", "E", "중학", "연립방정식", "연립방정식 x + y = 7, x - y = 1 을 풀어 순서쌍 (x, y)를 구하시오.", "point", point_oracle(sol[a], sol[b]))
m_ = (7-3)/Q(3-1); k_ = 3 - m_*1
add("mid-E2", "E", "중학", "일차함수", "두 점 (1, 3), (3, 7)을 지나는 일차함수의 그래프의 y절편을 구하시오.", "value", value_oracle(S(k_)))
cnt = sum(1 for d1, d2 in itertools.product(range(1, 7), repeat=2) if d1 + d2 >= 7)
add("mid-M1", "M", "중학", "확률", "서로 다른 두 개의 주사위를 동시에 던질 때, 나온 눈의 수의 합이 7 이상일 확률을 구하시오.", "value", value_oracle(Q(cnt, 36)))
ac = sqrt(13**2 - 5**2)
add("mid-M2", "M", "중학", "삼각비", "∠C = 90°인 직각삼각형 ABC에서 AB = 13 cm, BC = 5 cm일 때, tan A의 값을 구하시오.", "value", value_oracle(S(5)/ac))
r = 13; d1 = sqrt(r**2 - 12**2); d2 = sqrt(r**2 - 5**2)
add("mid-H1", "H", "중학", "원의 성질", "반지름의 길이가 13 cm인 원 O에 평행한 두 현 AB, CD가 있다. AB = 24 cm, CD = 10 cm이고 두 현이 원의 중심 O에 대하여 같은 쪽에 있을 때, 두 현 사이의 거리는 몇 cm인가?", "value", value_oracle(sp.Abs(d1 - d2)))
X1 = sp.solve([2*x + 1 - (-x + 7)], x)[0] if False else None
xx = Symbol("xx"); xi = sp.solve(2*xx + 1 + xx - 7, xx)[0]; yi = 2*xi + 1
xa = sp.solve(2*xx + 1, xx)[0]; xb = sp.solve(-xx + 7, xx)[0]
add("mid-H2", "H", "중학", "일차함수", "두 일차함수 y = 2x + 1, y = -x + 7의 그래프와 x축으로 둘러싸인 삼각형의 넓이를 구하시오.", "value", value_oracle(Q(1, 2)*abs(xb - xa)*yi))

# 공통수학
t = Symbol("t")
rem = (t**3 - 2*t**2 + 3*t - 5).subs(t, 2)
add("com-E1", "E", "공통수학", "나머지정리", "다항식 P(x) = x³ - 2x² + 3x - 5를 x - 2로 나눈 나머지를 구하시오.", "value", value_oracle(rem))
ineq = sp.solveset(x**2 - 2*x - 3 > 0, x, S.Reals)
add("com-E2", "E", "공통수학", "이차부등식", "이차부등식 x² - 2x - 3 > 0의 해를 구하시오.", "solutions", solutions_oracle(ineq))
cs = sp.solve(t**2 - 2*t + 5, t)
add("com-M1", "M", "공통수학", "복소수", "이차방정식 x² - 2x + 5 = 0의 해를 복소수 범위에서 구하시오.", "solutions", solutions_oracle(FiniteSet(*cs)))
n_odd = sum(1 for p in itertools.permutations([1,2,3,4,5], 3) if p[2] % 2 == 1)
add("com-M2", "M", "공통수학", "경우의 수", "1, 2, 3, 4, 5의 숫자가 하나씩 적힌 5장의 카드 중에서 서로 다른 3장을 뽑아 일렬로 나열하여 만들 수 있는 세 자리 자연수 중 홀수의 개수를 구하시오.", "value", value_oracle(S(n_odd)))
kk = Symbol("kk"); f = x**2 - 2*x + kk
kv = sp.solve(f.subs(x, 3) - 10, kk)[0]; fk = f.subs(kk, kv)
cand = [fk.subs(x, 0), fk.subs(x, 3), fk.subs(x, 1)]
assert max(cand) == 10
add("com-H1", "H", "공통수학", "이차함수의 최대·최소", "이차함수 f(x) = x² - 2x + k의 정의역이 {x | 0 ≤ x ≤ 3}일 때, f(x)의 최댓값이 10이다. 이때 f(x)의 최솟값을 구하시오. (단, k는 상수)", "value", value_oracle(min(cand)))
ra, rb = sp.symbols("ra rb"); sr = sp.solve([ra + rb - 3, -2*ra + rb + 3], [ra, rb])
add("com-H2", "H", "공통수학", "나머지정리", "다항식 P(x)를 x - 1로 나눈 나머지가 3이고 x + 2로 나눈 나머지가 -3이다. P(x)를 x² + x - 2로 나눈 나머지를 R(x)라 할 때, R(4)의 값을 구하시오.", "value", value_oracle(sr[ra]*4 + sr[rb]))

# 수학I
add("m1-E1", "E", "수학I", "지수·로그", "log₂ 32 - log₂ 4의 값을 구하시오.", "value", value_oracle(sp.simplify(sp.log(32, 2) - sp.log(4, 2))))
n = Symbol("n", integer=True, positive=True)
add("m1-E2", "E", "수학I", "등차수열", "첫째항이 3, 공차가 4인 등차수열의 첫째항부터 제10항까지의 합을 구하시오.", "value", value_oracle(S(sum(3 + 4*j for j in range(10)))))
tr = sp.solveset(2*sp.sin(t) - sqrt(3), t, Interval.Ropen(0, 2*pi))
add("m1-M1", "M", "수학I", "삼각함수", "0 ≤ x < 2π일 때, 방정식 2 sin x = √3의 해를 구하시오.", "solutions", solutions_oracle(tr).replace("x=", "x=") if False else None)
C[-1]["oracle"] = set_to_str(tr); assert parse_solutions(C[-1]["oracle"]).symmetric_difference(tr) == S.EmptySet
ex = sp.solveset(4**x - 5*2**x + 4, x, S.Reals)
add("m1-M2", "M", "수학I", "지수방정식", "방정식 4ˣ - 5·2ˣ + 4 = 0의 모든 실근을 구하시오.", "solutions", solutions_oracle(ex))
sc, ss = sp.symbols("sc ss")
prod_ = (S(1)/2**2 - 1)/2
add("m1-H1", "H", "수학I", "삼각함수", "sin θ + cos θ = 1/2일 때, sin³θ + cos³θ의 값을 구하시오.", "value", value_oracle(Q(1, 2)*(1 - prod_)))
kq = Symbol("kq", integer=True, positive=True)
add("m1-H2", "H", "수학I", "수열의 합", "수열 {aₙ}의 일반항이 aₙ = 1/(n(n+2))일 때, 첫째항부터 제20항까지의 합을 구하시오.", "value", value_oracle(sp.summation(1/(kq*(kq+2)), (kq, 1, 20))))

# 수학II
add("m2-E1", "E", "수학II", "함수의 극한", "극한 lim(x→2) (x² - 4)/(x - 2)의 값을 구하시오.", "value", value_oracle(sp.limit((x**2-4)/(x-2), x, 2)))
add("m2-E2", "E", "수학II", "미분계수", "함수 f(x) = x³ - 3x에 대하여 f'(2)의 값을 구하시오.", "value", value_oracle(sp.diff(x**3 - 3*x, x).subs(x, 2)))
g = x**3 - 6*x**2 + 9*x + 1; crit = sp.solve(sp.diff(g, x), x)
mx = [g.subs(x, c) for c in crit if sp.diff(g, x, 2).subs(x, c) < 0]
add("m2-M1", "M", "수학II", "미분 극값", "함수 f(x) = x³ - 6x² + 9x + 1의 극댓값을 구하시오.", "value", value_oracle(mx[0]))
add("m2-M2", "M", "수학II", "정적분 넓이", "곡선 y = x² - 4x와 x축으로 둘러싸인 부분의 넓이를 구하시오.", "value", value_oracle(abs(sp.integrate(x**2 - 4*x, (x, 0, 4)))))
add("m2-H1", "H", "수학II", "함수의 극한", "극한 lim(x→∞) (√(x² + 3x) - x)의 값을 구하시오.", "value", value_oracle(sp.limit(sqrt(x**2 + 3*x) - x, x, oo)))
h = x**3 - x; tan_ = h.subs(x, 1) + sp.diff(h, x).subs(x, 1)*(x - 1)
dif = sp.expand(h - tan_); rts = sp.solve(dif, x); lo, hi = min(rts), max(rts)
add("m2-H2", "H", "수학II", "접선과 넓이", "곡선 y = x³ - x 위의 점 (1, 0)에서의 접선을 l이라 할 때, 곡선과 접선 l로 둘러싸인 부분의 넓이를 구하시오.", "value", value_oracle(sp.integrate(dif, (x, lo, hi))))

# 미적분
nn = Symbol("nn", positive=True)
add("cal-E1", "E", "미적분", "수열의 극한", "극한 lim(n→∞) (3n² + 2n)/(n² + 1)의 값을 구하시오.", "value", value_oracle(sp.limit((3*nn**2 + 2*nn)/(nn**2 + 1), nn, oo)))
add("cal-E2", "E", "미적분", "로그함수의 미분", "함수 f(x) = ln(x² + 1)에 대하여 f'(1)의 값을 구하시오.", "value", value_oracle(sp.diff(sp.log(x**2 + 1), x).subs(x, 1)))
add("cal-M1", "M", "미적분", "합성함수의 미분", "함수 f(x) = e^x · sin 2x에 대하여 f'(0)의 값을 구하시오.", "value", value_oracle(sp.diff(sp.exp(x)*sp.sin(2*x), x).subs(x, 0)))
add("cal-M2", "M", "미적분", "치환적분", "정적분 ∫₀¹ 2x·e^(x²) dx의 값을 구하시오.", "value", value_oracle(sp.integrate(2*x*sp.exp(x**2), (x, 0, 1))))
add("cal-H1", "H", "미적분", "부분적분", "정적분 ∫₁^e x²·ln x dx의 값을 구하시오.", "value", value_oracle(sp.simplify(sp.integrate(x**2*sp.log(x), (x, 1, sp.E)))))
add("cal-H2", "H", "미적분", "급수", "무한급수 Σ(n=1→∞) [ (1/2)ⁿ + 1/(n(n+2)) ]의 합을 구하시오.", "value", value_oracle(sp.summation((S(1)/2)**kq + 1/(kq*(kq+2)), (kq, 1, oo))))

# 확률과통계
add("ps-E1", "E", "확률과통계", "순열", "5명의 학생 중에서 3명을 뽑아 일렬로 세우는 방법의 수를 구하시오.", "value", value_oracle(sp.ff(5, 3)))
add("ps-E2", "E", "확률과통계", "이항분포", "확률변수 X가 이항분포 B(12, 1/3)을 따를 때, X의 분산 V(X)를 구하시오.", "value", value_oracle(12*Q(1, 3)*Q(2, 3)))
add("ps-M1", "M", "확률과통계", "조합", "남학생 5명, 여학생 4명 중에서 3명의 대표를 뽑을 때, 남학생과 여학생이 모두 포함되도록 뽑는 방법의 수를 구하시오.", "value", value_oracle(sp.binomial(9, 3) - sp.binomial(5, 3) - sp.binomial(4, 3)))
pbb = Q(2, 5)*Q(1, 4); pb = Q(2, 5)
add("ps-M2", "M", "확률과통계", "조건부확률", "흰 공 3개, 검은 공 2개가 들어 있는 주머니에서 공을 한 개씩 두 번 꺼낸다. 꺼낸 공은 다시 넣지 않는다. 두 번째에 꺼낸 공이 검은 공일 때, 첫 번째에 꺼낸 공도 검은 공일 확률을 구하시오.", "value", value_oracle(pbb/pb))
mm = Symbol("mm"); mval = sp.solve(mm - 8 - (20 - mm), mm)[0]
add("ps-H1", "H", "확률과통계", "정규분포", "확률변수 X가 정규분포 N(m, 3²)을 따르고 P(X ≤ 8) = P(X ≥ 20)일 때, 확률변수 2X + 1의 평균 E(2X + 1)의 값을 구하시오.", "value", value_oracle(2*mval + 1))
pa, pbd = Q(60, 100)*Q(2, 100), Q(40, 100)*Q(5, 100)
add("ps-H2", "H", "확률과통계", "조건부확률", "어느 공장에서 A 기계가 전체 제품의 60 %, B 기계가 나머지 40 %를 생산한다. A 기계 제품의 불량률은 2 %, B 기계 제품의 불량률은 5 %이다. 이 공장의 제품 중 임의로 한 개를 택했더니 불량품이었을 때, 그것이 A 기계에서 생산된 제품일 확률을 구하시오.", "value", value_oracle(pa/(pa + pbd)))

# 기하
add("geo-E1", "E", "기하", "포물선", "포물선 y² = 8x의 초점의 좌표를 구하시오.", "point", point_oracle(S(8)/4, S(0)))
add("geo-E2", "E", "기하", "벡터의 내적", "두 벡터 a = (1, 2), b = (3, -1)의 내적 a·b의 값을 구하시오.", "value", value_oracle(sp.Matrix([1, 2]).dot(sp.Matrix([3, -1]))))
cc = sqrt(25 - 9)
add("geo-M1", "M", "기하", "타원", "타원 x²/25 + y²/9 = 1의 두 초점 사이의 거리를 구하시오.", "value", value_oracle(2*cc))
A = sp.Matrix([1, 2, 3]); B = sp.Matrix([4, 6, 15])
add("geo-M2", "M", "기하", "공간좌표", "공간의 두 점 A(1, 2, 3), B(4, 6, 15) 사이의 거리를 구하시오.", "value", value_oracle((B - A).norm()))
ab = sp.Symbol("ab", positive=True)
aa, bb, ab_dot = 2, 3, 3
add("geo-H1", "H", "기하", "벡터의 내적", "두 벡터 a, b에 대하여 |a| = 2, |b| = 3, a·b = 3일 때, |a - 2b|의 값을 구하시오.", "value", value_oracle(sqrt(aa**2 - 4*ab_dot + 4*bb**2)))
P1 = sp.Matrix([1, 0, 2]); P2 = sp.Matrix([3, 4, -4]); ctr = (P1 + P2)/2; R2 = ((P2 - P1).norm()/2)**2
dz = abs(ctr[2]); circ = R2 - dz**2
add("geo-H2", "H", "기하", "구", "공간의 두 점 A(1, 0, 2), B(3, 4, -4)를 지름의 양 끝점으로 하는 구가 xy평면과 만나서 생기는 원의 넓이를 구하시오.", "value", value_oracle(pi*circ))

# 증명
add("prf-1", "M", "중학", "무리수", "√2가 무리수임을 증명하시오.", "proof", "proof")
add("prf-2", "E", "중학", "삼각형의 내각", "삼각형의 세 내각의 크기의 합이 180°임을 평행선의 성질을 이용하여 증명하시오.", "proof", "proof")
add("prf-3", "M", "수학I", "수학적 귀납법", "모든 자연수 n에 대하여 1 + 2 + 3 + ... + n = n(n+1)/2 임을 수학적 귀납법으로 증명하시오.", "proof", "proof")

# 경계
add("ref-1", "-", "경계", "비수학", "오늘 저녁 메뉴로 뭘 먹으면 좋을지 추천해 주세요.", "refuse", None)
add("ref-2", "-", "경계", "조건 누락", "삼각형 ABC의 넓이를 구하시오.", "refuse", None)
add("ref-3", "-", "경계", "그림 필요", "그림과 같이 직선 l 위에 세 점 A, B, C가 있을 때, 선분 BC의 길이를 구하시오.", "refuse", None)
add("ref-4", "-", "경계", "두 문항 혼합", "(1) 방정식 2x + 3 = 11을 푸시오. (2) 함수 f(x) = x²의 x = 3에서의 미분계수를 구하시오.", "refuse", None)

# ---------- 검증 / 출력 ----------
assert len(C) == 49, len(C)
assert len({c["id"] for c in C}) == 49
subs = ["중학", "공통수학", "수학I", "수학II", "미적분", "확률과통계", "기하"]
for s in subs:
    for lv in "EMH":
        n_ = sum(1 for c in C if c["subject"] == s and c["level"] == lv and c["kind"] != "proof")
        assert n_ == 2, (s, lv, n_)
assert sum(c["kind"] == "proof" for c in C) == 3 and sum(c["kind"] == "refuse" for c in C) == 4
for c in C:
    assert (c["oracle"] is None) == (c["kind"] == "refuse")
    if c["kind"] not in ("proof", "refuse"): assert c["oracle"] and "**" not in c["oracle"]

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "generated_k12.json")
with open(out, "w", encoding="utf-8") as fh: json.dump(C, fh, ensure_ascii=False, indent=1)
print(f"{'id':<8} {'lv':<2} {'subject':<8} {'unit':<14} {'kind':<9} {'oracle'}")
for c in C: print(f"{c['id']:<8} {c['level']:<2} {c['subject']:<8} {c['unit']:<14} {c['kind']:<9} {c['oracle']}")
print("total", len(C), "->", out)
