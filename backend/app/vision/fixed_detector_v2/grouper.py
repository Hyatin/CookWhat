"""Group graph builder for V2 dataset pipeline.

Merges assets into atomic groups using union-find:
- same source_group_id
- same capture_session_id
- same original source asset (derived_from_asset_id)
- exact duplicate (same content_sha256)
- perceptual near-duplicate (pHash distance <= 6)

Groups must not span train/dev splits.
"""

from __future__ import annotations

from .hashing import hamming_distance


class UnionFind:
    """Union-Find (Disjoint Set) data structure."""

    def __init__(self):
        self._parent: dict[str, str] = {}
        self._rank: dict[str, int] = {}

    def find(self, x: str) -> str:
        if x not in self._parent:
            self._parent[x] = x
            self._rank[x] = 0
        if self._parent[x] != x:
            self._parent[x] = self.find(self._parent[x])
        return self._parent[x]

    def union(self, x: str, y: str) -> None:
        rx, ry = self.find(x), self.find(y)
        if rx == ry:
            return
        if self._rank[rx] < self._rank[ry]:
            rx, ry = ry, rx
        self._parent[ry] = rx
        if self._rank[rx] == self._rank[ry]:
            self._rank[rx] += 1

    def components(self) -> dict[str, list[str]]:
        """Return all connected components as {root: [members]}."""
        result: dict[str, list[str]] = {}
        for x in self._parent:
            root = self.find(x)
            result.setdefault(root, []).append(x)
        return result


def build_groups(
    assets: list,
    phash_threshold: int = 6,
) -> dict[str, str]:
    """Build group assignments for all assets.

    Returns: {asset_id: group_id} where group_id is the root of the union-find component.
    """
    uf = UnionFind()

    # Index by various grouping keys
    by_source_group: dict[str, list[str]] = {}
    by_capture_session: dict[str, list[str]] = {}
    by_content_hash: dict[str, list[str]] = {}
    by_derived_from: dict[str, list[str]] = {}

    for asset in assets:
        aid = asset.asset_id
        uf.find(aid)  # Ensure all assets are in the UF

        prov = asset.provenance
        if prov:
            if prov.source_group_id:
                by_source_group.setdefault(prov.source_group_id, []).append(aid)
            if prov.capture_session_id:
                by_capture_session.setdefault(prov.capture_session_id, []).append(aid)
            if prov.content_sha256:
                by_content_hash.setdefault(prov.content_sha256, []).append(aid)
            if prov.derived_from_asset_id:
                by_derived_from.setdefault(prov.derived_from_asset_id, []).append(aid)

    # Union by source_group_id
    for group_members in by_source_group.values():
        for i in range(1, len(group_members)):
            uf.union(group_members[0], group_members[i])

    # Union by capture_session_id
    for session_members in by_capture_session.values():
        for i in range(1, len(session_members)):
            uf.union(session_members[0], session_members[i])

    # Union by exact duplicate (content_sha256)
    for hash_members in by_content_hash.values():
        for i in range(1, len(hash_members)):
            uf.union(hash_members[0], hash_members[i])

    # Union by derived_from_asset_id
    for derived_members in by_derived_from.values():
        for i in range(1, len(derived_members)):
            uf.union(derived_members[0], derived_members[i])

    # Union by perceptual near-duplicate (pHash)
    # Build pHash index for efficient comparison
    phash_list = []
    for asset in assets:
        if asset.provenance and asset.provenance.perceptual_hash:
            phash_list.append((asset.asset_id, asset.provenance.perceptual_hash))

    # Compare all pairs (O(n^2) but fine for our dataset size ~250)
    for i in range(len(phash_list)):
        for j in range(i + 1, len(phash_list)):
            aid_i, hash_i = phash_list[i]
            aid_j, hash_j = phash_list[j]
            if hamming_distance(hash_i, hash_j) <= phash_threshold:
                uf.union(aid_i, aid_j)

    # Extract group assignments
    result = {}
    for asset in assets:
        result[asset.asset_id] = uf.find(asset.asset_id)

    return result


def get_group_members(assets: list, phash_threshold: int = 6) -> dict[str, list[str]]:
    """Get all groups as {group_id: [asset_ids]}."""
    group_assignments = build_groups(assets, phash_threshold)
    groups: dict[str, list[str]] = {}
    for aid, gid in group_assignments.items():
        groups.setdefault(gid, []).append(aid)
    return groups
