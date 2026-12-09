"""Match romanized Korean player names (as English-language sites spell them) to Hangul names."""
import difflib
import re

INI = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
MED = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i"]
FIN = ["", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "l", "l", "l", "p", "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "t"]
# surnames as they are usually written in English
SUR = {"김": "kim", "이": "lee", "박": "park", "최": "choi", "정": "jung", "강": "kang", "조": "cho", "윤": "yoon", "장": "jang",
       "임": "lim", "한": "han", "오": "oh", "서": "seo", "신": "shin", "권": "kwon", "황": "hwang", "안": "ahn", "송": "song",
       "류": "ryu", "유": "yoo", "홍": "hong", "전": "jeon", "고": "ko", "문": "moon", "양": "yang", "손": "son", "배": "bae",
       "백": "baek", "허": "heo", "남": "nam", "노": "noh", "하": "ha", "곽": "kwak", "성": "sung", "차": "cha", "주": "joo",
       "우": "woo", "구": "koo", "민": "min", "나": "na", "진": "jin", "지": "ji", "엄": "eom", "채": "chae", "원": "won",
       "천": "cheon", "방": "bang", "공": "gong", "현": "hyun", "함": "ham", "변": "byun", "염": "yeom", "여": "yeo", "추": "choo",
       "도": "do", "길": "gil", "표": "pyo", "명": "myung", "기": "ki", "반": "ban", "라": "ra", "왕": "wang", "금": "keum",
       "옥": "ok", "육": "yook", "인": "in", "맹": "maeng", "제": "je", "모": "mo", "탁": "tak", "국": "kook", "어": "eo",
       "은": "eun", "편": "pyeon", "석": "seok", "선": "sun", "설": "seol", "마": "ma", "봉": "bong", "경": "kyung", "예": "ye"}


def rr(s):
    out = []
    for ch in s:
        c = ord(ch) - 0xAC00
        if 0 <= c < 11172:
            out.append(INI[c // 588] + MED[(c % 588) // 28] + FIN[c % 28])
        else:
            out.append(ch)
    return "".join(out)


def key(s, loose=False):
    """Collapse spelling variants (eo/u, oo/u, k/g, t/d, p/b, ch/j, r/l, sh/s ...) to one form."""
    s = re.sub(r"[^a-z]", "", s.lower())
    for a, b in (("eui", "ui"), ("eo", "u"), ("ou", "u"), ("oo", "u"), ("wu", "u"), ("ee", "i"), ("ae", "e"),
                 ("ch", "j"), ("sh", "s"), ("k", "g"), ("t", "d"), ("p", "b"), ("r", "l"), ("ph", "f")):
        s = s.replace(a, b)
    if loose:                 # foreign names written back from Hangul lose h/w/y and doubled letters
        for a, b in (("y", "i"), ("w", "u"), ("h", ""), ("v", "b"), ("f", "b"), ("z", "j"), ("x", "gs")):
            s = s.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", s)


# extra spellings seen for the same surname
ALT = {"이": "yi rhee ri i", "박": "pak bak", "최": "choe chae", "정": "jeong chung joung", "조": "jo joe", "윤": "yun youn",
       "장": "chang", "임": "im yim", "오": "o", "신": "sin", "권": "gwon", "안": "an", "류": "yu yoo you lyu", "유": "yu you ryu",
       "전": "jun chun", "고": "go koh", "문": "mun", "노": "no roh ro", "곽": "gwak", "성": "seong", "주": "ju", "우": "u",
       "구": "gu ku", "엄": "um uhm", "천": "chun cheun", "변": "byeon", "염": "yum yeum", "추": "chu", "심": "sim shim",
       "황": "whang", "강": "gang", "김": "gim", "송": "soung", "한": "hahn", "홍": "houng", "서": "suh seo", "백": "paik baik",
       "허": "huh hur", "남": "nahm", "하": "hah", "차": "char", "진": "jhin", "지": "jee", "원": "weon", "현": "hyeon",
       "명": "myeong", "석": "suk", "선": "seon", "경": "gyeong kyeong", "육": "yuk", "금": "geum kum", "편": "pyun",
       "도": "doh", "기": "gi kee", "나": "rah", "라": "la", "여": "yu yuh", "모": "moh", "왕": "wong", "제": "jae",
       "용": "yong", "표": "pyo", "양": "yang", "손": "sohn", "배": "bai", "민": "mean", "채": "chai", "방": "pang", "공": "kong",
       "함": "hahm", "길": "kil", "반": "pan", "옥": "ock", "탁": "tag", "국": "guk", "봉": "pong", "설": "sul", "마": "mah",
       "은": "eun", "맹": "maeng", "인": "ihn", "예": "yeh", "승": "seung", "위": "wi wee", "견": "gyeon kyun", "상": "sang",
       "어": "eo uh", "사": "sa", "범": "beom bum", "독": "dok", "소": "so", "단": "dan", "목": "mok", "피": "pi pee"}
SURV = {h: {SUR.get(h, rr(h)), rr(h)} | set(ALT.get(h, "").split()) for h in set(SUR) | set(ALT)}
ALL_SUR = set().union(*SURV.values())


def is_korean(english):
    w = english.lower().split()
    return 2 <= len(w) <= 3 and ("-" in english or w[0] in ALL_SUR) and w[0] in ALL_SUR


def score(hangul, english, foreign=False):
    """Similarity of a Hangul name and an English rendering, 0..1."""
    e = english.lower().replace("-", " ").split()
    if not foreign:
        sur, giv = hangul[0], hangul[1:]
        sv = SURV.get(sur, {rr(sur)})
        if e[0] not in sv and max(difflib.SequenceMatcher(None, key(e[0]), key(v)).ratio() for v in sv) < 0.75:
            return 0.0
        return difflib.SequenceMatcher(None, key(rr(giv)), key("".join(e[1:]))).ratio()
    cands = {key("".join(e), True)} | {key(w, True) for w in e} | {key(a + b, True) for a, b in zip(e, e[1:])}
    f = key(rr(hangul), True)
    return max(difflib.SequenceMatcher(None, f, c).ratio() for c in cands)
