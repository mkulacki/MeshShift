"""Lower the triangle count without losing geometry.

Quadric edge collapse (Garland–Heckbert) in vectorised passes: each pass
prices every edge, picks a set of cheapest edges whose neighbourhoods don't
touch, checks them (manifold link, no flipped or needle triangles) and
collapses them all at once.

The quadrics are *unweighted* unit planes, so a collapse's cost bounds the
squared distance of the new vertex to every original plane it absorbed:
``cost <= max_error**2`` keeps it within ``max_error`` of the surface it
replaces. The other direction is checked explicitly: every original vertex
belongs to one current vertex, and a collapse must keep the original
vertices of both its ends within ``max_error`` of the new triangles around
it. Sharp edges survive by themselves (moving a vertex off a crease is
expensive from both sides). Open boundaries get extra planes perpendicular
to their faces, so they keep their outline; a vertex is collapsed onto a
boundary, never off it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.sparse import csr_matrix

from ..progress import Progress, ProgressCallback

# A new triangle must keep its normal within ~78 degrees of the old one.
FLIP_COS = 0.2
# Triangle quality 4*sqrt(3)*area / sum(edge^2): 1 equilateral, 0 degenerate.
MIN_QUALITY = 0.01
# Boundary planes count this much more than surface planes.
BOUNDARY_WEIGHT = 10.0
# Pull towards the edge midpoint where the quadric has no unique minimum.
REGULARISATION = 1e-3
MAX_PASSES = 200
# Stop once two passes in a row remove less than this share of the faces.
MIN_PASS_GAIN = 0.002
SELECTION_ROUNDS = 8
PASS_PERCENTILE = 50
# Costs closer than this (times the median edge length) count as equal.
TIE_RESOLUTION = 1e-4
MAX_SELECTION_ROUNDS = 64  # while nothing passed yet


@dataclass
class DecimateResult:
    vertices: np.ndarray
    faces: np.ndarray
    faces_before: int
    passes: int
    # False when the error limit (or folding triangles) stopped it first.
    reached_target: bool


def decimate(vertices: np.ndarray, faces: np.ndarray, target_faces: int | None = None,
             max_error: float | None = None,
             progress: ProgressCallback | None = None) -> DecimateResult:
    """Collapse edges until ``target_faces`` is reached or no edge stays
    within ``max_error`` (either may be None, not both)."""
    if target_faces is None and max_error is None:
        raise ValueError("Give a target triangle count, a maximum error or both")
    report = Progress(progress)
    V = np.array(vertices, dtype=float)
    F = np.array(faces, dtype=np.int64)
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]
    start = len(F)
    target = max(int(target_faces), 4) if target_faces is not None else 4
    limit = np.inf if max_error is None else float(max_error) ** 2
    Q = _initial_quadrics(V, F)
    # Original vertices and the current vertex each one belongs to.
    tracked = _Tracked(V.copy(), np.arange(len(V))) if max_error is not None else None

    passes = 0
    slow = 0
    while len(F) > target and passes < MAX_PASSES:
        passes += 1
        before = len(F)
        V, F, Q, collapsed = _collapse_pass(V, F, Q, tracked, len(F) - target, limit)
        if collapsed == 0:
            break
        # The last few collapses aren't worth a pass each.
        slow = slow + 1 if before - len(F) < MIN_PASS_GAIN * before else 0
        if slow >= 2:
            break
        done = (start - len(F)) / max(start - target, 1)
        report(done, f"Reducing: {len(F):,} triangles")
    report(1.0, f"{len(F):,} triangles")
    return DecimateResult(V, F, start, passes, len(F) <= target)


@dataclass
class _Tracked:
    points: np.ndarray
    owner: np.ndarray  # current vertex per point, -1 once its faces are gone

    def by_vertex(self, n: int):
        """Point indices sorted by owner, and each vertex's slice of them."""
        valid = self.owner >= 0
        order = np.nonzero(valid)[0]
        order = order[np.argsort(self.owner[order], kind="stable")]
        counts = np.bincount(self.owner[valid], minlength=n)
        return order, np.cumsum(counts) - counts, counts


# --------------------------------------------------------------- quadrics


def _plane_quadrics(normals: np.ndarray, points: np.ndarray, weight=1.0) -> np.ndarray:
    """(k, 4, 4) quadrics p p^T of the planes n.x + d = 0."""
    p = np.concatenate([normals, -(normals * points).sum(axis=1, keepdims=True)], axis=1)
    return weight * p[:, :, None] * p[:, None, :]


