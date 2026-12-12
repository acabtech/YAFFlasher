"""GUI front ends for YAFFlasher.

The toolkit-independent controller lives in :mod:`yafflasher.gui.controller`.
A concrete front end (Tkinter, GTK, Slint, ...) only has to render events and
call controller methods, so the choice of toolkit stays replaceable.
"""
