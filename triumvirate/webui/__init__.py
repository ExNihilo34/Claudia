"""The web interface (v1.2): a local server over the same engine the command line uses.

    python -m triumvirate ui          starts it on 127.0.0.1 and opens your browser

Nothing here is reachable from other computers: the server binds to the loopback address only, every
API call must carry the per-launch token the page received, and requests whose Host header is not
loopback are refused (so a web page you happen to have open cannot drive Triumvirate).
"""