def _scatter(n: int, index: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Sum (k, 4, 4) values into n quadrics by index (bincount per entry)."""
    flat = values.reshape(len(values), 16)
    out = np.empty((n, 16))
    for j in range(16):
        out[:, j] = np.bincount(index, flat[:, j], minlength=n)
    return out.reshape(n, 4, 4)


def _initial_quadrics(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    n = len(V)
    tri = V[F]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(normals, axis=1)
    ok = length > 0
    normals[ok] /= length[ok, None]
    normals[~ok] = 0.0  # degenerate faces have no plane
    K = _plane_quadrics(normals, tri[:, 0])
    Q = _scatter(n, F.ravel(), np.repeat(K, 3, axis=0))

    # Boundary edges: a plane through the edge, perpendicular to its face.
    edges, face_of, count = _edges(F, n)
    boundary = count == 1
    if boundary.any():
        a, b = edges[boundary, 0], edges[boundary, 1]
        f = face_of[boundary]
        side = np.cross(V[b] - V[a], normals[f])
        length = np.linalg.norm(side, axis=1)
        good = length > 0
        side[good] /= length[good, None]
        side[~good] = 0.0
        K = _plane_quadrics(side, V[a], BOUNDARY_WEIGHT)
        Q += _scatter(n, np.concatenate([a, b]), np.concatenate([K, K]))
    return Q


# ------------------------------------------------------------------- edges


def _edges(F: np.ndarray, n: int):
    """Unique edges (a < b), one face of each, and how many faces use it."""
    pairs = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    pairs.sort(axis=1)
    key = pairs[:, 0] * n + pairs[:, 1]
    unique, first, count = np.unique(key, return_index=True, return_counts=True)
    edges = np.stack([unique // n, unique % n], axis=1)
    return edges, first % len(F), count


def _expand(starts: np.ndarray, counts: np.ndarray):
    """Concatenated ranges ``starts[i] : starts[i] + counts[i]`` and the
    group ``i`` of each element."""
    group = np.repeat(np.arange(len(counts)), counts)
    within = np.arange(int(counts.sum())) - np.repeat(np.cumsum(counts) - counts, counts)
    return np.repeat(starts, counts) + within, group


def _collapse_pass(V, F, Q, tracked: _Tracked | None, budget: int, limit: float):
    n = len(V)
    edges, _, count = _edges(F, n)
    boundary_vertex = np.zeros(n, bool)
    boundary_vertex[edges[count == 1].ravel()] = True
    locked = np.zeros(n, bool)
    locked[edges[count > 2].ravel()] = True  # non-manifold: leave alone

    a, b = edges[:, 0], edges[:, 1]
    is_boundary_edge = count == 1
    ok = ~locked[a] & ~locked[b] & (count <= 2)
    # Two boundary vertices joined across the surface would pinch it.
    ok &= ~(boundary_vertex[a] & boundary_vertex[b] & ~is_boundary_edge)
    # Keep the boundary vertex: swap so that a is the one that stays.
    swap = boundary_vertex[b] & ~boundary_vertex[a]
    a, b = np.where(swap, b, a), np.where(swap, a, b)
    a, b, is_boundary_edge = a[ok], b[ok], is_boundary_edge[ok]
    if len(a) == 0:
        return V, F, Q, 0

    Qe = Q[a] + Q[b]
    # The quadric's minimum (regularised, so slightly off a crease), the two
    # ends and the midpoint: the cheapest wins, so creases and corners keep
    # their vertices exactly.
    candidates = np.stack([_optimal(Qe, V[a], V[b]), V[a], V[b], 0.5 * (V[a] + V[b])], axis=1)
    h = np.concatenate([candidates, np.ones((len(a), 4, 1))], axis=2)
    costs = np.einsum("kci,kij,kcj->kc", h, Qe, h)
    onto_a = boundary_vertex[a] & ~is_boundary_edge
    costs[onto_a] = np.inf
    costs[onto_a, 1] = np.einsum("ki,kij,kj->k", h[onto_a, 1], Qe[onto_a], h[onto_a, 1])
    best = np.argmin(costs, axis=1)
    position = candidates[np.arange(len(a)), best]
    cost = np.maximum(costs[np.arange(len(a)), best], 0.0)
    # Only the cheaper part of the edges in one pass: a local minimum can
    # still be expensive, and the next pass prices its area afresh.
    keep = cost <= min(limit, np.percentile(cost, PASS_PERCENTILE))
    a, b, position, cost, is_boundary_edge = (a[keep], b[keep], position[keep], cost[keep],
                                              is_boundary_edge[keep])
    if len(a) == 0:
        return V, F, Q, 0

    # The cheapest edges often fail the checks (a needle, a fold); they mustn't
    # block their neighbourhood, so pick again without them. Accepted edges
    # rank first and keep blocking theirs.
    # Rank by cost; near-equal costs (flat areas: all zero) in random order.
    # Ties broken by index would follow the mesh's order, which leaves few
    # local minima for the independent set.
    step = TIE_RESOLUTION * float(np.median(np.linalg.norm(V[a] - V[b], axis=1)))
    level = np.floor(np.sqrt(cost) / max(step, 1e-300))
    shuffle = np.random.default_rng(len(F)).random(len(a))
    rank = np.empty(len(a), np.int64)
    rank[np.lexsort((shuffle, level))] = np.arange(len(a))
    adjacency = _adjacency(edges, n)
    owned = tracked.by_vertex(n) if tracked is not None else None
    accepted = np.zeros(len(a), bool)
    out = np.zeros(len(a), bool)  # failed, or next to an accepted collapse
    for round_ in range(MAX_SELECTION_ROUNDS):
        if round_ >= SELECTION_ROUNDS and accepted.any():
            break
        pool = np.nonzero(~out)[0]
        if len(pool) == 0:
            break
        chosen = pool[_independent(a[pool], b[pool], rank[pool], F, n)]
        valid = (_link_ok(a[chosen], b[chosen], is_boundary_edge[chosen], adjacency)
                 & _faces_ok(a[chosen], b[chosen], position[chosen], V, F, limit, tracked,
                             owned))
        accepted[chosen[valid]] = True
        out[chosen] = True
        # A face may hold vertices of one collapse only: block the edges
        # reaching into the faces around the accepted ones.
        ends = np.zeros(n, bool)
        ends[a[chosen[valid]]] = True
        ends[b[chosen[valid]]] = True
        near = np.zeros(n, bool)
        near[F[ends[F].any(axis=1)].ravel()] = True
        out |= near[a] | near[b]
    a, b, position, cost, is_boundary_edge = (a[accepted], b[accepted], position[accepted],
                                              cost[accepted], is_boundary_edge[accepted])
    if len(a) == 0:
        return V, F, Q, 0

    # Don't overshoot the target: cheapest first, an interior edge frees 2 faces.
    freed = np.where(is_boundary_edge, 1, 2)
    order = np.argsort(cost, kind="stable")
    take = order[np.cumsum(freed[order]) - freed[order] < budget]
    a, b, position = a[take], b[take], position[take]

    V = V.copy()
    V[a] = position
    Q = Q.copy()
    Q[a] += Q[b]
    remap = np.arange(n)
    remap[b] = a
    F = remap[F]
    F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])]

    used = np.nonzero(np.bincount(F.ravel(), minlength=n))[0]
    index = np.full(n, -1)
    index[used] = np.arange(len(used))
    if tracked is not None:
        valid = tracked.owner >= 0
        tracked.owner[valid] = index[remap[tracked.owner[valid]]]
    return V[used], index[F], Q[used], len(a)


def _optimal(Qe: np.ndarray, pa: np.ndarray, pb: np.ndarray) -> np.ndarray:
    """Minimum of each quadric, regularised towards the edge midpoint."""
    A = Qe[:, :3, :3]
    rhs = -Qe[:, :3, 3]
    mid = 0.5 * (pa + pb)
    lam = REGULARISATION * np.trace(A, axis1=1, axis2=2)[:, None] / 3.0 + 1e-12
    A = A + lam[:, :, None] * np.eye(3)
    rhs = rhs + lam * mid
    # Cramer's rule: much faster than a batched LAPACK solve of 3 x 3 systems.
    c0 = np.cross(A[:, 1], A[:, 2])
    c1 = np.cross(A[:, 2], A[:, 0])
    c2 = np.cross(A[:, 0], A[:, 1])
    det = (A[:, 0] * c0).sum(axis=1)
    x = (c0 * rhs[:, :1] + c1 * rhs[:, 1:2] + c2 * rhs[:, 2:]) / det[:, None]
    return np.where(np.isfinite(x), x, mid)


def _independent(a, b, rank, F, n) -> np.ndarray:
    """Edges ranked first within every face around them, so no face holds
    vertices of two chosen edges (``rank`` is unique)."""
    big = np.iinfo(np.int64).max
    vmin = np.full(n, big)
    np.minimum.at(vmin, a, rank)
    np.minimum.at(vmin, b, rank)
    fmin = vmin[F].min(axis=1)
    ring = np.full(n, big)
    np.minimum.at(ring, F.ravel(), np.repeat(fmin, 3))
    return rank == np.minimum(ring[a], ring[b])


def _adjacency(edges, n) -> csr_matrix:
    ones = np.ones(len(edges))
    adj = csr_matrix((ones, (edges[:, 0], edges[:, 1])), shape=(n, n))
    return (adj + adj.T).tocsr()


def _link_ok(a, b, is_boundary_edge, adj) -> np.ndarray:
    """Manifold link condition: the two ends share exactly the vertices
    opposite the edge (2 inside, 1 on a boundary)."""
    common = np.asarray(adj[a].multiply(adj[b]).sum(axis=1)).ravel()
    return common == np.where(is_boundary_edge, 1, 2)


def _faces_ok(a, b, position, V, F, limit: float = np.inf, tracked: _Tracked | None = None,
              owned=None) -> np.ndarray:
    """No face around a collapse flips or turns into a needle, and the
    original vertices of both ends stay within the error of the new
    triangles (the quadric only bounds the new vertex)."""
    n = len(V)
    owner = np.full(n, -1)
    owner[a] = np.arange(len(a))
    owner[b] = np.arange(len(a))
    edge_of = owner[F]  # (m, 3): which collapse touches each corner
    touched = (edge_of >= 0).any(axis=1)
    fi = np.nonzero(touched)[0]
    e = edge_of[fi].max(axis=1)  # independent set: one collapse per face
    tri = F[fi]
    moving = (tri == a[e, None]) | (tri == b[e, None])
    gone = moving.sum(axis=1) == 2  # the faces on the edge itself disappear
    old = V[tri]
    new = np.where(moving[:, :, None], position[e, None, :], old)

    def normal(t):
        return np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])

    n_old, n_new = normal(old), normal(new)
    len_old = np.linalg.norm(n_old, axis=1)
    len_new = np.linalg.norm(n_new, axis=1)
    cos = (n_old * n_new).sum(axis=1) / np.maximum(len_old * len_new, 1e-300)
    sq = ((new[:, [1, 2, 0]] - new) ** 2).sum(axis=(1, 2))
    quality = 2.0 * np.sqrt(3.0) * len_new / np.maximum(sq, 1e-300)
    sq_old = ((old[:, [1, 2, 0]] - old) ** 2).sum(axis=(1, 2))
    quality_old = 2.0 * np.sqrt(3.0) * len_old / np.maximum(sq_old, 1e-300)
    bad = ~gone & ((cos < FLIP_COS) | (quality < np.minimum(MIN_QUALITY, quality_old)))
    failed = np.bincount(e[bad], minlength=len(a)) > 0
    if tracked is not None:
        failed |= _too_far(a, b, e[~gone], new[~gone], tracked, owned, limit)
    return ~failed


def _too_far(a, b, fan_edge, fan, tracked: _Tracked, owned, limit: float) -> np.ndarray:
    """Collapses leaving one of their ends' original vertices farther than
    the limit from every new triangle around them."""
    k = len(a)
    order, starts, counts = owned
    ends = np.concatenate([a, b])
    slots, group = _expand(starts[ends], counts[ends])
    point_edge = np.concatenate([np.arange(k), np.arange(k)])[group]
    points = tracked.points[order[slots]]

    face_order = np.argsort(fan_edge, kind="stable")
    face_counts = np.bincount(fan_edge, minlength=k)
    face_starts = np.cumsum(face_counts) - face_counts
    pair_face, pair_point = _expand(face_starts[point_edge], face_counts[point_edge])
    d2 = _point_triangle_sq(points[pair_point], fan[face_order[pair_face]])
    nearest = np.full(len(points), np.inf)
    np.minimum.at(nearest, pair_point, d2)
    worst = np.zeros(k)
    np.maximum.at(worst, point_edge, nearest)
    return worst > limit


def _point_triangle_sq(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Squared distance of each point to its triangle (Ericson's regions)."""
    A, B, C = tri[:, 0], tri[:, 1], tri[:, 2]
    ab, ac, ap = B - A, C - A, p - A

    def dot(u, v):
        return (u * v).sum(axis=1)

    d1, d2 = dot(ab, ap), dot(ac, ap)
    bp = p - B
    d3, d4 = dot(ab, bp), dot(ac, bp)
    cp = p - C
    d5, d6 = dot(ab, cp), dot(ac, cp)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    denom = va + vb + vc
    with np.errstate(divide="ignore", invalid="ignore"):
        v = vb / denom
        w = vc / denom
        closest = A + ab * v[:, None] + ac * w[:, None]  # inside the face
        t_ab = d1 / (d1 - d3)
        t_ac = d2 / (d2 - d6)
        t_bc = (d4 - d3) / ((d4 - d3) + (d5 - d6))
    regions = [
        ((d1 <= 0) & (d2 <= 0), A),
        ((d3 >= 0) & (d4 <= d3), B),
        ((d6 >= 0) & (d5 <= d6), C),
        ((vc <= 0) & (d1 >= 0) & (d3 <= 0), A + ab * t_ab[:, None]),
        ((vb <= 0) & (d2 >= 0) & (d6 <= 0), A + ac * t_ac[:, None]),
        ((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), B + (C - B) * t_bc[:, None]),
    ]
    for mask, point in reversed(regions):  # the first matching region wins
        closest = np.where(mask[:, None], point, closest)
    closest = np.where(np.isfinite(closest), closest, A)  # degenerate triangles
    return ((p - closest) ** 2).sum(axis=1)
