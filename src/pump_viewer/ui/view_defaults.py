"""Display-only defaults; physical model coordinates are never modified."""

def default_vertical_exaggeration(grid=None):
    """Use the customer-approved default VE for 3D blocks and sections."""
    return 20.0


def choose_block_color_range(map_range, full_range, *, scope='map'):
    """Select the 3D block range without silently widening the map range."""
    if scope == 'map':
        return map_range
    if scope == 'full':
        return full_range if full_range is not None else map_range
    raise ValueError("block colour scope must be 'map' or 'full'")
