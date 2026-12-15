"""検索（VAサーチ Ver211 と同じ。2026-11-09 班長決定）。

表のすべての列から語を探し、当てはまる行を返す。語は空白（全角も可）で区切り、既定は OR（どれかを含む）、
AND（すべてを含む）も選べる。比べる前に、語と表の値の両方を次のように揃える（VAサーチの NormalizeString）：

1. 異字体を同一視する（IVS を除き、置換表で代表の字にする。高⇔髙・斉⇔齋⇔斎など）
2. 全角/半角・大文字/小文字を同一視する
3. ひらがな/カタカナを同一視する
4. 濁点・半濁点の有無を同一視する（が⇔か、ぱ⇔は）
5. 小書き文字を同一視する（っ⇔つ、ゃ⇔や）
6. 長音（ー）とハイフンを除く（サーバ⇔サーバー）

語が日付（年月日。明治より後の年）として読めるときは、表の値の中に書いた日付を書き方を問わずすべて読み取り、同じ日が
あれば当てはまりとする（2026-12-15 班長決定「案B」。_days_in）。読み取る書き方（全角も可）：
- 西暦：2025/1/1・2025-01-01・2025.1.1・2025年1月1日（後ろに時刻が付いた 2025-01-01 10:30 も）
- 和暦：R7.1.1・R7/1/1・令和7年1月1日・令和元年5月1日（M・T・S・H・R と明治・大正・昭和・平成・令和）
- 数字だけ：20250101（8桁）・202501011030（12桁。VA Filing の日時）・20250101103015（14桁）
どれも、前後に数字が続く所は読まない（「2025/1/1」で「2025/1/10」に当てない。「12025/1/1」は日付でない）。
年のない形（9/1・9月1日）と年月の形（2024/9・令和6年9月）は、入れた語そのものを、同じく前後に数字が続かない所で探す
（「9/1」で「9/10」に当てない。頭に付けた「0」はよい）。日付の語・年のない形・年月の形では、ふつうの語のように長音と
ハイフンを除いて比べない（「2024-1-1」を「202411」として比べると、「2024-11-05」に当たるため）。
VAサーチ Ver213 の日付の形の検索語（IsDateLikeTerm）に合わせた。違い（VAサーチは「9/1」を今年の日付とも読むなど）は仕様.md。
"""
import re
import unicodedata
from datetime import date, time
from functools import lru_cache

from .dates import parse_date

# 異字体の置換表（VAサーチの NormalizeString の (B) と同じ。キー → 代表の字）
VARIANTS = {
    "亞": "亜", "醫": "医", "榮": "栄", "惠": "恵",
    "會": "会", "學": "学", "國": "国", "劍": "剣", "廣": "広", "舊": "旧", "\U00020BB7": "吉",
    "齋": "斉", "齊": "斉", "斎": "斉", "櫻": "桜", "澤": "沢", "嶋": "島", "嶌": "島", "壽": "寿", "眞": "真",
    "穰": "穣",
    "髙": "高", "瀧": "滝", "鐵": "鉄", "德": "徳", "冨": "富", "豐": "豊",
    "濱": "浜", "濵": "浜", "邉": "辺", "邊": "辺", "檜": "桧", "渕": "淵",
    "萬": "万", "峯": "峰", "楳": "梅",
    "藪": "薮",
    "龍": "竜", "禮": "礼",
    "﨑": "崎", "區": "区",
}
_VARIANT_TABLE = str.maketrans(VARIANTS)

# 異体字セレクタ（IVS：U+E0100〜E01EF、SVS：U+FE00〜FE0F）
_SELECTORS = re.compile("[\U000E0100-\U000E01EF︀-️]")

_SMALL = str.maketrans("ァィゥェォッャュョヮヵヶ", "アイウエオツヤユヨワカケ")
_CHOON = str.maketrans("", "", "ー-‐‑‒–—―－ｰ−")
_DAKUTEN = {"゙", "゚"}


def _to_katakana(s):
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in s)


def normalize(text):
    """比べるための形にする（VAサーチの NormalizeString と同じ同一視）。"""
    s = _SELECTORS.sub("", text)
    s = s.translate(_VARIANT_TABLE)
    s = unicodedata.normalize("NFKC", s)   # 全角/半角（英数字・カナ）と、互換用の漢字（塚・隆など）を揃える
    s = _to_katakana(s)
    s = "".join(c for c in unicodedata.normalize("NFD", s) if c not in _DAKUTEN)
    s = unicodedata.normalize("NFC", s)
    s = s.translate(_SMALL)
    s = s.translate(_CHOON)
    return s.casefold()


# 日付として扱う語の、いちばん古い年（明治元年）。これより前の年に読める語（「0466-12-3」のような電話番号の途中、
# 「1234-5-6」のような番地など）は、日付でなく、ふつうの語として探す
OLDEST_YEAR = 1868

# 日付の語と比べるときに、ハイフンの仲間を「-」にそろえる（ふつうの語のように除くと、「2024-1-1」が「202411」になり、
# 「2024-11-05」に当たってしまうため）
_DASHES = str.maketrans({c: "-" for c in "‐‑‒–—―−ｰー"})

