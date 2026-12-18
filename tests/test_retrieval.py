from unitforge.chunker import chunk_python
from unitforge.store import InMemoryStore, Retriever, embed

SRC = """
def helper(x):
    return x * 2

def target(x):
    return helper(x) + 1

def caller():
    return target(3)

def unrelated_banana():
    return "banana"

class Box:
    def __init__(self, size):
        self.size = size
    def grow(self, by):
        return self.size + by
"""


def _setup():
    chunks = chunk_python("m.py", SRC)
    store = InMemoryStore()
    store.add(chunks)
    return chunks, Retriever(chunks, store)


def test_call_graph_first():
    chunks, r = _setup()
    t = next(c for c in chunks if c.name == "target").to_dict()
    hits = r.retrieve(t, k=3)
    assert [(h["name"], h["why"]) for h in hits[:2]] == [("helper", "callee"), ("caller", "caller")]


def test_constructor_for_methods():
    chunks, r = _setup()
    t = next(c for c in chunks if c.qualname == "Box.grow").to_dict()
    assert r.retrieve(t, k=2)[0]["qualname"] == "Box.__init__"


def test_embedding_is_normalised_and_deterministic():
    a, b = embed("def apply_discount(price, percent)"), embed("def apply_discount(price, percent)")
    assert abs(float(a @ a) - 1.0) < 1e-5 and float(a @ b) > 0.999
