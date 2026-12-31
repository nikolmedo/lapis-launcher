"""Smallest app for the launcher: counts presses of A.

The count survives going back and forth, because Window comes to the front on
SIGUSR1 (`raise = "signal"` in the manifest) without restarting the process.
"""

from lapis_launcher.draw import Canvas, Font
from lapis_launcher.window import Window

font = Font("LiberationSans-Bold.ttf", 28)
window = Window("Hello", "chat")
count, shown = 0, None
while True:
    inputs = window.wait(0.5)
    count += inputs.count("a")
    if not window.visible:
        shown = None
    elif window.ready and (inputs or count != shown):
        canvas = Canvas()
        canvas.text(40, 110, f"Hello. A: {count}", font)
        if window.submit(canvas.to_wire(dark=True)):
            shown = count
