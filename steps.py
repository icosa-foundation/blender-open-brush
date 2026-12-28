"""Slow work is written as generators that yield progress from 0 to 1, so an add-on can show it and stay responsive."""


def run_steps(steps, context=None):
    """Run to the end and return the result, showing progress on the cursor if there's a context."""
    wm = context.window_manager if context else None
    if wm:
        wm.progress_begin(0, 100)
    try:
        while True:
            try:
                progress = next(steps)
            except StopIteration as e:
                return e.value
            if wm:
                wm.progress_update(int(100 * progress))
    finally:
        if wm:
            wm.progress_end()
