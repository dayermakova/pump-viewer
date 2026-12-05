"""Mask-aware 2-D isolines through cell centres, in model/world coordinates.

Only fully valid four-centre squares are interpolated. Invalid cells cannot
create spurious contours through a dry/inactive/no-data region. The numerical
head values remain cell-centred; this is *display-only* linear interpolation.
"""
from __future__ import annotations
import numpy as np


def contour_segments(dataset, layer_values, valid, step=1.0, max_levels=300):
    """Yield (level, world-space (N,2,2) segments), no third-party contour lib."""
    if step <= 0 or not np.isfinite(step):
        raise ValueError('contour interval must be positive and finite')
    g = dataset.grid
    v = np.asarray(layer_values, dtype=float)
    mask = np.asarray(valid, dtype=bool) & np.isfinite(v)
    if v.shape != (g.nrow,g.ncol) or mask.shape != v.shape:
        raise ValueError('layer/valid shape mismatch')
    if not np.any(mask) or min(v.shape)<2:
        return
    vmin, vmax = float(v[mask].min()), float(v[mask].max())
    first = int(np.floor(vmin/step))+1; last = int(np.floor(vmax/step))
    if last-first+1 > max_levels:
        raise ValueError(f'{last-first+1} isoline levels exceed safety cap {max_levels}; increase interval')
    # Four neighbouring MODFLOW cell centres, ordered NW, NE, SE, SW.
    x = np.cumsum(g.delr)-g.delr/2
    north_y = np.cumsum(g.delc)-g.delc/2
    width,height = float(np.sum(g.delr)), float(np.sum(g.delc))
    if not dataset.transform.col_zero_west: x = width-x
    y = height-north_y if dataset.transform.row_zero_north else north_y
    xx,yy=np.meshgrid(x,y)
    points=np.stack((xx,yy),axis=-1)
    q=np.stack((points[:-1,:-1],points[:-1,1:],points[1:,1:],points[1:,:-1]),axis=2)
    z=np.stack((v[:-1,:-1],v[:-1,1:],v[1:,1:],v[1:,:-1]),axis=2)
    good=mask[:-1,:-1]&mask[:-1,1:]&mask[1:,1:]&mask[1:,:-1]
    q=q[good];z=z[good]
    if not len(z): return
    tx=dataset.transform
    theta=np.deg2rad(tx.rotation_deg)
    rot=np.array([[np.cos(theta),-np.sin(theta)],[np.sin(theta),np.cos(theta)]])
    offset=np.array([tx.x_origin,tx.y_origin])
    # A quad can only be crossed by levels in [min corner, max corner): select
    # those quads first (same segments, same order; V1 stage 3 playback speed).
    zlo=z.min(axis=1); zhi=z.max(axis=1)
    q_all,z_all=q,z
    for index in range(first,last+1):
        level=index*step
        sel=(zlo<=level)&(zhi>level)
        if not sel.any(): continue
        q=q_all[sel];z=z_all[sel]
        segments=[]
        # Marching squares: gather edge crossings; ambiguous cases pair by edge order.
        # Since each quad has four vertices, the per-edge masks are vectorized.
        edges=[]
        for e in range(4):
            a=z[:,e];b=z[:,(e+1)%4]
            crosses=(a<=level)&(b>level) | (b<=level)&(a>level)
            t=np.divide(level-a,b-a,out=np.zeros_like(a),where=b!=a)
            pt=q[:,e,:]+t[:,None]*(q[:,(e+1)%4,:]-q[:,e,:])
            edges.append((crosses,pt))
        cross=np.column_stack([e[0] for e in edges])
        counts=cross.sum(axis=1)
        for count in (2,4):
            ids=np.flatnonzero(counts==count)
            if not ids.size: continue
            # Choose pairs in deterministic boundary order. Four-way ambiguity
            # uses two segments and never extrapolates outside the quad.
            indices=np.argsort(~cross[ids],axis=1)[:,:count]
            choices=np.stack([edges[e][1] for e in range(4)],axis=1)
            selected=np.take_along_axis(choices[ids],indices[:,:,None],axis=1)
            segments.append(selected.reshape(-1,2,2))
        if segments:
            model=np.concatenate(segments,axis=0)
            world=np.matmul(model,rot.T)+offset
            yield level,world


def _level_priority(level, step):
    """Higher for 'rounder' levels: multiples of 10, 5, 4, 2 contour steps."""
    if not step or not np.isfinite(step) or step <= 0:
        return 0
    for rank, n in enumerate((10, 5, 4, 2, 1)):
        q = level / (step * n)
        if abs(q - round(q)) < 1e-6:
            return 5 - rank
    return 0


def contour_label_candidates(segments, n_bins=12):
    """Spread label anchor candidates around one level's contour.

    Returns up to ``n_bins`` segment midpoints, one per angular sector around
    the level's centroid (longest segment in each sector first), so a crowded
    inner ring can be labelled on whichever side has room.
    """
    seg = np.asarray(segments, dtype=float)
    if seg.ndim != 3 or not len(seg):
        return np.empty((0, 2))
    mids = seg.mean(axis=1)
    lengths = np.linalg.norm(seg[:, 1] - seg[:, 0], axis=1)
    centre = mids.mean(axis=0)
    angles = np.arctan2(mids[:, 1] - centre[1], mids[:, 0] - centre[0])
    bins = np.floor((angles + np.pi) / (2 * np.pi) * n_bins).astype(int) % n_bins
    out = []
    order = np.argsort(-lengths)
    longest = int(order[0])
    out.append(mids[longest])
    seen = {int(bins[longest])}
    for i in order:
        b = int(bins[i])
        if b not in seen:
            seen.add(b)
            out.append(mids[i])
    return np.asarray(out)


