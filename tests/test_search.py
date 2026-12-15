"""検索（VAサーチと同じ同一視）と日付の試験。氏名は架空。"""
from datetime import date

import pytest

from va_case.common import dates
from va_case.common.search import Query, normalize, search

ROWS = [
    ["101", "髙橋一郎", "たかはし", "2025-01-01", "東京都千代田区"],
    ["102", "齋藤花子", "サイトウ", "1980-04-01", "ＡＢＣ株式会社"],
    ["201", "山崎次郎", "やまざき", "", "コンピューター"],
    ["202", "渡邉三郎", "わたなべ", "2019-04-30", "キャノン"],
]


@pytest.mark.parametrize("word, expected", [
    ("高橋", [0]),            # 異字体（髙）
    ("斎藤", [1]),            # 齋⇔斎
    ("渡辺", [3]),            # 邉⇔辺
    ("abc", [1]),             # 全角/半角・大文字/小文字
    ("タカハシ", [0]),        # ひらがな/カタカナ
    ("やまさき", [2]),        # 濁点の有無
    ("キヤノン", [3]),        # 小書き文字
    ("コンピュータ", [2]),    # 長音
    ("R7.1.1", [0]),          # 和暦で、西暦で書いた日付が見つかる
    ("2019/4/30", [3]),
    ("H31.4.30", [3]),
    ("令和元年5月1日", []),
    ("昭和55年4月1日", [1]),
    ("千代田", [0]),
])
def test_same_as_va_search(word, expected):
    assert search(ROWS, word) == expected


def test_or_and():
    assert search(ROWS, "高橋　斎藤") == [0, 1]           # 既定は OR。全角の空白でも区切る
    assert search(ROWS, "高橋 千代田", "AND") == [0]
    assert search(ROWS, "高橋 斎藤", "AND") == []
    assert Query("  ").empty and search(ROWS, "") == [0, 1, 2, 3]


def test_ivs_is_ignored():
    assert normalize("葛\U000E0100飾") == normalize("葛飾")


def test_dates():
    assert dates.parse_date("令和元年5月1日") == date(2019, 5, 1)
    assert dates.parse_date("Ｒ７．１．１") == date(2025, 1, 1)
    assert dates.parse_date("2025年1月1日") == date(2025, 1, 1)
    assert dates.parse_date("2025/2/30") is None and dates.parse_date("事件") is None
    assert dates.to_wareki(date(2019, 4, 30)) == "H31.4.30"
    assert dates.to_wareki(date(2019, 5, 1)) == "R1.5.1"
    assert dates.normalize_date_text("S55.4.1") == "1980-04-01"
    assert dates.display("2025-01-01") == "R7.1.1" and dates.display("不明") == "不明"
    with pytest.raises(ValueError):
        dates.normalize_date_text("あした")


DATE_ROWS = [
    ["2024-09-01"],            # 0 VA Case の日付の欄（共有データの形）
    ["2024-11-05"],            # 1
    ["2024/9/1に電話"],        # 2
    ["2024/9/10に電話"],       # 3
    ["R6.9.1"],                # 4
    ["R6.9.10"],               # 5
    ["R6.9.17に電話"],         # 6
    ["202409011030"],          # 7 VA Filing の日時
    ["20240901"],              # 8 VA Receipt の日時
    ["2024-09-01 10:30"],      # 9 VA Call の日時
    ["2024-09-01 10:30:15"],   # 10 VA Filing・VA Receipt の保管日時
    ["12024/9/1"],             # 11 前に数字が続く（日付ではない）
    ["令和6年9月1日付けの通知"],  # 12 長い書き方
    ["2024年9月1日"],          # 13
    ["2024/09/01に受付"],      # 14 月・日に0を付けた書き方
    ["2024090110301"],         # 15 13桁の数字（日付ではない）
    ["202409012530"],          # 16 12桁でも、時刻が読めない（日付ではない）
]


SEPT_1 = [0, 2, 4, 7, 8, 9, 10, 12, 13, 14]


