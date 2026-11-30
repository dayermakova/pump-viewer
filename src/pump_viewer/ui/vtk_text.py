"""Small PyVista text-actor helpers, kept independent of Qt."""


def replace_plot_text(plot, text, **kwargs):
    """Replace a named VTK text actor instead of stacking duplicate titles."""
    name = kwargs.get('name')
    if name:
        try:
            plot.remove_actor(name, reset_camera=False, render=False)
        except (KeyError, ValueError, RuntimeError):
            pass
    return plot.add_text(text, **kwargs)
