# AEGIS

A local personal AI assistant for Windows with an animated HUD face, a composed voice and a dry wit.
AEGIS runs a language model on your own PC through [Ollama](https://ollama.com), shows an
animated face made of Braille dots in your terminal, speaks with a pitched-down metallic voice, listens,
remembers you, watches your PC, and can open apps and handle files, always asking first and never
touching the dangerous parts.

The default personality, AEGIS, is composed, analytical and quietly sarcastic: an intelligence designed to
assist, analyze and anticipate. It addresses you as "sir". See the [disclaimer](#disclaimer).

> **Windows 10 / 11 only.** Needs [Ollama](https://ollama.com/download) and Python 3.11 or newer.

> **About the model.** AEGIS defaults to `qwen3.5:9b` (about 6.6 GB, fits an 8 GB GPU). Local models can be
> confidently wrong. The PC-safety rules below do **not** depend on the model, but you should still read what
> it asks before you say yes. Want something lighter? Set `MODEL = "qwen3:8b"` in `config_local.py`.

---

## Features

| | |
|---|---|
| **Chat** | Local model, no account and no cloud needed for the core. |
| **Face** | Three looks, switch with `/face`: a **hud** of rotating rings drawn in code, a blue energy **orb**, or the robot **head**. Moods: idle, thinking, listening, speaking, error. A status line shows what it is doing. |
| **Voice out** | The online Microsoft *Christopher* voice pitched down 18 Hz by default (AEGIS is set up with *Ryan*, a British baritone), falling back to offline [Piper](https://github.com/rhasspy/piper) when you are offline. Two styles: `cinematic` (metal "chassis" effects) and `natural`. Speech starts after the first sentence while the rest is still being written. |
| **Voice in** | Press **F2** and talk, or `/listen on` for hands-free. Offline recognition with [whisper.cpp](https://github.com/ggml-org/whisper.cpp). |
| **Memory** | Saved chats (Ctrl+H), preferences, automatic summaries of finished chats, and recall of relevant old conversations. |
| **Learning** | When a chat ends, the model keeps lasting facts about you and mistakes you corrected (not credentials, links or orders). Facts go into its prompt, corrections come back when a similar question appears. `/learned` lists them, `/unlearn` removes them, `/learn` runs it now, `AUTO_LEARN = False` turns it off. The model's weights never change. |
| **Reminders** | "remind me in 20 minutes to check the oven", "set a timer for 5 minutes". Spoken when due, kept across restarts. |
| **Watchdog** | Background, read-only checks: CPU/RAM/disk/battery, new ports opened to the network, Defender or firewall switched off. |
| **Tools** | System, network and security checks; your own approved scripts; local document search (`docs/`); web lookups. |
| **PC control** | Open apps from your Start menu, volume, mute, media keys, files in safe folders, clipboard, links. Every change asks first. |

## Quick start

```bat
git clone https://github.com/Aceeeee29/ultron-ai.git
cd ultron-ai          :: the repository keeps its original name
setup.bat
AEGIS.bat
```

`setup.bat` creates a private Python environment, installs the libraries, downloads the speech engines and
voice model from their official sources (about 300 MB, hash-checked), and pulls the AI model with Ollama
(about 6.6 GB). Run it once. After that, `AEGIS.bat` starts the app in Windows Terminal, which draws the
face best. A GPU helps but is not required.

Manual setup:

```bat
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python fetch_assets.py
ollama pull qwen3.5:9b
.venv\Scripts\python main.py
```

## Using it

Just talk or type. Things to try:

* `open steam` (it asks "shall I?", you say yes)
* `volume 40`, `mute`, `next song`
* `remind me in 10 minutes to stretch`
* `is my firewall on?` / `what is using my memory?`
* `create a text file called plans on my desktop saying world domination, eventually` (asks first)
* `do you know about <anything recent>?` (searches the web)

**Keys:** `F1` help, `F2` talk, `Ctrl+H` chat history, `Ctrl+N` new chat, `Ctrl+L` clear, `Esc` stop speaking, `Ctrl+Q` quit.

**Commands** (type `/help` in the app for the full list):

| Area | Commands |
|---|---|
| Chats and memory | `/new` `/history` `/resume <id>` `/search <words>` `/memory [words]` `/pref <key> <value>` `/prefs` `/forget <key>` |
| Look and voice | `/face [hud\|orb\|head]` `/voice [on\|off\|test\|list\|stop\|style natural\|cinematic\|<name>]` `/listen [on\|off]` |
| System | `/sys` `/net [ping\|dns\|route]` `/sec [ports\|scan\|hash\|defender\|firewall\|startup]` `/ps [name]` `/script [name]` `/watchdog [on\|off]` |
| Time | `/remind <when> <what>` `/timer <duration>` `/reminders` `/cancel <id\|all>` |
| PC | `/apps [filter]` `/open <app>` `/volume` `/mute` `/media` `/permissions [1\|2\|3]` |
| Documents | `/docs [keywords]`. Drop `.txt`, `.md`, `.py`, `.json`, `.csv` files into `docs/` |

## The voice

* **Engines:** `VOICE_NAME = "edge:en-US-ChristopherNeural"` (online) or `"piper:en_US-ryan-high"` (offline).
* **Styles:** `/voice style cinematic` runs two comb filters (8.5 ms and 13.2 ms, the second phase-inverted), a
  pitch-following sub-octave layer and soft saturation over the voice. `/voice style natural` keeps it human.
  The values are in `config.py` (`VOICE_WARP*`). The idea of this effect chain comes from the
  [AbuZar-Ansarii/Ultron](https://github.com/AbuZar-Ansarii/Ultron) project; the code here is an independent implementation.
* No real person's voice is cloned or imitated from samples; it is a stock synthetic voice plus effects.

## Safety and permissions

AEGIS can act on your PC, so the limits are enforced **in code** (`guard.py`, `pcx.py`), not by the model's
good behaviour. Neither the AI nor your wording can switch them off.

* **Asks first.** Opening an app, creating, copying, moving, renaming or deleting files, closing apps,
  reading the clipboard and running scripts all need a "yes". Deleting only moves files to the **Recycle Bin**.
* **Safe folders only.** Desktop, Documents, Downloads, Pictures, Music, Videos and the app's own `workspace/`.
  Never the program's own folder, system folders, AppData, or anything that looks like a key or secret.
* **Permanently blocked:** the Windows registry, system settings, installing or uninstalling software,
  shutdown or restart, formatting drives, user accounts and passwords, free-form shell commands, and runnable
  files (`.exe .bat .ps1 .reg ...`). System, admin and shell apps are never opened.
* **Permission levels** (`/permissions 1|2|3`): 1 apps, volume and media; **2 (default)** plus files and PC
  actions, each asking first; 3 lets routine actions run without asking while destructive ones still ask.
  **Keep level 2** unless you have a reason to change it.

This is a hobby project. It reduces risk; it cannot promise there are no mistakes.

## What leaves your PC

| Feature | What is sent | Where |
|---|---|---|
| Online voice (`edge:` voices) | The text of each spoken sentence | Microsoft's speech service, through the unofficial [`edge-tts`](https://github.com/rany2/edge-tts) library. Falls back to Piper when offline. For fully offline use set `VOICE_NAME = "piper:en_US-ryan-high"`. |
| Web lookups | The search keywords | Wikipedia's API, or Brave Search if you add a key |
| Setup | Downloads only | GitHub, Hugging Face, Ollama |

Chats, memories, reminders and preferences are stored locally in `data/` and are never committed.

## Configuration

Settings live in `config.py`. Put your changes in **`config_local.py`** (git-ignored):

```python
MODEL = "qwen3:8b"                 # a lighter model
VOICE_NAME = "piper:en_US-ryan-high"
VOICE_STYLE = "natural"
FACE_STYLE = "hud"                 # hud, orb or head
BRAVE_API_KEY = "..."              # optional, for fresher web results
PC_LEVEL = 2
```

## Project layout

```
main.py          start the app                    ui.py        terminal interface (Textual)
brain.py         model, memory and tool loop      agent.py     tools the AI can call
face.py          the Braille face                 personality.py / lines.py   who it is
voice.py voicefx.py stt.py        speaking and listening
memory.py recall.py reminders.py watchdog.py      memory, reminders, background checks
pc.py pcx.py guard.py             PC control and its hard limits
tools.py web.py docs.py           system tools, web lookup, document search
fetch_assets.py  setup.bat  AEGIS.bat  make_share.py
```

## Troubleshooting

* **Face looks like garbage:** use Windows Terminal and a font with Braille glyphs (the default Cascadia works).
* **No voice or microphone:** run `python fetch_assets.py --check`. The microphone must be your Windows default input.
* **Very slow replies:** try `qwen3:4b` or similar in `config_local.py`. The first message after launch is slower while the model loads.
* **`ollama` not found:** install Ollama, then run `setup.bat` again.

## Credits and third-party licenses

Built on: [Ollama](https://github.com/ollama/ollama) (MIT), the Qwen model family (Apache-2.0), [Piper](https://github.com/rhasspy/piper) (MIT; each voice has
its own model card), [whisper.cpp](https://github.com/ggml-org/whisper.cpp) (MIT) and OpenAI Whisper weights (MIT),
[Textual](https://github.com/Textualize/textual) and [Rich](https://github.com/Textualize/rich) (MIT),
[edge-tts](https://github.com/rany2/edge-tts) (LGPL-3.0), plus Pillow, NumPy, psutil, sounddevice and miniaudio.
Check each project for its exact terms.

## License

The code is released under the [MIT License](LICENSE).

## Disclaimer

AEGIS is an independent personal project, and its `orb` and `head` faces are fan-made. It is not affiliated with, endorsed by, or connected to Marvel, Disney
or any rights holder. "Ultron" and related names and imagery (the `orb` and `head` images) belong to their owners. The images in `assets/`
are from Marvel content, included for personal, non-commercial use and **not** covered by the MIT license.
If you fork this repository publicly, replace them with your own artwork. The author makes no warranty; see the license.
