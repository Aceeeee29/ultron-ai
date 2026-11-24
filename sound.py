import config

try:
    import winsound
except ImportError:   # not on Windows
    winsound = None


def blip(freq: int = 880, ms: int = 40) -> None:
    if config.SOUND and winsound:
        winsound.Beep(freq, ms)