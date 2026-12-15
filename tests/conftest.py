"""共通部品の試験の道具。

氏名などはすべて架空のもの（CLAUDE.md の4：実データは使わない）。
設定と誤りの記録は、試験ごとの一時フォルダに置く（班長の %APPDATA%\\VA Case に書かない。標準 02「テスト」）。
画面（Tk）は、試験の全体で1つだけ作る（tk_root）。Windows の Python では、Tk を作り直すと、まれに初期化に失敗する
（2026-11-19 に、試験のファイルごとに作っていたときに「Can't find a usable init.tcl」「invalid command name
"tcl_findLibrary"」で、画面の試験が飛ばされたり、落ちたりした）。

Tk は、Windows の標準入出力のハンドルを、NUL に差し替えてから作る（_tcl_std_handles）。2026-12-15 に、試験の全体を
流すと、1割ほどの回で「invalid command name "tk_focusNext"」で画面の試験が落ちた。わけは次のとおり。
  - Tcl は、作られたときの標準入出力のハンドルで stdin・stdout・stderr の channel を作り、ハンドルの番号を覚える。
  - pytest は、出力を取り込むために、試験の前後で fd 0〜2 を差し替える（os.dup2）。そのたびに、それまでのハンドルが
    閉じられ、Tcl の覚えた番号は、閉じられたハンドルの番号になる。
  - Windows は、閉じたハンドルの番号を、次に開くファイルに使い回す。Tcl は、開いたファイルのハンドルの番号が、覚えて
    いる channel と同じだと、エラーの文を出さずに open を失敗させる（または、その channel を返す）。
  - Tk の部品（tk_focusNext など）は、初めて使うときに、索引（tclIndex）とその本体を open で読む。ここで失敗すると、
    Tcl は索引を読み直さないため、それ以後、その部品はすべて「invalid command name」になる。
  11/19 の初期化の失敗も、2つ目の Tk が init.tcl などを開くときに、同じことが起きたものと考えられる。
NUL のハンドルは Tcl に渡したままにし、試験の側では閉じない（pytest にも閉じられないので、番号が使い回されない）。
pytest の出力の取り込みを外した（-s）ときと、試験の外では起きない。配る exe では起きない（試験の道具だけの問題）。
"""
import contextlib
import gc
import sys
import tkinter as tk

import pytest

from va_case.common.identity import Identity
from va_case.common.master import Table, create_master
from va_case.common.store import SharedStore

SCHEMA = {"事件": ["事件番号", "事件呼名", "相手方氏名"]}
TOOL = "VA Case"

ALICE = Identity("yamada", "PC-A")     # 架空の利用者
BOB = Identity("suzuki", "PC-B")


def sample_tables():
    return {"事件": Table(SCHEMA["事件"], [
        ["101", "甲野太郎（貸金）", "乙山次郎\n丙川三郎"],   # 複数の相手方は改行で区切る（現行と同じ）
        ["201", "丁田花子（離婚）", "丁田一郎"],
    ])}


class Clock:
    """sleep の代わり。待った秒数を数え、待つたびに呼ぶ関数（同期の遅れの間に起きることの再現）を受け付ける。"""

    def __init__(self):
        self.waited = 0.0
        self.hooks = []

    def __call__(self, seconds):
        self.waited += seconds
        if self.hooks:
            self.hooks.pop(0)()


@pytest.fixture
def shared(tmp_path):
    folder = tmp_path / "共有"
    folder.mkdir()
    path = folder / "VA_Case.json"
    create_master(path, TOOL, sample_tables(), ALICE)
    return path


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def make_store(shared, clock):
    def _make(identity, path=None, schema=SCHEMA):
        return SharedStore(path or shared, TOOL, schema, identity=identity, sleep=clock)
    return _make


@pytest.fixture(autouse=True)
def _config_dir(tmp_path_factory, monkeypatch):
    """設定と誤りの記録の置き場所（%APPDATA%\\VA Case）を、試験ごとの一時フォルダに差し替える。"""
    folder = tmp_path_factory.mktemp("appdata")
    monkeypatch.setenv("APPDATA", str(folder))
    return folder


@contextlib.contextmanager
def _tcl_std_handles():
    """この中で作った Tcl の stdin・stdout・stderr を、試験の間ずっと開いている NUL のハンドルにする（冒頭の注記）。

    Windows の標準入出力のハンドルを、NUL を開いた新しいハンドル（3つとも別のもの）に差し替え、抜けるときに戻す。"""
    if sys.platform != "win32":
        yield
        return
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetStdHandle.argtypes = [wintypes.DWORD]
    k32.GetStdHandle.restype = wintypes.HANDLE
    k32.SetStdHandle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
    k32.SetStdHandle.restype = wintypes.BOOL
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    generic_read, generic_write = 0x80000000, 0x40000000
    share = 0x1 | 0x2                                   # FILE_SHARE_READ | FILE_SHARE_WRITE
    open_existing = 3
    invalid = wintypes.HANDLE(-1).value
    kinds = [wintypes.DWORD(-10).value, wintypes.DWORD(-11).value, wintypes.DWORD(-12).value]   # 入力・出力・エラー
    saved = [k32.GetStdHandle(k) for k in kinds]
    for kind in kinds:
        handle = k32.CreateFileW("NUL", generic_read | generic_write, share, None, open_existing, 0, None)
        if handle in (None, invalid):
            raise OSError(ctypes.get_last_error(), "NUL を開けませんでした")
        k32.SetStdHandle(kind, handle)                  # このハンドルは Tcl のものになる。試験の側では閉じない
    try:
        yield
    finally:
        for kind, handle in zip(kinds, saved):
            k32.SetStdHandle(kind, handle)


def _tcl_autoload_state(r):
    """Tk の部品を読み込む仕組み（autoload）の状態。読み込めなかったときに、わけを調べるため。"""
    return {name: r.tk.eval(script) for name, script in [
        ("auto_index(tk_focusNext)", "info exists ::auto_index(tk_focusNext)"),
        ("auto_index の数", "array size ::auto_index"),
        ("auto_oldpath", "if {[info exists ::tcl::auto_oldpath]} {set ::tcl::auto_oldpath}"),
        ("auto_path", "set ::auto_path"),
        ("chan names", "chan names"),
    ]}


@pytest.fixture(scope="session")
def tk_root():
    """試験の全体で1つの Tk。各試験のファイルの root の fixture が使い、終わりに reset_root で片付ける。"""
    try:
        with _tcl_std_handles():
            r = tk.Tk()
    except tk.TclError as e:
        pytest.skip(f"画面がない環境（{e}）")
    # Tk の部品の索引を、ここで読む。読めなければ、画面の試験を始めない（後の試験が、わけの分からない形で落ちないように）
    if r.tk.eval("auto_load tk_focusNext") != "1":
        state = _tcl_autoload_state(r)
        r.destroy()
        pytest.fail(f"Tk の部品（tk_focusNext）を読み込めませんでした。Tcl の状態：{state}")
    from va_case.common.ui import theme
    theme.apply_theme(r)
    r.withdraw()
    yield r
    r.destroy()
    gc.collect()


def reset_root(r):
    """1つの試験のファイルが終わったら、作った部品と、右クリックのメニューの割り当てを片付け、隠す。"""
    from va_case.common.ui import text_menu
    for w in r.winfo_children():
        try:
            w.destroy()
        except tk.TclError:
            pass
    for cls in text_menu.CLASSES:
        r.unbind_class(cls, "<Button-3>")
    r.withdraw()
    r.geometry("")
    r.update_idletasks()
    gc.collect()
