from dataclasses import dataclass
from hashlib import blake2s


@dataclass(frozen=True)
class Grid:
    width: int
    depth: int
    seed: int

    def locations(self, reason: str):
        for row in range(self.depth):
            key = self.seed.to_bytes(4, "big") + row.to_bytes(4, "big")
            digest = blake2s(reason.encode("ascii"), key=key, digest_size=8).digest()
            yield row, int.from_bytes(digest, "big") % self.width

    def empty(self) -> list[list[int]]:
        return [[0] * self.width for _ in range(self.depth)]


def build(grid: Grid, counts: list[tuple[str, int]]) -> list[list[int]]:
    sketch = grid.empty()
    for code, count in counts:
        for row, cell in grid.locations(code):
            sketch[row][cell] += count
    return sketch


def estimate(grid: Grid, buckets: list[list[int]], code: str) -> int:
    return min(buckets[row][cell] for row, cell in grid.locations(code))


def fingerprint(buckets: list[list[int]]) -> str:
    data = b"".join(count.to_bytes(8, "big") for row in buckets for count in row)
    return blake2s(data).hexdigest()
