from conftest import EXAMPLE

from unitforge.chunker import chunk_java, chunk_python, chunk_repo


def test_python_units_calls_and_kinds():
    chunks = {c.qualname: c for c in chunk_python("shop/cart.py", (EXAMPLE / "shop" / "cart.py").read_text())}
    assert {"Cart", "Cart.__init__", "Cart.add", "Cart.remove", "Cart.total_items"} <= set(chunks)
    assert chunks["Cart.__init__"].kind == "constructor"
    assert chunks["Cart.add"].params[1] == {"name": "qty", "type": "int", "default": "1"}
    assert "sum" in chunks["Cart.total_items"].calls


def test_python_static_and_async():
    src = "class A:\n    @staticmethod\n    def s(x: int) -> int:\n        return x\n\nasync def f(y):\n    return await g(y)\n"
    chunks = {c.qualname: c for c in chunk_python("a.py", src)}
    assert chunks["A.s"].is_static and chunks["A.s"].returns == "int"
    assert chunks["f"].kind == "function" and "g" in chunks["f"].calls


def test_java_tree_sitter():
    src = """package com.acme.store;

public class Price {
    private int secret() { return 1; }
    public Price(int base) { }
    public static double apply(double v, int pct) { return round(v * (100 - pct) / 100.0); }
    static class Inner { boolean ok(String s) { return s.isEmpty(); } }
}
"""
    chunks = {c.qualname: c for c in chunk_java("src/main/java/com/acme/store/Price.java", src)}
    assert "Price.secret" not in chunks  # private methods are not targets
    assert chunks["Price.Price"].kind == "constructor"
    a = chunks["Price.apply"]
    assert a.is_static and a.returns == "double" and a.package == "com.acme.store"
    assert [p["type"] for p in a.params] == ["double", "int"] and "round" in a.calls
    assert chunks["Price.Inner.ok"].owner == "Price.Inner"


def test_repo_skips_vendored_dirs(tmp_path):
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "x.py").write_text("def hidden(): pass\n")
    (tmp_path / "ok.py").write_text("def seen(): pass\n")
    assert [c.name for c in chunk_repo(tmp_path)] == ["seen"]
