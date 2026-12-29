# SPDX-License-Identifier: GPL-3.0-or-later
"""PS2 cloth simulation solver for character capes and fur (``FUN_005b0d30``).

The game pulls simulated vertices toward their skinned pose over a settle window
armed when a clip starts (``clip+0x19 == 2`` -> ``2 * u16(+0x1a)`` ticks) or when
the character's facing turns past ~7 degrees (``dot < 0.992``).
"""
import numpy as np

from .motion import TICKS_PER_FRAME

CONSTRAINT_ITERS = 4          # FUN_005b0d30: 4 sequential passes
CONSTRAINT_GAIN = 0.8         # FUN_005b09f8: 0x3f4ccccd


def settle_k(total_ticks, remaining_ticks, cloth_on=True):
    """Target pull factor ``DAT_005b3b50`` (``FUN_005b1128``). 1.0 snaps to target."""
    if cloth_on and total_ticks > 0:
        return (1.0 - max(0.0, float(remaining_ticks)) / float(total_ticks)) ** 2
    return 1.0


class ClothSim:
    """Exact per-tick simulation for one :class:`smd.ClothGroup`."""

    def __init__(self, group, vertex_count, gravity_on=True):
        self.group = group
        self.vertex_count = int(vertex_count)
        self.gravity_on = bool(gravity_on)
        self.pos = None
        self.vel = np.zeros((self.vertex_count, 3), float)
        self._verts = np.asarray(group.verts, int)
        self._pinned = np.asarray(group.pinned, bool)
        self._ca = np.asarray(group.ca, int)
        self._cb = np.asarray(group.cb, int)
        self._pa = np.asarray(group.pa, bool)
        self._pb = np.asarray(group.pb, bool)
        self._rest = np.asarray(group.rest, float)

    def reset(self, targets):
        self.pos = np.asarray(targets, float).copy()
        self.vel[:] = 0.0

    def step(self, targets, k=1.0, paused=False, timescale=1.0):
        """Advance one tick toward ``targets`` ([N, 3]) in game space (+Y down)."""
        t = np.asarray(targets, float)
        if self.pos is None:
            self.reset(t)
            return self.pos.copy()

        g = self.group
        pos, vel = self.pos, self.vel
        apply_gravity = self.gravity_on and not paused and timescale != 0.0

        # 1. Integrate (FUN_005b0b38)
        for v, pin in zip(self._verts, self._pinned):
            if pin:
                pos[v] = t[v]
            else:
                dv = vel[v].copy()
                if apply_gravity:
                    dv[1] += g.gravity
                old = pos[v].copy()
                pos[v] = old + dv
                vel[v] = (pos[v] - old) * g.damping

        # 2. Stretch-only Gauss-Seidel distance constraints (FUN_005b09f8)
        for _ in range(CONSTRAINT_ITERS):
            for a, b, pa, pb, rest in zip(self._ca, self._cb, self._pa, self._pb, self._rest):
                d = pos[a] - pos[b]
                length = float(np.sqrt(d @ d))
                if rest < length and length > 1e-12:
                    corr = d * ((1.0 / length) * ((length - rest) * CONSTRAINT_GAIN))
                    if not pa:
                        pos[a] = pos[a] - corr
                    if not pb:
                        pos[b] = pos[b] + corr

        # 3. Pull toward skinned target (FUN_005b0c50)
        f = max(float(k), float(g.blend))
        for v, pin in zip(self._verts, self._pinned):
            if not pin and f != 1.0:
                pos[v] = pos[v] + (t[v] - pos[v]) * f
            else:
                pos[v] = t[v]
        return pos.copy()


def simulate_sequence(group, targets_seq, cloth_flag=0, cloth_window=0,
                      gravity_on=True, force_window=None):
    """Run ``ClothSim`` over a sequence of per-frame target arrays ``[F, N, 3]``.

    Returns ``(positions [F, N, 3], k_values [F])``.
    """
    n_frames = len(targets_seq)
    if n_frames == 0:
        return np.zeros((0, 0, 3), float), np.zeros(0, float)
    total = int(force_window) if force_window is not None else (
        int(cloth_window) if cloth_flag == 2 else 0)
    sim = ClothSim(group, targets_seq[0].shape[0], gravity_on=gravity_on)
    sim.reset(targets_seq[0])
    out = np.empty_like(targets_seq, dtype=float)
    ks = np.empty(n_frames, dtype=float)
    remaining = total
    for i in range(n_frames):
        k = settle_k(total, remaining)
        ks[i] = k
        out[i] = sim.step(targets_seq[i], k)
        if remaining > 0:
            remaining -= 1
    return out, ks


def clip_offsets(part, skeleton, clip):
    """How far the cloth of a ``smd`` part hangs off its skinned pose while ``clip`` plays.

    Returns [frame, cloth vertex, xyz] up to the end of the settle window, or None when the
    part has no cloth or the clip opens no window. The offsets are in rest space: added to the
    rest positions, they are turned by the bones like the points themselves."""
    if clip.cloth_flag != 2 or clip.cloth_window <= 0 or not part.cloth_groups or not part.cloth_vertex_map:
        return None
    points = np.array(list(part.cloth_vertex_map.keys()), int)
    ids = np.array(list(part.cloth_vertex_map.values()), int)
    count = 1 + max(int(ids.max()), max(int(g.verts.max()) for g in part.cloth_groups))
    # When the window has run out, the pull is 1 and the cloth sits on its target.
    ticks = min(TICKS_PER_FRAME * (max(clip.frames, 1) - 1) + 1, clip.cloth_window)
    frames = (ticks - 1) // TICKS_PER_FRAME + 1

    row = np.full(len(part.positions), -1)
    row[points] = np.arange(len(points))
    v, b, w = part.influences
    mine = row[v] >= 0
    v, b, w = row[v[mine]], b[mine], w[mine]
    rest = np.c_[part.positions[points], np.ones(len(points))]
    bind = np.linalg.inv(skeleton.world)
    targets, back = np.zeros((ticks, count, 3)), np.zeros((frames, count, 3, 3))
    for tick in range(ticks):
        world = skeleton.compose(*clip.pose(tick / TICKS_PER_FRAME, skeleton)) @ bind
        skin = np.zeros((len(points), 4, 4))
        np.add.at(skin, v, world[b] * w[:, None, None])
        targets[tick, ids] = np.einsum("nij,nj->ni", skin, rest)[:, :3]
        if tick % TICKS_PER_FRAME == 0:
            back[tick // TICKS_PER_FRAME, ids] = np.linalg.pinv(skin[:, :3, :3])

    out = np.zeros((frames, count, 3))
    for group in part.cloth_groups:
        moved, _ks = simulate_sequence(group, targets, clip.cloth_flag, clip.cloth_window)
        hang = (moved - targets)[::TICKS_PER_FRAME, group.verts]
        out[:, group.verts] = np.einsum("fnij,fnj->fni", back[:, group.verts], hang)
    return out
