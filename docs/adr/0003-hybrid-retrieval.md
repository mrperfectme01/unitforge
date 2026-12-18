# ADR 0003: Call graph first, vectors second

**Status:** accepted

**Context.** To test a function, the writer most needs what that function calls, how it is called, and how to build
its object. Embedding similarity finds code that *looks* similar, which is often not that.

**Decision.** Retrieval returns the owner's constructor, the callees and the callers (from the AST call graph)
first, and fills the rest by vector similarity. Embeddings are feature-hashed identifier sub-tokens: deterministic,
offline, no model download. They are stored in pgvector in deployments and in numpy locally.

**Consequences.** The context is precise for the usual case. Hashed embeddings are weaker than learned code
embeddings. Swapping in a learned model only touches `store.embed`.
