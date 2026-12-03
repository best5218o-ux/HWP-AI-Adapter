"""한글 2.x·3.0 수식 크기 — 한글 2024 가 옛 수식을 열 때 다시 재는 값(HWPUNIT)을 재현한다.

근거: 한글 2024 탐침(2.1 원본 사본의 수식 글을 바꿔 넣고 한글이 HWPX 로 저장한 크기) 470여 개.
- 글자 크기 S(HWPUNIT, 1000=10pt). 글자 px g=round(S/75), 여백 px P=2*ceil(S/150)
- 글자 폭 = round(전진폭*g/1000) px (기울임 영문·정체 영문·숫자 500·한글 1000·기호 표)
- 상자마다 여백 2P/9, 첨자 글자 크기 P(0.625S), 첨자 간격 P/9, ` = P/8
- 분수·atop = 가장 넓은 줄 + 2·(2P/9) + floor(S/300)·2/3, 근호 = 안 + 3·(2P/9) + floor(S/300)·2/3
- 높이(S 단위): 글자 1.2, 위첨자 +0.14, 아래첨자 +0.2, 분수 위+아래-0.06, 근호 +0.1
"""
import math, re

ITALIC_UPPER = [875, 750, 750, 750, 750, 750, 750, 813, 375, 375, 813, 750, 875, 750, 750, 688, 750, 750, 625, 813, 813, 813, 813, 875, 813, 625]
ITALIC_LOWER = [563, 500, 500, 563, 500, 375, 563, 563, 313, 313, 500, 313, 875, 625, 500, 500, 500, 500, 375, 313, 625, 500, 750, 500, 500, 500]
UPPER = [875, 750, 750, 750, 750, 750, 750, 875, 375, 500, 875, 750, 1000, 875, 750, 750, 750, 750, 625, 813, 875, 875, 1000, 813, 813, 625]
LOWER = [500, 563, 500, 563, 500, 375, 625, 563, 313, 313, 625, 313, 875, 563, 500, 563, 563, 375, 500, 375, 563, 625, 875, 625, 563, 500]
# 기호·그리스(전진폭/1000) — 10pt(13px) 탐침 값에서 거꾸로 셈
SYM = {'~': 500, '!': 500, '$': 500, '*': 500, '/': 500, '.': 500, ',': 500, '?': 500, '<': 500, '>': 500,
       ';': 385, ':': 385, "'": 385, '|': 231, '@': 846, '(': 385, ')': 385, '[': 385, ']': 385,
       '=': 1000, '+': 1000, '-': 1000, '%': 1000, '±': 615, '×': 615, '÷': 615}
WORDS = {'alpha': 462, 'beta': 615, 'gamma': 538, 'delta': 538, 'epsilon': 462, 'theta': 692, 'lambda': 615,
         'mu': 538, 'pi': 538, 'rho': 538, 'sigma': 538, 'tau': 538, 'phi': 538, 'omega': 538,
         'SIGMA': 692, 'PI': 615, 'OMEGA': 692, 'DELTA': 538, 'TIMES': 615, 'DIV': 615, 'CDOT': 1000,
         'LEQ': 1000, 'GEQ': 1000, 'NEQ': 1000, 'APPROX': 1000, 'INF': 1000, '->': 1000, '+-': 615}
REL = {'=', '<', '>', 'LEQ', 'GEQ', 'NEQ', 'APPROX', '->'}
BIN = {'+', '-', '+-'}
BIGOPS = {'SUM', 'PROD'}
FUNCS = {'sin', 'cos', 'tan', 'log', 'ln', 'exp'}

def P(S): return 2 * math.ceil(S / 150 - 1e-9)
def g(S): return int(S / 75 + 0.5)
def R(x): return int(math.floor(x + 0.5))

class Box:
    __slots__ = ('w', 'top', 'bot', 'kind', 'ital', 'stack', 'pre_sp', 'post_sp', 'glued', 'scr')
    def __init__(self, w=0.0, top=1.2, bot=0.0, kind='ord', ital=False):
        self.w, self.top, self.bot, self.kind, self.ital, self.stack = w, top, bot, kind, ital, None
        self.pre_sp = self.post_sp = self.glued = self.scr = False