def thin_contour_labels(levels, candidates, *, step, min_distance, max_labels=35):
    """Choose at most one anchor per level with a minimum spacing.

    Levels are processed by roundness (multiples of 10/5/4/2 steps first),
    then in ascending order. For each level the candidate farthest from the
    labels already placed is taken, but only if it is at least
    ``min_distance`` away; otherwise the level stays unlabelled. Where lines
    crowd (the centre of a cone) this labels every N-th line only.
    Returns (coordinates (k,2), labels) in ascending level order.
    """
    items = [(lvl, np.asarray(c, dtype=float).reshape(-1, 2))
             for lvl, c in zip(levels, candidates) if len(c)]
    order = sorted(range(len(items)),
                   key=lambda i: (-_level_priority(items[i][0], step), items[i][0]))
    placed = []
    chosen = {}
    for i in order:
        if len(chosen) >= max_labels:
            break
        lvl, cand = items[i]
        best = 0
        if placed:
            arr = np.asarray(placed)
            d = np.min(np.linalg.norm(cand[:, None, :] - arr[None, :, :], axis=2), axis=1)
            ok = np.flatnonzero(d >= min_distance)
            if not ok.size:
                continue
            best = int(ok[0])  # longest-segment anchor first, others only if crowded
        placed.append(cand[best])
        chosen[i] = cand[best]
    keep = sorted(chosen, key=lambda i: items[i][0])
    coords = np.asarray([chosen[i] for i in keep]).reshape(-1, 2)
    return coords, [f'{items[i][0]:g}' for i in keep]


def label_min_distance(dataset, fraction=0.08):
    """Default minimum label spacing: a fraction of the smaller model side."""
    if dataset is None or getattr(dataset, 'grid', None) is None:
        return 0.0
    g = dataset.grid
    return fraction * min(float(np.sum(g.delr)), float(np.sum(g.delc)))


def render_window_size(plotter):
    """Return a live drawable size without relying on QtInteractor.window_size.

    QtInteractor does not guarantee the PyVista Plotter property, especially
    during teardown. Prefer the VTK render window; a closed plotter has no size.
    """
    for name in ('render_window', 'ren_win'):
        try:
            window = getattr(plotter, name, None)
            if window is not None:
                w, h = map(int, window.GetSize())
                if w > 0 and h > 0:
                    return w, h
        except (AttributeError, RuntimeError, TypeError, ValueError):
            continue
    try:
        w, h = map(int, plotter.window_size)
        if w > 0 and h > 0:
            return w, h
    except (AttributeError, RuntimeError, TypeError, ValueError):
        pass
    return None


def _view_extent(plotter):
    """World height and width visible in a top-down map view, and the centre."""
    cam = plotter.camera
    size = render_window_size(plotter)
    if size is None:
        raise ValueError('Render window unavailable')
    w, h = size
    if cam.GetParallelProjection():
        world_h = 2.0 * float(cam.GetParallelScale())
    else:
        world_h = 2.0 * float(cam.GetDistance()) * np.tan(np.deg2rad(float(cam.GetViewAngle())) / 2.0)
    focal = np.asarray(cam.GetFocalPoint(), dtype=float)[:2]
    return world_h, world_h * w / h, focal, h


def screen_label_distance(plotter, pixels=72.0):
    """World distance equal to ``pixels`` screen pixels at the current zoom."""
    try:
        world_h, _, _, h = _view_extent(plotter)
    except Exception:
        return None
    if not np.isfinite(world_h) or world_h <= 0:
        return None
    return float(pixels) * world_h / h


def visible_candidates(plotter, candidates, margin=0.04):
    """Keep only anchors inside the current map view (labels follow zoom/pan)."""
    try:
        world_h, world_w, focal, _ = _view_extent(plotter)
    except Exception:
        return candidates
    hx, hy = world_w * (0.5 - margin), world_h * (0.5 - margin)
    out = []
    for cand in candidates:
        c = np.asarray(cand, dtype=float).reshape(-1, 2)
        inside = (np.abs(c[:, 0] - focal[0]) <= hx) & (np.abs(c[:, 1] - focal[1]) <= hy)
        out.append(c[inside])
    return out


def add_contour_labels(plotter, coordinates, labels, *, text_color='#111827',
                       shape_color='white', render=True, font_size=13):
    """Label up to 35 distinct levels on a map, with no depth occlusion.

    VTK still handles screen-space label collision avoidance. The caller
    supplies one anchor per contour level, on an actual contour segment.
    """
    if not len(coordinates):
        return None
    indexes = np.linspace(0, len(coordinates) - 1, min(len(coordinates), 35), dtype=int)
    return plotter.add_point_labels(
        np.asarray(coordinates)[indexes], [labels[n] for n in indexes],
        font_size=font_size, text_color=text_color, shape_color=shape_color,
        shape_opacity=0.92, show_points=False, always_visible=True,
        name='contour_labels', reset_camera=False, render=render)
