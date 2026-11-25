OLLAMA_HOST = "http://localhost:11434"
MODEL = "qwen3.5:9b"   # standard Qwen3.5 9B (about 6.6 GB, fits an 8 GB GPU)
NUM_CTX = 8192          # context window: the prompt alone is ~3k tokens (rules, tools, examples), so 4096 cut replies short
THINKING = False        # Qwen3 reasoning mode; off = faster, snappier
MAX_MESSAGES = 20       # history sent to the model (besides the system prompt)

NAME = "AEGIS"
OPERATOR_TITLE = "sir"

SOUND = False           # optional beeps (Windows only)
FACE_INTERVAL = 0.1     # seconds per animation frame
FACE_STYLE = "orb"        # "head" (robot head) or "orb" (energy core); /face switches live

# --- Phase 3 ---
DB_PATH = "data/aegis.db"
DEFAULT_PERSONALITY = "aegis"
RESUME_LAST = True      # reopen the most recent conversation on startup
REPLAY_MESSAGES = 6     # how many past messages to show when resuming
# --- Voice (Windows built-in text-to-speech) ---
VOICE = True
VOICE_NAME = "edge:en-US-ChristopherNeural"   # "edge:<voice>" (online Microsoft voice) or "piper:<model>" (offline); see /voice list
VOICE_RATE = "slow"                      # x-slow, slow, medium, fast
VOICE_PITCH = "medium"                     # x-low, low, medium, high
VOICE_VOLUME = 100                       # 0-100
VOICE_SPEED = 1.10                       # Piper: >1 slower, <1 faster
VOICE_PAUSE = 0.55                       # Piper: seconds of silence between sentences
VOICE_PITCH_LIFT = 0.93               # >1 = higher, thinner, more nasal (1.0 = off)
VOICE_FX = 0.15                          # "old computer" processing, 0 = clean, 1 = strong

# --- AEGIS voice shaping (smooth, low, sardonic baritone; deliberate drawl) ---
VOICE_NASAL = 0.0        # 1.0 = thin nasal bump (Zola); 0 = none
VOICE_BOOM_CUT = 0.0     # 1.0 = trim low boom; 0 = keep the full baritone
VOICE_WARMTH = 0.30      # chest resonance boost around 180 Hz
VOICE_HP = 70            # high-pass in Hz (Zola uses 170)
VOICE_RESONANCE = 0.10   # metallic casing echo strength

VOICE_GRIT = 0.20        # gravelly texture (soft saturation); 0 = smooth, 1 = rough
VOICE_NOISE = 0.78       # Piper expressiveness: higher = more varied pitch and energy (default 0.667)
VOICE_NOISE_W = 0.90     # Piper rhythm variation: higher = less metronomic phrasing (default 0.8)

VOICE_PACING = True      # vary tempo per sentence: drawn-out when amused/thoughtful, sharper when irritated
VOICE_SHARP = 0.5        # extra bite (presence + grit) on sharp, irritated sentences; 0 = off

# Cinematic metal layers (ideas: dual comb filters + sub-octave + saturation). All 0 = off.
VOICE_COMB2 = 0.16       # second comb (13.2 ms, phase-inverted): hollow 'chassis shell' reflection
VOICE_SUB = 0.12         # sub-octave underlay that follows the voice's pitch (keep low: big values boom)

# Voice style presets (/voice style natural|cinematic). A preset overrides the keys it lists.
#   natural    - the human-sounding voice with light metal/grit layers
#   cinematic  - the pitched-down voice with a strong dual-comb + sub-octave + saturation "chassis" chain
VOICE_STYLE = "cinematic"
VOICE_PRESETS = {
    "natural":   dict(VOICE_PITCH_LIFT=0.93, VOICE_FX=0.15, VOICE_GRIT=0.20, VOICE_COMB2=0.16,
                      VOICE_SUB=0.12, VOICE_WARP=0.0, VOICE_WARMTH=0.30),
    "cinematic": dict(VOICE_PITCH_LIFT=0.88, VOICE_FX=0.0, VOICE_GRIT=0.0, VOICE_COMB2=0.0,
                      VOICE_SUB=0.0, VOICE_WARP=0.55, VOICE_WARMTH=0.15),
}
VOICE_WARP = 0.55            # wet/dry mix of the chassis chain (0 = off, 1 = fully processed)
VOICE_WARP_COMB1 = 0.38      # 8.5 ms comb (vocal-tract reflection)
VOICE_WARP_COMB2 = 0.24      # 13.2 ms comb, phase-inverted (shell reflection)
VOICE_WARP_SUB = 0.8         # sub-octave underlay level, relative to the voice's low end
VOICE_WARP_DRIVE = 1.3       # tanh saturation drive (mechanical rasp)