# 値の中の日付（モジュールの説明の3つの書き方）。_loose の形の文字に使う。前後に数字が続く所は読まない
_DATE_IN_TEXT = re.compile(
    r"(?<!\d)\d{4}\s*[/\-.年]\s*\d{1,2}\s*[/\-.月]\s*\d{1,2}(?!\d)"                     # 西暦
    r"|(?<![a-z])(?:令和|平成|昭和|大正|明治|[rhstm])\s*(?:\d{1,2}|元)\s*[/\-.年]\s*\d{1,2}\s*[/\-.月]\s*\d{1,2}(?!\d)"  # 和暦
    r"|(?<!\d)(?:\d{14}|\d{12}|\d{8})(?!\d)")                                            # 数字だけ


# 年のない形（9/1・9月1日）と、年月の形（2024/9・2024年9月・令和6年9月）。日付の形の語として扱う（VAサーチに合わせる）
_ERA = r"(?:令和|平成|昭和|大正|明治|[rhstm])"
_PARTIAL = [
    (re.compile(r"(\d{1,2})/(\d{1,2})"), "md"),
    (re.compile(r"(\d{1,2})月(\d{1,2})日?"), "md"),
    (re.compile(r"(\d{4})[/年](\d{1,2})月?"), "ym"),
    (re.compile(_ERA + r"(?:\d{1,2}|元)年(\d{1,2})月"), "m"),
]


def _loose(text):
    """日付の語と比べるための形（全角/半角と大文字/小文字だけを揃え、ハイフンは残す）。"""
    return unicodedata.normalize("NFKC", text).translate(_DASHES).casefold()


def _is_partial_date(text):
    """年のない形・年月の形か（月は 1〜12、日は 1〜31、年は明治より後）。text は _loose の形。"""
    for pattern, kind in _PARTIAL:
        m = pattern.fullmatch(text)
        if not m:
            continue
        n = [int(g) for g in m.groups()]
        if kind == "md":
            return 1 <= n[0] <= 12 and 1 <= n[1] <= 31
        if kind == "ym":
            return n[0] >= OLDEST_YEAR and 1 <= n[1] <= 12
        return 1 <= n[0] <= 12
    return False


def _date_pattern(text):
    """値の中で text を探す正規表現。すぐ後ろに数字が続く所には当てない。数字で始まるなら、すぐ前に数字がある所にも
    当てない（頭に付けた「0」はよい。「9/10」で「2024/09/10」）。"""
    head = r"(?<!\d)0?" if text[0].isdigit() else ""
    return re.compile(head + re.escape(text) + r"(?!\d)")


def _digits_day(s):
    """数字だけの日付（8桁・12桁・14桁）の日。時刻の部分が時刻として読めなければ、日付でない（None）。"""
    try:
        d = date(int(s[:4]), int(s[4:6]), int(s[6:8]))
        if len(s) > 8:
            time(int(s[8:10]), int(s[10:12]), int(s[12:14] or 0))
    except ValueError:
        return None
    return d


@lru_cache(maxsize=65536)
def _days_in(raw):
    """値の中に書いた日付の日を、書き方を問わずすべて読み取る（モジュールの説明）。同じ値を何度も読まないよう覚える。"""
    days = set()
    for m in _DATE_IN_TEXT.finditer(_loose(raw)):
        s = m.group(0)
        d = _digits_day(s) if s.isdigit() else parse_date(s)
        if d is not None:
            days.add(d)
    return frozenset(days)


class _Term:
    def __init__(self, word):
        self.word = word
        self.norm = normalize(word)
        d = parse_date(word)
        self.date = d if d and d.year >= OLDEST_YEAR else None   # 年月日の形
        loose = _loose(word)
        # 年のない形・年月の形は、入れた語そのものを探す
        self.pattern = _date_pattern(loose) if self.date is None and _is_partial_date(loose) else None
        # 日付の形の語（ふつうの語のように、長音とハイフンを除いて比べない）
        self.date_like = bool(self.date or self.pattern)

    def date_hits(self, raw):
        """日付の形の語が、値に当たるか（モジュールの説明のとおり）。"""
        if self.date:
            return self.date in _days_in(raw)
        return bool(self.pattern.search(_loose(raw)))


class Query:
    """検索の条件。text：語（空白で区切る）、mode："OR" か "AND"。"""

    def __init__(self, text, mode="OR"):
        words = (text or "").replace("　", " ").split()
        self.terms = [_Term(w) for w in words]
        self.mode = "AND" if mode == "AND" else "OR"

    @property
    def empty(self):
        return not self.terms

    def _term_hits(self, term, row, norm_row):
        for raw, norm in zip(row, norm_row):
            if not raw:
                continue
            if term.date_like:
                # 1行に1つずつ日付を入れた欄（何人かの生年月日。2026-11-12）も、行ごとに見る
                if term.date_hits(raw):
                    return True
            elif term.norm and term.norm in norm:
                return True
        return False

    def matches(self, row, norm_row=None):
        """row：1行の値（文字列の並び）。norm_row：normalize 済みの値（速さのため、あれば使う）。"""
        if self.empty:
            return True
        norm_row = norm_row if norm_row is not None else [normalize(v) if v else "" for v in row]
        hits = (self._term_hits(t, row, norm_row) for t in self.terms)
        return all(hits) if self.mode == "AND" else any(hits)


def search(rows, text, mode="OR"):
    """当てはまる行の番号（0 から）の一覧を返す。"""
    q = Query(text, mode)
    return [i for i, row in enumerate(rows) if q.matches(row)]