@pytest.mark.parametrize("word, expected", [
    # 書き方を問わず同じ日に当たり、後ろに数字が続く別の日付に当たらない（2026-12-15 班長決定「案B」。それまでは
    # 3・5・6 にも当たり、7・8 は「2024-09-01」でだけ、9・10・12・13・14 は当たらなかった）
    ("2024/9/1", SEPT_1),
    ("R6.9.1", SEPT_1),
    ("Ｒ６．９．１", SEPT_1),
    ("2024-09-01", SEPT_1),
    ("令和6年9月1日", SEPT_1),
    ("2024/9/10", [3, 5]),                # R6.9.10 は同じ日
    ("R6.9.17", [6]),
    # 「-」を除いて比べない（それまでは「2024-1-1」が「202411」になり、2024-11-05 にも当たった）
    ("2024-1-1", []),
    ("2024-11-5", [1]),
])
def test_date_terms_do_not_hit_other_dates(word, expected):
    assert search(DATE_ROWS, word) == expected


def test_date_terms_in_text_and_lines():
    rows = [["甲1号証（R6.9.1付け）"], ["2024-09-01\n2024-11-05"], ["受付 ２０２４－９－１"], ["2024ー9ー1"]]
    assert search(rows, "2024-9-1") == [0, 1, 2, 3]   # 文の中の和暦・全角・長音で書いた値も、どの行の日付も見つかる
    assert search(rows, "R6.9.1") == [0, 1, 2, 3]
    assert search(rows, "2024-1-1") == []              # 2024-11-05 に当たらない


def test_not_dates_are_unchanged():
    """日付として読めない語、明治より前の年に読める語（電話番号の途中など）は、直す前と同じく、ふつうの語として探す。"""
    rows = [["0466-12-3456"], ["千代田1234-5-67"], ["2024/9/10に電話"], ["046612345"]]
    assert search(rows, "0466-12-3") == [0, 3]         # ハイフンを除いて比べる（直す前と同じ）
    assert search(rows, "1234-5-6") == [0, 1]         # 「123456」として比べる（直す前と同じ）
    # 数字だけの語は、日付として読まず、ふつうの語として探す（直す前と同じ。VAサーチも同じ）
    assert search([["2024-09-01"], ["2024090110301"], ["R6.9.1"]], "20240901") == [0, 1]


def test_partial_date_terms():
    """年のない形・年月の形も、前後に数字が続く所には当てない（VAサーチ Ver213 に合わせた。2026-12-15）。"""
    rows = [["2024/9/1に電話"], ["2024/9/10に電話"], ["2024/09/10"], ["持分1/20"], ["令和6年9月1日"], ["令和6年10月1日"]]
    assert search(rows, "9/1") == [0]                  # 2024/9/10 に当てない
    assert search(rows, "9/10") == [1, 2]              # 頭に「0」を付けた 09/10 には当てる
    assert search(rows, "2024/9") == [0, 1]
    assert search(rows, "9月1日") == [4]
    assert search(rows, "令和6年1月") == []            # 令和6年10月 に当てない（それまでは「令和6年1」で当たった）
    assert search(rows, "1/2") == []                   # 持分1/20 に当てない
    assert search(rows, "13/1") == [] and search(rows, "1/2", "AND") == []


def test_date_terms_with_and_or():
    rows = [["高橋一郎", "2024-09-01"], ["高橋二郎", "2024-09-10"], ["齋藤花子", "2024-09-01"]]
    assert search(rows, "高橋 2024/9/1", "AND") == [0]
    assert search(rows, "高橋 2024/9/1") == [0, 1, 2]
    assert search(rows, "斎藤 R6.9.10", "AND") == []


def test_dates_one_per_line():
    """1行に1つずつ日付を入れた欄（何人かの生年月日。2026-11-12）も、どの行の日付でも当たる。"""
    rows = [["甲野太郎\n甲野花子", "1975-04-01\n1977-06-03"], ["乙山次郎", "1980-01-01"]]
    assert search(rows, "S52.6.3") == [0] and search(rows, "1975/4/1") == [0] and search(rows, "S55.1.1") == [1]