TOK = re.compile(r'"[^"]*"|[A-Za-z]+|\d|\s+|->|\+-|.', re.S)

class Layout:
    def __init__(self, S):
        self.S = S; self.P = P(S); self.pad = self.P * 2 / 9
        self.frac_extra = 2 * self.pad + (2 / 3) * (S // 300)
    def sP(self, lvl):
        return P(self.S * 0.625 ** min(lvl, 2)) if lvl else self.P
    def cjkpx(self, lvl):
        # 첨자 안 한글·한자·PUA 는 짝수로 올리지 않은 글자 크기(1800 → 15px; 정답지 v21_12·탐침 Q12)
        return R(self.S * 0.625 ** min(lvl, 2) / 75) if lvl else g(self.S)
    def glyph(self, adv, lvl, cjk=False):
        gs = (self.cjkpx(lvl) if cjk else P(self.S * 0.625 ** min(lvl, 2))) if lvl else g(self.S)
        return R(adv * gs / 1000)
    # ---- 파싱
    def parse(self, s):
        toks = []
        for t in TOK.findall(s.replace('\r', ' ').replace('\n', ' ')):
            if t.isspace(): toks.append(' '); continue
            # 한글은 'atop' 으로 시작하는 낱말을 atop + 나머지로 끊는다(over 는 끊지 않는다: 탐침 'n atopi=1', '1overn')
            if len(t) > 4 and t[:4] in ('atop', 'ATOP') and t.isalpha():
                toks += [t[:4], t[4:]]; continue
            toks.append(t)
        toks = [t for k, t in enumerate(toks) if not (t == ' ' and k and toks[k - 1] == ' ')]
        self.toks, self.i = toks, 0
        return self.seq(None, 0)
    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None
    def take(self):
        t = self.peek(); self.i += 1; return t
    def skipsp(self):
        while self.peek() == ' ': self.i += 1
    def seq(self, close, lvl, roman=False, one_chunk=False):
        items = []; chunk = 0; brk = False
        while True:
            t = self.peek()
            if t is None or t == close or t == '}' or (close == 'RIGHT' and t == 'RIGHT'):
                break
            if t == ' ':
                if one_chunk and items:
                    j = self.i
                    while j < len(self.toks) and self.toks[j] == ' ': j += 1
                    if j < len(self.toks) and self.toks[j] == '{': self.i = j; continue
                    break
                self.take()
                brk = True; continue
            if t in ('over', 'OVER', 'atop', 'ATOP'):
                if one_chunk and items: break  # 분모 안에서 또 atop 이 오면 바깥에서 쌓는다(탐침 n atop∑atopi=1)
                self.take()
                while chunk < len(items) and items[chunk].kind == 'space': chunk += 1  # 앞머리 ~ 는 분자가 아니다(탐침 ~1 over n~)
                num_items = items[chunk:] ; del items[chunk:]
                while self.peek() == ' ': self.take()
                den_items = self.seq(close, lvl, roman, one_chunk=True)
                num = self.row(num_items, lvl); den = self.row(den_items, lvl)
                if t.lower() == 'atop' and num_items and isinstance(getattr(num_items[0], 'stack', None), list) and len(num_items) == 1:
                    rows = num_items[0].stack + [den]
                else:
                    rows = [num, den]
                h = sum(r.top - r.bot for r in rows) - 0.06 * (len(rows) - 1)
                if len(rows) == 2:  # 분자는 축 위, 분모는 축 아래로 따로 쌓는다(정답지 v21_11 10번 2780 — 위첨자 달린 분수)
                    fr = Box(max(r.w for r in rows) + self.frac_extra, 0.57 + (rows[0].top - rows[0].bot),
                             0.63 - (rows[1].top - rows[1].bot), 'frac')
                else:
                    fr = Box(max(r.w for r in rows) + self.frac_extra, 0.6 + h / 2, 0.6 - h / 2, 'frac')
                if t.lower() == 'atop': fr.stack = rows
                items.append(fr); chunk = len(items) - 1; brk = False
                continue
            if one_chunk and items and (t in (')', ']') or (t in ('bigg', 'BIGG', 'big', 'BIG') and self.i + 1 < len(self.toks)
                                                             and self.toks[self.i + 1 + (self.toks[self.i + 1] == ' ')] in (')', ']'))):
                break  # 닫는 괄호는 분모에 들지 않는다(탐침 bigg(x over N~~bigg) 3634)
            isgroup = t == '{'
            if isgroup and one_chunk and items:
                # 분모·아래 줄 뒤에 바로 오는 { } 는 그 줄 폭에 들어간다(여백 대신 P/9, 높이는 보태지 않음)
                # (탐침 1 over N{x} 2243, x over y {z} 2018, n atop ∑ atop i=1 {x} 3614)
                g_ = self.scripts(self.atom(lvl, roman), lvl)
                items.append(Box(g_.w - self.pad + self.P / 9)); break
            if t in ('&', '#'):
                if one_chunk and items: break
                self.take(); brk = True
                items.append(Box(self.P / 2, kind='amp'))  # 탐침 '& x' 1284, 'x &' 759, 'x&y' 1926
                continue
            j0 = self.i
            a = self.atom(lvl, roman)
            if a is None: continue
            a = self.scripts(a, lvl)
            a.pre_sp = j0 > 0 and self.toks[j0 - 1] == ' '
            a.post_sp = self.peek() == ' '
            if brk or isgroup or (items and items[-1].kind == 'open'): chunk = len(items); brk = False  # ( 뒤는 새 덩이(탐침 bigg(x over N~~bigg))
            items.append(a)
            if isgroup: brk = True
            if isgroup and one_chunk: break
        return items
    def scripts(self, a, lvl):
        sub = sup = None
        while True:
            j = self.i
            self.skipsp()
            if self.peek() not in ('^', '_'):
                self.i = j; break
            op = self.take(); self.skipsp()
            arg = self.arg(lvl + 1, absorb=a.kind != 'space', absorb_op=op)
            if op == '^': sup = arg
            else: sub = arg
            if sup is not None and sub is not None: break
        if sup is None and sub is None: return a
        w = max(sup.w if sup else 0, sub.w if sub else 0) + self.sP(lvl) / 9
        if sup is not None and a.stack in ('group', 'tallgroup'): w += 2 * self.sP(lvl) / 9  # 탐침 {X_i}^2 2325
        f = 0.6 ** lvl  # 첨자 안의 첨자: 탐침 x_{y_z} 1792×1520
        top = a.top + (0.14 * f + max(0.0, sup.top - 1.2) if sup else 0)
        bot = a.bot - (0.2 * f - min(0.0, sub.bot) if sub else 0)
        if sup is not None and sup.top - sup.bot > 1.2 * 0.625 + 1e-9: top += 0  # 큰 위첨자는 미확인
        r_ = Box(a.w + w, top, bot, a.kind, False); r_.scr = True  # 첨자 달린 상자
        if a.stack == 'sqrt': r_.stack = 'sqrt'  # 첨자 달린 근호도 옆 간격은 근호대로(탐침 σ~= ~ sqrt{x}^2)
        return r_
    def arg(self, lvl, absorb=False, absorb_op=None):
        t = self.peek()
        if t == '{':
            self.take(); items = self.seq('}', lvl)
            if self.peek() == '}': self.take()
            b = self.row(items, lvl); b.w += self.pad; return b
        a = self.atom(lvl, False)
        if a is None: return Box(0)
        # 첨자 인자는 빈칸·다른 첨자 기호·중괄호·명령어가 나올 때까지 바로 붙은 글자·~·괄호를 첨자 크기로 딸린다
        # (탐침 μ  _i~f``_i 2229, X_i(x) 2459, (X_i~) 2667, μ_i~^2 1476, σ^2~rm =~ 3426).
        # ` 는 그 뒤에 같은 첨자 기호가 올 때만 딸린다(X_i`^2 1986 은 ^2 가 밑 X 에 붙음). 밑이 ` ~ 이면 딸리지 않는다.
        KW = {'rm', 'it', 'bold', 'RM', 'IT', 'BOLD', 'sqrt', 'SQRT', 'bigg', 'BIGG', 'big', 'BIG', 'over', 'OVER',
              'atop', 'ATOP', 'LEFT', 'RIGHT', 'left', 'right'}
        absorbed = False
        while absorb:
            nx = self.peek()
            if nx == '`':
                j = self.i
                while j < len(self.toks) and self.toks[j] == '`': j += 1
                if j < len(self.toks) and self.toks[j] == absorb_op:
                    while self.peek() == '`':
                        self.take(); a = Box(a.w + self.sP(lvl) / 8, a.top, a.bot, a.kind, a.ital)
                    absorbed = True
                    continue
                break
            if nx == absorb_op and absorbed:  # 딸린 글자에 붙은 같은 첨자: 폭만 더한다(높이는 그대로 — μ  _i~f``_i 1400)
                self.take(); self.skipsp()
                inner = self.arg(lvl + 1)
                a = Box(a.w + inner.w + self.sP(lvl) / 9, a.top, a.bot, a.kind, a.ital)
                break
            if nx is None or nx in KW or nx in (' ', '{', '}', '^', '_', '&', '#', '`'):  # 기호도 딸린다(탐침 σ^2~=~{x} 3663)
                break
            b = self.atom(lvl, False)
            if b is None: break
            absorbed = True
            sp = 11 / 36 * self.sP(lvl) if b.kind == 'rel' else (2 / 9 * self.sP(lvl) if b.kind == 'bin' else 0)
            a = Box(a.w + b.w + sp, a.top, a.bot, a.kind, a.ital)
        return a
    def atom(self, lvl, roman):
        self.skipsp()
        t = self.take(); script = lvl > 0
        if t is None: return None
        if t == '{':
            items = self.seq('}', lvl, roman)
            if self.peek() == '}': self.take()
            b = self.row(items, lvl); b.w += self.pad
            b.stack = 'tallgroup' if any(x.kind == 'frac' for x in items) else 'group'
            return b
        if t in ('rm', 'it', 'bold', 'RM', 'IT', 'BOLD'):
            glued = self.i >= 2 and self.toks[self.i - 2] != ' '  # rm 앞에 붙은 것이 있으면 rm 뒤 빈칸은 낱말 구분일 뿐
            items = self.seq('&', lvl, roman=(t.lower() == 'rm'))  # rm 의 범위는 & 에서 끝난다(탐침 rm & x 1517)
            if items and glued: items[0].pre_sp = False; items[0].glued = True
            b = self.row(items, lvl); b.w += self.pad
            if not items: b.kind = 'empty'
            else:
                b.stack = 'rmbox'
                if (len(items) >= 3 and items[0].kind == 'rel' and items[1].stack == 'tilde' and not items[1].post_sp
                        and items[2].stack in ('group', 'tallgroup')):
                    b.stack = 'rm_eqgroup'
            return b
        if t in ('sqrt', 'SQRT'):
            self.skipsp(); brace = self.peek() == '{'
            inner = self.arg(lvl)
            # 근호 = 안 + 3·(2P/9) + floor(S/300)·2/3 — 인자 중괄호는 따로 여백을 더하지 않는다(탐침 sqrt{1overn})
            r_ = Box(inner.w + (0 if brace else self.pad) + self.frac_extra, inner.top + 0.1, inner.bot, 'ord')
            r_.stack = 'sqrt'; return r_
        if t in ('LEFT', 'left'):
            self.skipsp(); l = self.take(); items = self.seq('RIGHT', lvl, roman)
            r = None
            self.skipsp()
            if self.peek() == 'RIGHT': self.take(); self.skipsp(); r = self.take()
            inner = self.row(items, lvl)
            ic = self.P / 18 if items and items[-1].ital else 0
            return Box(inner.w + self.glyph(SYM.get(l, 385), lvl) + self.glyph(SYM.get(r, 385), lvl) + self.pad + ic, inner.top, inner.bot)
        if t in ('bigg', 'BIGG', 'big', 'BIG'):
            self.skipsp(); nxt = self.take()
            if nxt in ('(', ')', '[', ']', '{', '}'):
                b = Box(self.glyph(385, lvl), kind='open' if nxt in '([{' else 'close'); b.stack = 'bigg'; return b
            b = Box(self.glyph(SYM.get(nxt, 1000), lvl) + self.P / 9, kind='big')
            if nxt in ('-', '+'): b.stack = 'biggop'
            return b
        if t == '~':
            b = Box(self.glyph(500, lvl), kind='space'); b.stack = 'tilde'; return b
        if t == '`': return Box(self.P / 8, kind='space')
        if t in ('&', '#'): return None
        if t.startswith('"'):
            sp = sum(1 for c in t[1:-1] if c.isspace()) * (self.P if lvl == 0 else self.cjkpx(lvl)) / 2  # 따옴표 안 빈칸
            w = sum(self.glyph(self.adv(c, True), lvl, ord(c) >= 0x1100) for c in t[1:-1] if not c.isspace()); return Box(w + sp)
        if t in ('(', '['): return Box(self.glyph(385, lvl), kind='open')
        if t in (')', ']'): return Box(self.glyph(385, lvl), kind='close')
        if t in WORDS: 
            k = 'rel' if t in REL else ('bin' if t in BIN else 'ord')
            return Box(self.glyph(WORDS[t], lvl), kind=k)
        if t in BIGOPS: return Box(self.glyph(1000, lvl) + self.P / 8, kind='big')
        if t == '∑':
            b = Box(self.glyph(1000, lvl)); b.stack = 'sum'; return b
        if re.fullmatch(r'[A-Za-z]+', t):
            if t in FUNCS:
                return Box(sum(self.glyph(self.adv(c, True), lvl) for c in t) + self.P / 4)
            ws = [self.glyph(self.adv(c, roman), lvl) for c in t]
            return Box(sum(ws), ital=not roman)
        k = 'rel' if t in REL else ('bin' if t in BIN else ('punct' if t in ',' else 'ord'))
        return Box(self.glyph(self.adv(t, roman), lvl, ord(t[0]) >= 0x1100), kind=k, ital=False)
    def adv(self, c, roman):
        if 'A' <= c <= 'Z': return (UPPER if roman else ITALIC_UPPER)[ord(c) - 65]
        if 'a' <= c <= 'z': return (LOWER if roman else ITALIC_LOWER)[ord(c) - 97]
        if c.isdigit(): return 500
        if c in SYM: return SYM[c]
        if 0xF0000 <= ord(c) <= 0x10FFFF or 0xE000 <= ord(c) <= 0xF8FF: return 1500  # 사용자 정의(PUA) 글자
        if ord(c) >= 0x1100: return 1000
        return 500
    def row(self, items, lvl):
        w = 0.0; top = 1.2; bot = 0.0; prev = None
        n = len(items)
        # 괄호 짝 맞추기 — 짝 지은 괄호: 안이 낱글자 하나면 여백 + (기울임이면 P/18), 아니면 여백 둘
        # 짝 없는 여는 괄호: 뒤에 무엇이 있으면 여백, 혼자면 P/9 (탐침 ( 725, (( 1333, bigg({x} 1600, (x) 1800)
        match = {}; st = []
        for k, it in enumerate(items):
            if it.kind == 'open': st.append(k)
            elif it.kind == 'close' and st: o = st.pop(); match[o] = k; match[k] = o
        def cplx(ci):
            return items[ci].kind == 'close' and ci in match and match[ci] < ci and any(x.kind == 'big' for x in items[match[ci] + 1:ci])
        for k, it in enumerate(items):
            w += it.w
            top = max(top, it.top); bot = min(bot, it.bot)
            if it.kind in ('rel', 'bin') and lvl == 0:
                left = k > 0 and items[k - 1].kind not in ('rel', 'bin', 'open', 'amp')
                right = k + 1 < n and items[k + 1].kind not in ('rel', 'bin', 'close')
                if (it.kind == 'rel' and right and it.post_sp and not it.pre_sp and k > 0
                        and items[k - 1].kind == 'space' and items[k - 1].stack == 'tilde'
                        and items[k + 1].pre_sp and items[k + 1].post_sp):
                    right = False  # ~ 에 붙고 뒤가 빈칸인 관계 기호는 오른쪽 간격 없음(탐침 σ~= ~ x 3455)
                if it.kind == 'rel':
                    # 관계 기호: 왼쪽 5/36·P, 오른쪽 6/36·P (탐침 x= 1880, =x 1909, x=x 2580)
                    w += (5 / 36 * self.P if left else 0) + (6 / 36 * self.P if right else 0)
                    # '=~ ' 처럼 붙은 ~ 뒤에 빈칸이 오면 오른쪽 간격을 한 번 더 둔다(탐침 x =~ y 3280, =~x 1909)
                    # 왼쪽이 비었거나(줄 처음·빈칸 뒤, 붙은 ~ 는 건너뜀) 오른쪽으로 붙어 이어지다 빈칸 앞에서 끝나는 ~ 가
                    # 있으면 그 ~ 뒤에 오른쪽 간격을 한 번 더 둔다(탐침 =C~ x 3359, ~~=C~ x 4555, x=C~ sqrt{x} 4793)
                    j = k; bare = False
                    while True:
                        if items[j].pre_sp or j == 0: bare = not items[j].glued; break  # 탐침 σ^2~rm =~ 3426
                        j -= 1
                        if not (items[j].kind == 'space' and items[j].stack == 'tilde'): break
                        if items[j].post_sp: bare = True; break
                    if right and bare:
                        j = k + 1
                        while j < n and not items[j].pre_sp:
                            if items[j].kind == 'space' and items[j].stack == 'tilde' and items[j].post_sp:
                                w += 6 / 36 * self.P; items[j].stack = 'relsp'; break
                            if items[j].post_sp: break
                            j += 1
                elif k > 0 and cplx(k - 1): pass  # 큰 괄호 묶음 뒤 + 는 간격 없음(탐침 {(X_1~…)^2~ +~(X_2~…)^2~ +~…} 21869)
                elif left and right: w += 2 / 9 * self.P
                elif left or right: w += self.P / 9  # 탐침 x- 1851, -x 1851
            if it.kind == 'punct' and k + 1 < n: w += self.P / 12
            if it.stack in ('rmbox', 'rm_eqgroup') and k > 0: w -= self.P / 18  # 앞에 무엇이 있는 rm 묶음(탐침 x~rm x 2059)
            if it.stack == 'rm_eqgroup' and not (k > 0 and items[k - 1].scr): w += self.P / 18  # rm =~{…}(탐침 rm =~{x} 3034, x rm =~{x} 3501)
            if it.stack in ('group', 'tallgroup') and k + 1 < n: w += self.P / 9  # 탐침 {x}y 1634
            if it.kind == 'amp':
                if k + 1 >= n: w -= it.w
                elif k > 0 and items[k - 1].kind != 'empty': w += self.P / 9
            if it.stack == 'sqrt':  # 근호 옆 P/12 (탐침 σ~=~sqrt{x} 4568, ~~=C~ sqrt{x} 5405). 여러 줄 근호는 빈칸 뒤 ~ 옆이면 없음(정답지 8번)
                tall = it.top > 1.3 + 1e-9
                lft = k > 0 and items[k - 1].stack != 'relsp' and not (tall and items[k - 1].pre_sp and not items[k - 1].post_sp)
                w += self.P / 12 * (lft + (k + 1 < n and not tall))
            if it.kind == 'frac':
                # 분수·쌓기 옆에 다른 것이 있으면 그쪽에 P/12, 분수끼리 붙으면 사이에 한 번만
                # (탐침 x 1 over n 2064, x n atop ∑ atop i=1 3585, 1 over N n atop ∑ atop i=1 4427)
                w += self.P / 12 * ((k > 0 and items[k - 1].stack not in ('relsp', 'group', 'tallgroup')
                                     and items[k - 1].kind not in ('frac', 'open', 'close'))
                                    + (k + 1 < n and items[k + 1].kind not in ('open', 'close')))  # 괄호 옆은 없음(탐침 bigg({b} over N bigg) 2592)
            if it.kind == 'open':
                if k in match:
                    c = match[k]; inner = items[k + 1:c]
                    after_sum = k > 0 and items[k - 1].stack == 'sum'  # ∑( … ) 는 여백이 한 단계 작다(탐침 ∑(X_i ~ bigg - ~ A) 6384)
                    after_close = k > 0 and items[k - 1].kind == 'close'
                    has_big = any(x.kind == 'big' for x in inner)
                    has_op = any(x.kind in ('rel', 'bin') for x in inner)
                    if len(inner) == 1 and (inner[0].kind == 'frac' or (inner[0].kind == 'ord' and not inner[0].stack)):
                        w += self.pad + (self.P / 18 if inner[0].ital and not after_sum else 0)
                    elif has_big and not after_close:
                        w += self.pad + (self.P / 18 if after_sum else self.pad)  # 탐침 (X_i ~ bigg - ~ A) 5584
                    elif has_big or has_op:
                        w += self.pad  # 탐침 (X_1~ bigg -~ m)(X_2~ bigg -~ m) 10759, {(X_1 - m)^2 + …} 17305
                    else:
                        w += self.pad + 6 / 36 * self.P  # 탐침 (x y) 2442
                else:
                    w += self.pad if k + 1 < n else self.P / 9
            if it.kind == 'close' and k not in match:
                if prev is not None and (prev.ital or (it.stack == 'bigg' and prev.kind == 'space')): w += self.P / 18  # 탐침 x~BIGG ) 1717
                if k == 0 and it.stack == 'bigg': w += self.P / 9
            if it.kind == 'big' and prev is not None and (prev.ital or (prev.scr and prev.kind == 'ord' and it.stack == 'biggop')
                                                          or (it.stack == 'biggop' and prev.kind == 'space' and prev.stack == 'tilde' and not prev.pre_sp and prev.post_sp
                                                              and (k == 1 or (k + 1 < n and not items[k + 1].pre_sp)))):
                w += self.P / 18  # 탐침 X_1~ bigg -~ m 4426, x~ bigg -~ y 3484, ~ bigg - ~ 2434
            if it.kind == 'big' and k + 1 < n and (prev is None or prev.kind == 'close'):
                # 큰 괄호 묶음(안에 bigg 연산자) 바로 뒤면 더하지 않고, 낱글자 괄호 뒤면 P/9+P/18
                # (탐침 bigg -~ m 2792, (x)^2~ bigg +~(x)^2 6517, {(X_1~…)^2~ bigg +~(X_2~…)^2} 14259)
                tail = not (k + 2 < n and items[k + 2].kind == 'open')  # 뒤 ~ 다음이 괄호 묶음이 아니면 P/18 더(탐침 {(X_1~…)^2~ bigg +~} 8417)
                if prev is not None and cplx(k - 1): w += self.P / 18 if tail else 0
                elif prev is not None: w += self.P / 9 + self.P / 18 + (self.P / 18 if tail else 0)
                else: w += self.P / 9
            prev = it
        return Box(w, top, bot)

def measure(script, S):
    """(폭, 높이) HWPUNIT. 빈 수식 = 350×1200 꼴(크기 비례)."""
    L = Layout(S)
    items = L.parse(script)
    b = L.row(items, 0)
    if not items or not re.sub(r'\b(rm|it|bold|RM|IT|BOLD)\b|[\s&{}#]', '', script):
        return R(0.35 * S), R(1.2 * S)
    return R((b.w + L.pad) * 75), R((b.top - b.bot) * S)