# Online Microsoft Edge neural voice (what the reference project uses). Needs internet, sends the
# spoken text to Microsoft's speech service; offline or on any error AEGIS falls back to Piper.
VOICE_EDGE_PITCH = "-18Hz"       # pitch shift applied by the service (deeper)
VOICE_EDGE_RATE = -4             # percent; negative = slower, more deliberate
VOICE_EDGE_TIMEOUT = 8           # seconds before giving up on the service
VOICE_FALLBACK = "en_US-ryan-high"   # offline Piper voice used as the fallback

# --- Performance ---
KEEP_ALIVE = "30m"      # keep the model loaded in VRAM between messages (no reload delay)
NUM_PREDICT = 400       # hard cap on reply length in tokens

# --- Voice input (whisper.cpp, local) ---
STT_MODEL = "ggml-base.en.bin"
STT_THREADS = 6
STT_MIN_LEVEL = 350      # ignore mic sounds quieter than this (raise if it triggers on noise)
STT_SILENCE = 0.9        # seconds of quiet that end your sentence
STT_MAX_SECONDS = 25

# --- Intelligence ---
TOOLS = True             # let AEGIS call its approved tools himself (see agent.py)
MAX_TOOL_ROUNDS = 3
TEMPERATURE = 0.7
TOP_P = 0.9
REPEAT_PENALTY = 1.05      # keep this low: a high value makes Qwen3.5 avoid ever reusing a word and ramble into word salad
REPEAT_LAST_N = 128        # how far back repetition is penalised

# --- Web search (the only feature that needs internet) ---
WEB_SEARCH = True
WEB_RESULTS = 4
WEB_TIMEOUT = 8          # seconds
BRAVE_API_KEY = ""     # put your key in config_local.py so it is never shared
AUTO_SEARCH = True       # search the web automatically for "do you know about X" style questions

# --- Memory ---
AUTO_RECALL = True       # quietly look up relevant old conversations before answering
RECALL_MAX = 3           # how many notes to hand the model
RECALL_MIN_SCORE = 0.20  # relevance needed (raise it for fewer, surer recalls)
AUTO_SUMMARY = True      # summarise finished conversations for long-term memory
AUTO_REMINDERS = True    # understand "remind me in 10 minutes to ..." / "set a timer for 5 minutes" directly

# --- Learning (facts about you and corrections, picked up from finished chats; see learn.py) ---
AUTO_LEARN = True
LEARN_MAX_PER_CHAT = 5           # new items kept per kind from one conversation
LEARN_MAX_STORED = 60            # oldest are dropped beyond this
LEARN_MAX_IN_PROMPT = 10         # learned facts placed in the system prompt

# --- Watchdog (read-only checks, reported in character) ---
WATCHDOG = True
WATCHDOG_INTERVAL = 30           # seconds between checks
WATCHDOG_COOLDOWN = 1800         # seconds before the same alert can repeat
WATCHDOG_SPEAK = True            # speak alerts (they always appear in the chat)
WATCHDOG_CPU = 92                # percent, sustained
WATCHDOG_CPU_SAMPLES = 4         # consecutive checks above the limit
WATCHDOG_RAM = 92                # percent
WATCHDOG_DISK_FREE_GB = 15
WATCHDOG_SECURITY_EVERY = 600    # seconds between Defender / firewall checks

# --- PC control (apps, volume, media) ---
PC_CONTROL = True
PC_LEVEL = 2                      # 1 apps/volume/media | 2 + files and PC actions, each asks first | 3 + routine ones don't ask
PC_FILE_ROOTS = {}                # extra folders he may use: {"projects": r"D:\\Projects"} (put it in config_local.py)
PC_APPS_DISCOVER = True           # also open any app in your Start menu (minus the blocked system/admin tools)
PC_CONFIRM_OPEN = True            # ask "shall I open it?" and wait for a yes before launching an app
# Only these can be opened. name -> program name, full path, or a URI. Add your own in config_local.py
# (copy this whole dict there with your changes). Entries that are not installed are ignored.
PC_APPS = {
    "chrome": "chrome", "edge": "msedge", "notepad": "notepad", "calculator": "calc",
    "file explorer": "explorer", "spotify": "spotify:", "vs code": "code", "task manager": "taskmgr",
    "paint": "mspaint", "terminal": "wt",
}

# --- Personal overrides ---------------------------------------------------
# Put your own tweaks in config_local.py (same names, e.g. MODEL = "qwen3:4b").
# Updates replace this file but never config_local.py, so your settings survive.
try:
    from config_local import *  # noqa: F401,F403
except ImportError:
    pass
