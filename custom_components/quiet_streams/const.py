"""Constants for Quiet Streams."""

DOMAIN = "quiet_streams"
PROTECT = "unifiprotect"

CONF_KEEP_OPEN = "keep_open"
CONF_HIDE_REPAIRS = "hide_repairs"
CONF_CLOSE_OTHERS = "close_others"

# In the order of Protect's channels 0 to 3.
QUALITIES = ("high", "medium", "low", "package")

LINGER = 10  # seconds a stream stays open after the last viewer left
PAUSE = 0.3  # seconds between two cameras: a console refuses quick questions
SWEEP_EVERY = 120  # seconds
SIGNAL_UPDATE = f"{DOMAIN}_update"
