from conftest import ROOT

from unitforge.diff import parse_unified_diff


def test_example_diff():
    changes = {c.path: c for c in parse_unified_diff((ROOT / "examples" / "shop.diff").read_text())}
    assert set(changes) == {"java/Inventory.java", "shop/cart.py", "shop/pricing.py"}
    assert 11 in changes["shop/pricing.py"].added_lines  # def apply_discount
    assert changes["java/Inventory.java"].lang == "java"


def test_multifile_without_git_headers_and_markers():
    d = (
        "--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n\\ No newline at end of file\n"
        "--- a/y.py\n+++ b/y.py\n@@ -0,0 +1,2 @@\n+one\n+two\n"
    )
    out = {c.path: sorted(c.added_lines) for c in parse_unified_diff(d)}
    assert out == {"x.py": [2], "y.py": [1, 2]}


def test_deleted_and_binary_files_are_dropped():
    d = (
        "diff --git a/gone.py b/gone.py\ndeleted file mode 100644\n--- a/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
        "diff --git a/img.png b/img.png\nBinary files a/img.png and b/img.png differ\n"
    )
    assert parse_unified_diff(d) == []


def test_blank_context_line_without_space():
    d = "+++ b/z.py\n@@ -1,3 +1,4 @@\n a\n\n+new\n c\n"
    assert sorted(parse_unified_diff(d)[0].added_lines) == [3]


def test_lines_starting_with_markers_inside_hunk():
    # an added line whose text starts with "++ " must not be read as a file header
    d = "+++ b/m.py\n@@ -1 +1,2 @@\n a\n+++ looks like a header\n"
    c = parse_unified_diff(d)[0]
    assert c.path == "m.py" and c.added_text == ["++ looks like a header"]
