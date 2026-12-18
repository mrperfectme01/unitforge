"""Shopping cart."""


class Cart:
    def __init__(self):
        self.items = {}

    def add(self, sku: str, qty: int = 1) -> int:
        if qty <= 0:
            raise ValueError("qty must be positive")
        self.items[sku] = self.items.get(sku, 0) + qty
        return self.items[sku]

    def remove(self, sku: str, qty: int = 1) -> int:
        if sku not in self.items:
            raise KeyError(sku)
        left = self.items[sku] - qty
        if left <= 0:
            del self.items[sku]
            return 0
        self.items[sku] = left
        return left

    def total_items(self) -> int:
        return sum(self.items.values())
