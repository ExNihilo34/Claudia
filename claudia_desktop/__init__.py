"""Claudia's own window: a native desktop control panel for the fleet (new in 4.0.0).

    python -m claudia app            open it on the real fleet
    python -m claudia app --demo     try it on a made-up fleet (nothing real is touched)

The window never does the work itself. It reads the agents' files the same way Claudia does, and it asks the
running Claudia for everything else through her inbox, with the same limits, tiers and owner checks as Discord.
"""
