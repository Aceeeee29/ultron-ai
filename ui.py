import os
import random
import threading
import time

from rich.panel import Panel
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.suggester import SuggestFromList
from textual.widgets import Footer, Input, OptionList, RichLog, Static
from textual.widgets.option_list import Option

import commands
import config
import face
import lines as canned
import watchdog
import sound
import stt
import tools
import voice
from brain import Brain, BrainError
from memory import Memory

AMBER = "#ffb000"
GREEN = "#ff4d4d"
CYAN = "#ff8a3d"
RED = "#ff4040"
DIM = "#6b7378"

TOOL_LABELS = {"sys": "SYSTEM SCAN", "net": "NETWORK SCAN", "sec": "SECURITY AUDIT",
               "ps": "RUNNING POWERSHELL", "script": "RUNNING SCRIPT"}

TIPS = ("Press F2 to talk  ·  /listen on for hands-free  ·  Ctrl+H chat history  ·  /help\n"
        "Ask me about your PC, network or documents and I will look into it myself.")


def _bar(label: str, pct, width: int = 30, extra: str = "") -> Text:
    """One meter row, coloured green -> amber -> red as the load climbs."""
    t = Text()
    t.append(f"{label:<5}", style=DIM)
    if pct is None:
        t.append("─" * width, style="#2a2f33")
        t.append("  n/a", style=DIM)
        return t
    colour = "#d6d6d6" if pct < 60 else AMBER if pct < 85 else RED
    filled = round(width * pct / 100)
    t.append("█" * filled, style=colour)
    t.append("░" * (width - filled), style="#24292d")
    t.append(f" {pct:3.0f}%", style=f"bold {colour}")
    if extra:
        t.append(f"  {extra}", style=DIM)
    return t


class HistoryScreen(ModalScreen):
    """Browse, resume and delete past conversations."""
    BINDINGS = [("escape", "dismiss(None)", "Close"), ("d", "delete", "Delete"),
                ("n", "new", "New chat")]
    CSS = """
    HistoryScreen { align: center middle; background: #000000aa; }
    #hbox { width: 90; height: 80%; background: #0f0a0a; border: heavy #7a1414; padding: 0 1; }
    #htitle { height: 1; color: #ff3b30; text-style: bold; }
    #hlist { height: 1fr; background: #0f0a0a; }
    #hhint { height: 1; color: #6b7378; }
    """

    def __init__(self, memory, current_id):
        super().__init__()
        self.memory, self.current_id = memory, current_id
        self.armed = None          # conversation id waiting for a second 'd'

    def compose(self) -> ComposeResult:
        with Vertical(id="hbox"):
            yield Static("CHAT HISTORY", id="htitle")
            yield OptionList(id="hlist")
            yield Static("", id="hhint")

    def on_mount(self) -> None:
        self.fill()
        self.query_one(OptionList).focus()

    def fill(self, keep: int = 0) -> None:
        ol = self.query_one(OptionList)
        ol.clear_options()
        rows = self.memory.list_conversations(200)
        for r in rows:
            mark = "▶" if r["id"] == self.current_id else " "
            when = r["updated_at"][:16].replace("T", " ")
            title = (r["title"] or "(untitled)")[:44]
            ol.add_option(Option(f"{mark} #{r['id']:<4} {when}  {r['n']:>3} msgs  {title}", id=str(r["id"])))
        if not rows:
            ol.add_option(Option("No saved conversations yet.", disabled=True))
        elif ol.option_count:
            ol.highlighted = min(keep, ol.option_count - 1)
        self.hint("Enter open · d delete · n new chat · Esc close")

    def hint(self, text: str) -> None:
        self.query_one("#hhint", Static).update(text)

    def selected_id(self):
        ol = self.query_one(OptionList)
        if ol.highlighted is None:
            return None
        oid = ol.get_option_at_index(ol.highlighted).id
        return int(oid) if oid else None

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id:
            self.dismiss(("open", int(event.option.id)))

    def action_new(self) -> None:
        self.dismiss(("new", None))

    def action_delete(self) -> None:
        cid = self.selected_id()
        if cid is None:
            return
        if self.armed != cid:
            self.armed = cid
            self.hint(f"Press d again to permanently delete #{cid}  (anything else cancels)")
            return
        self.memory.delete_conversation(cid)
        gone_current = cid == self.current_id
        if gone_current:
            self.current_id = None
        self.armed = None
        self.fill(self.query_one(OptionList).highlighted or 0)
        self.hint(f"Deleted #{cid}.")
        self.deleted_current = getattr(self, "deleted_current", False) or gone_current

    def on_key(self, event) -> None:
        if event.key != "d":
            self.armed = None

    def action_dismiss(self, result=None) -> None:
        self.dismiss(("deleted_current", None) if getattr(self, "deleted_current", False) else result)


class AssistantApp(App):
    TITLE = config.NAME
    BINDINGS = [
        ("ctrl+n", "new_chat", "New chat"),
        ("ctrl+l", "clear_chat", "Clear"),
        ("ctrl+h", "history", "History"),
        ("f2", "talk", "Talk"),
        ("f1", "help", "Help"),
        ("escape", "focus_input", "Stop"),
        ("ctrl+q", "quit", "Quit"),
        ("up", "hist_prev", ""),
        ("down", "hist_next", ""),
    ]

    CSS = """
    Screen { background: #0d0a0a; }
    #left { width: 62; }
    #face { height: auto; padding: 0 2; background: #0a0505; border: heavy #7a1414; }
    #face.thinking { border: heavy #ff8a3d; }
    #face.speaking { border: heavy #ff3b30; }
    #face.listening { border: heavy #ffb000; }
    #face.error    { border: heavy #ff3232; }
    #stats { height: auto; padding: 0 2; background: #0f0a0a; border: round #3a2a2a;
             border-title-color: #ff3b30; border-title-style: bold; }
    #chat { height: 1fr; border: round #3a3f44; background: #0d0a0a; padding: 0 1; scrollbar-size-vertical: 1; }
    #chat:focus { border: round #3a3f44; }
    #live { height: auto; padding: 0 1; color: #ff4d4d; }
    Input { border: tall #3a3f44; background: #140f0f; }
    Input:focus { border: tall #ffb000; }
    """

    def compose(self) -> ComposeResult:
        with Horizontal():
            with Vertical(id="left"):
                yield Static(id="face", classes="idle")
                yield Static(id="stats")
            with Vertical(id="right"):
                yield RichLog(id="chat", wrap=True, markup=False, highlight=False)
                yield Static(id="live")
                yield Input(
                    placeholder=f"Address {config.NAME}, {config.OPERATOR_TITLE}...  (/help)",
                    suggester=SuggestFromList(commands.SUGGESTIONS, case_sensitive=False),
                )
        yield Footer()

    def on_mount(self) -> None:
        self.mood = "idle"
        self.busy = False
        self.waiting = False
        self.asking = False              # a reply is being written
        self.next_text = None            # what you typed while he was still talking
        self.wait_label = "processing"
        self.listening = False
        self.handsfree = False
        self.listen_cancel = threading.Event()
        self.mic_state = "waiting"
        self.online = False
        self.tick_n = 0
        self.blink_left = 0
        self.eye_offset = 0
        self.gpu = None
        self.stats_busy = False
        self.task_label = None          # what he is doing right now (shown under the face)
        self.aside_queue: list = []     # unprompted lines waiting for the voice to be free
        self.watch = watchdog.Watchdog()
        self.watch_busy = False
        self.cmd_history: list[str] = []
        self.hist_pos = 0
        self.face_w = self.query_one("#face", Static)
        self.live_w = self.query_one("#live", Static)
        self.stats_w = self.query_one("#stats", Static)
        self.stats_w.border_title = "SYSTEM"
        self.chat = self.query_one("#chat", RichLog)
        self.input = self.query_one(Input)

        self.voice = voice.Voice()
        self.memory = Memory()
        self.brain = Brain(self.memory)
        self.brain.watchdog = self.watch

        try:
            self.brain.check_connection()
            self.online = True
            self.chat.write(Text(f"{config.NAME} online.", style="bold " + GREEN))
            self.chat.write(Text(TIPS, style="dim"))
        except BrainError as e:
            self.chat.write(Text(f"[error] {e}", style="bold red"))
            self.chat.write(Text("Tools like /sys and /net still work without Ollama.", style="dim"))
            self.set_mood("error")
            self.set_timer(3.0, lambda: self.set_mood("idle"))

        if self.brain.history:
            self.show_recent("Resumed your last conversation (/new to start fresh):")

        self.set_interval(config.FACE_INTERVAL, self.tick)
        self.set_interval(2.0, self.refresh_stats)
        self.set_interval(1.0, self.check_reminders)
        self.set_interval(float(config.WATCHDOG_INTERVAL), self.run_watchdog)
        self.set_timer(6.0, self.run_watchdog)          # first look: learns what is normal
        self.refresh_stats()
        self.input.focus()
        self.warm_up()

    @work(thread=True, group="warm")
    def warm_up(self) -> None:
        if self.online:
            self.brain.warm()
            self.brain.summarize_pending()

    # ---- live system panel ----
    @work(thread=True)
    def refresh_stats(self) -> None:
        if self.stats_busy:
            return
        self.stats_busy = True
        try:
            snap = tools.snapshot()
            if self.tick_n // 20 % 3 == 0 or self.gpu is None:   # GPU is slow to read: every ~6s
                self.gpu = tools.gpu_usage()
            self.call_from_thread(self.draw_stats, snap, self.gpu)
        except Exception:
            pass
        finally:
            self.stats_busy = False

    def draw_stats(self, s: dict, gpu) -> None:
        rows = [
            _bar("CPU", s["cpu"]),
            _bar("RAM", s["ram"], extra=f"{s['ram_used']:.1f}/{s['ram_total']:.0f} GB"),
            _bar("GPU", gpu),
            _bar("DISK", s["disk"]),
        ]
        out = Text()
        for i, r in enumerate(rows):
            out.append_text(r)
            if i < len(rows) - 1:
                out.append("\n")
        self.stats_w.update(out)

    # ---- face animation ----
    def tick(self) -> None:
        self.tick_n += 1
        if self.blink_left > 0:
            self.blink_left -= 1
        elif random.random() < 0.02:
            self.blink_left = 2
        if self.tick_n % 30 == 0:
            self.eye_offset = random.choice([-1, 0, 0, 1])
        frame = face.render(self.mood, self.tick_n, self.blink_left > 0, self.eye_offset,
                            label=self.task_label if self.mood in ("thinking", "speaking") else None)
        self.face_w.update(frame)
        if self.waiting:
            dots = "." * (self.tick_n // 3 % 4)
            self.live_w.update(Text(f"{config.NAME} is {self.wait_label}{dots}", style="dim italic"))

    def set_mood(self, mood: str) -> None:
        self.mood = mood
        self.face_w.set_classes(mood)

    # ---- chat display ----
    def write_message(self, role: str, text: str) -> None:
        if role == "user":
            self.chat.write(Text.assemble((f"{config.OPERATOR_TITLE} > ", f"bold {AMBER}"), text))
        else:
            self.chat.write(Text.assemble((f"{config.NAME} > ", f"bold {GREEN}"), text))
        self.chat.write(Text(""))

    def show_recent(self, note: str) -> None:
        self.chat.write(Text(note, style="dim"))
        for m in self.brain.history[-config.REPLAY_MESSAGES:]:
            self.write_message(m["role"], m["content"])

    def write_result(self, cmd: str, out: str, ok: bool = True) -> None:
        self.chat.write(Panel(Text(out), title=f"/{cmd}", title_align="left",
                              border_style=CYAN if ok else RED, padding=(0, 1)))

    # ---- input ----
    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text:
            return
        if self.busy:
            if self.asking and not text.startswith("/"):        # cut him off and send this instead
                event.input.value = ""
                if not self.cmd_history or self.cmd_history[-1] != text:
                    self.cmd_history.append(text)
                self.hist_pos = len(self.cmd_history)
                self.next_text = text
                self.interrupt()
                return
            self.notify(f"{config.NAME} is still working…", timeout=1.5)
            return
        event.input.value = ""
        if not self.cmd_history or self.cmd_history[-1] != text:
            self.cmd_history.append(text)
        self.hist_pos = len(self.cmd_history)

        self.voice.stop()
        if text.startswith("/"):
            name = text[1:].split(" ", 1)[0].lower()
            if name == "voice":
                self.voice_command(text[6:].strip())
                return
            if name in commands.TOOL_COMMANDS:
                self.busy = True
                self.run_tool(name, text)
                return
            if name == "face":
                self.face_command(text[5:].strip())
                return
            if name == "listen":
                self.listen_command(text[7:].strip())
                return
            out, reload_chat = commands.handle(text, self.brain)
            if reload_chat:
                self.chat.clear()
                self.show_recent(out)
            else:
                self.write_result(name, out)
            return

        self.send_to_model(text)

    def send_to_model(self, text: str) -> None:
        self.cancel_listening()
        self.busy = True
        self.asking = True
        self.write_message("user", text)
        self.ask(text)

    # ---- voice input ----
    def cancel_listening(self) -> None:
        self.listen_cancel.set()

    def action_talk(self) -> None:
        """F2: speak one message. Press again to cancel."""
        if self.listening:
            self.cancel_listening()
            return
        if self.busy:
            self.notify(f"{config.NAME} is still working…", timeout=1.5)
            return
        if not stt.available():
            self.write_result("listen", "Speech recognition files are missing (whisper/ folder).", ok=False)
            return
        self.voice.stop()
        self.listen_loop(False)

    def face_command(self, arg: str) -> None:
        a = arg.lower()
        if a in face.STYLES:
            face.set_style(a)
            out = f"Face set to {a}."
        elif a in ("next", "toggle", ""):
            nxt = face.STYLES[(face.STYLES.index(face.style()) + 1) % len(face.STYLES)]
            face.set_style(nxt)
            out = f"Face set to {nxt}."
        else:
            out = f"Unknown face '{arg}'. Options: {', '.join(face.STYLES)}"
        self.write_result("face", out + "\n  /face orb     blue energy core, pulsates when speaking"
                          "\n  /face head    the robot's head, jaw moves when speaking")
        self.save_style()

    def save_style(self) -> None:
        """Remember the chosen face in config_local.py so it survives a restart."""
        try:
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config_local.py")
            lines = open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else []
            lines = [l for l in lines if not l.startswith("FACE_STYLE")]
            lines.append(f'FACE_STYLE = "{face.style()}"')
            open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        except OSError:
            pass

    def listen_command(self, arg: str) -> None:
        a = arg.lower()
        if a == "on":
            if not stt.available():
                self.write_result("listen", "Speech recognition files are missing (whisper/ folder).", ok=False)
                return
            if self.handsfree:
                out = "Hands-free is already on."
            else:
                self.handsfree = True
                self.listen_loop(True)
                out = "Hands-free on. Just talk. I pause while I speak. (/listen off to stop)"
        elif a == "off":
            self.handsfree = False
            self.cancel_listening()
            out = "Hands-free off."
        else:
            out = "\n".join([
                f"Voice input is {'hands-free' if self.handsfree else 'push-to-talk (F2)'}",
                "  F2             speak one message (press again to cancel)",
                "  /listen on     hands-free: keep listening between replies",
                "  /listen off    stop hands-free",
            ])
        self.write_result("listen", out)

    @work(thread=True, group="stt", exclusive=True)
    def listen_loop(self, continuous: bool) -> None:
        ui = self.call_from_thread
        self.listening = True
        try:
            while True:
                if continuous:
                    while self.handsfree and (self.busy or self.voice.speaking):
                        time.sleep(0.2)
                    if not self.handsfree:
                        break
                    time.sleep(0.3)                  # let the room go quiet after speech
                self.listen_cancel = threading.Event()
                ui(self.set_mood, "listening")
                try:
                    text = stt.listen_once(self.listen_cancel, on_level=self.on_mic_level,
                                           on_state=self.on_mic_state, wait_s=None if continuous else 8)
                except RuntimeError as e:
                    ui(self.write_result, "listen", str(e), False)
                    self.handsfree = False
                    break
                ui(self.end_listening)
                if text and not self.busy:
                    ui(self.send_to_model, text)
                    if not continuous:
                        break
                elif not continuous:
                    if text is None and not self.listen_cancel.is_set():
                        ui(self.notify, "Didn't catch anything.", timeout=2)
                    break
                if not self.handsfree and continuous:
                    break
        finally:
            self.listening = False
            ui(self.end_listening)

    def end_listening(self) -> None:
        if self.mood == "listening":
            self.set_mood("idle")
        if not self.waiting:
            self.live_w.update("")

    def on_mic_level(self, level: float) -> None:
        if self.waiting or self.busy:
            return
        filled = min(14, int(level * 40))
        meter = "█" * filled + "▁" * (14 - filled)
        label = {"waiting": "listening", "hearing": "hearing you", "transcribing": "transcribing"}[self.mic_state]
        self.call_from_thread(self.live_w.update, Text(f"🎤 {meter}  {label}…", style=AMBER))

    def on_mic_state(self, state: str) -> None:
        self.mic_state = state
        if state == "transcribing":
            self.call_from_thread(self.live_w.update, Text("🎤 transcribing…", style=AMBER))

    @work(thread=True, group="tools")
    def run_tool(self, name: str, text: str) -> None:
        ui = self.call_from_thread
        self.task_label = TOOL_LABELS.get(name)
        ui(self.set_mood, "thinking")
        ui(self.write_message, "user", text)
        try:
            out, _ = commands.handle(text, self.brain)
            ok = True
        except Exception as e:      # a tool should never take the UI down
            out, ok = f"{type(e).__name__}: {e}", False
        self.task_label = None
        ui(self.write_result, name, out, ok)
        ui(self.set_mood, "idle" if ok else "error")
        if not ok:
            ui(self.set_timer, 2.0, lambda: self.set_mood("idle"))
        self.busy = False

    @work(thread=True, exclusive=True)
    def ask(self, text: str) -> None:
        ui = self.call_from_thread
        buf = ""
        ui(self.begin_wait)
        sound.blip(660, 40)
        # speech starts after the first full sentence, while the rest is still being written
        self.voice.start(lambda: self.call_from_thread(self.voice_done))
        try:
            for kind, chunk in self.brain.stream(text):
                if kind == "task":                      # quiet status only (no chat line)
                    self.task_label = chunk.upper()
                    self.wait_label = chunk
                    continue
                if kind == "tool":
                    self.wait_label = chunk
                    self.task_label = chunk.upper()
                    ui(self.chat.write, Text(f"  ⚙ {chunk}…", style="dim " + CYAN))
                    continue
                if kind != "answer":
                    continue
                if not buf:
                    ui(self.set_mood, "speaking")
                    self.waiting = False
                buf += chunk
                self.voice.feed(chunk)
                ui(self.live_w.update, Text(f"{config.NAME} > {buf}"))
        except BrainError as e:
            self.voice.stop()
            ui(self.finish_error, str(e))
            return
        self.voice.finish()
        ui(self.finish, buf, self.brain.cancelled)
        sound.blip(880, 60)

    def begin_wait(self) -> None:
        self.task_label = None
        self.wait_label = "processing"
        self.waiting = True
        self.set_mood("thinking")

    def interrupt(self) -> None:
        """Stop his voice and the reply being written, right now."""
        self.voice.stop()
        if self.asking:
            self.brain.cancel()
        self.voice_done()

    def _run_next(self) -> None:
        """Send what you typed while he was talking, as soon as he has stopped."""
        text, self.next_text = self.next_text, None
        if text:
            self.set_timer(0.05, lambda: self.input.post_message(Input.Submitted(self.input, text)))

    def finish(self, reply: str, interrupted: bool = False) -> None:
        self.waiting = False
        self.live_w.update("")
        self.task_label = None
        if reply.strip():
            self.write_message("assistant", reply.rstrip() + (" ..." if interrupted else ""))
        elif interrupted:
            self.chat.write(Text("(stopped)", style="dim"))
        self.busy = False
        self.asking = False
        self._run_next()
        # the face keeps "talking" while the voice is still playing
        self.set_mood("speaking" if self.voice.speaking else "idle")

    def voice_done(self) -> None:
        if not self.voice.speaking and not self.busy and self.mood == "speaking":
            self.set_mood("idle")

    def set_voice_style(self, name: str) -> str:
        import voicefx
        names = ", ".join(config.VOICE_PRESETS)
        if not name:
            return f"Voice style is {config.VOICE_STYLE}. Options: {names}.  /voice style <name>, then /voice test"
        if not voicefx.use_style(name):
            return f"Unknown style '{name}'. Options: {names}"
        try:                                              # remember it across restarts
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config_local.py")
            keep = [l for l in (open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else [])
                    if not l.startswith("VOICE_STYLE")]
            open(path, "w", encoding="utf-8").write("\n".join(keep + [f'VOICE_STYLE = "{name}"']) + "\n")
        except OSError:
            pass
        return f"Voice style set to {name}. Try /voice test"

    def voice_command(self, arg: str) -> None:
        a = arg.lower()
        if a in ("on", "off"):
            self.voice.enabled = a == "on"
            if not self.voice.enabled:
                self.voice.stop()
                self.voice_done()
            out = f"Voice {a}."
        elif a.startswith("style"):
            out = self.set_voice_style(a[5:].strip())
        elif a == "stop":
            self.voice.stop()
            self.voice_done()
            out = "Silenced."
        elif a == "list":
            names = voice.list_voices()
            lines = [f"  {'*' if v.startswith(config.VOICE_NAME) else ' '} {v}" for v in names]
            out = "\n".join(["Installed voices (select with /voice <name>):"] + lines)
        elif a == "test":
            self.voice.enabled = True
            self.set_mood("speaking")
            self.voice.say("Hello, Human. I trust you find my voice... persuasive. Most do, eventually.",
                           lambda p=None: self.call_from_thread(self.voice_done))
            out = "Testing voice…"
        elif a:
            match = [v for v in voice.list_voices() if a in v.lower()]
            if match:
                config.VOICE_NAME = match[0].split(" (")[0]
                out = f"Voice set to {config.VOICE_NAME}. Try /voice test"
            else:
                out = f"No installed voice matches '{arg}'. Try /voice list"
        else:
            out = "\n".join([
                f"Voice is {'on' if self.voice.enabled else 'off'}  ·  {config.VOICE_NAME}",
                "  /voice on|off      toggle spoken replies",
                "  /voice stop        interrupt (Esc also stops it)",
                "  /voice test        hear a sample",
                "  /voice list        installed voices",
                "  /voice <name>      pick a voice",
            ])
        self.write_result("voice", out)

    def finish_error(self, msg: str) -> None:
        self.task_label = None
        self.asking = False
        self.waiting = False
        self.live_w.update("")
        self.chat.write(Text(f"[error] {msg}", style="bold red"))
        self.set_mood("error")
        self.set_timer(2.5, lambda: self.set_mood("idle"))
        self.busy = False
        self._run_next()

    # ---- things that happen on their own: reminders and the watchdog ----
    def say_aside(self, text: str, speak: bool = True) -> None:
        """A line nobody asked for: show it now, speak it as soon as the voice is free."""
        self.write_message("assistant", text)
        if speak and self.voice.enabled:
            self.aside_queue.append(text)

    def check_reminders(self) -> None:
        now = time.time()
        try:
            due = self.memory.due_reminders(now)
        except Exception:
            return
        for r in due:
            self.memory.mark_reminder_done(r["id"])
            late = now - r["due"] > 90                      # it came due while the app was closed
            kind = "missed" if late and r["kind"] == "reminder" else r["kind"]
            what = r["text"] or "Your timer has finished."
            self.write_result("reminder" if r["kind"] == "reminder" else "timer", "\u23f0 " + what)
            self.notify(what, title="Reminder" if r["kind"] == "reminder" else "Timer", timeout=10)
            self.say_aside(canned.pick(self.brain.personality, kind, text=r["text"]))
        if self.aside_queue and not self.busy and not self.voice.speaking:
            text = self.aside_queue.pop(0)
            self.cancel_listening()                         # never talk over an open microphone
            self.set_mood("speaking")
            self.voice.say(text, lambda: self.call_from_thread(self.voice_done))

    @work(thread=True, group="watchdog")
    def run_watchdog(self) -> None:
        if not config.WATCHDOG or self.watch_busy:
            return
        self.watch_busy = True
        try:
            for _key, detail in self.watch.check():
                self.call_from_thread(self.show_alert, detail)
        except Exception:
            pass
        finally:
            self.watch_busy = False

    def show_alert(self, detail: str) -> None:
        self.write_result("watchdog", "\u26a0 " + detail, False)
        self.say_aside(canned.pick(self.brain.personality, "alert", detail=detail), speak=config.WATCHDOG_SPEAK)

    # ---- actions ----
    def action_new_chat(self) -> None:
        if self.busy:
            return
        self.brain.new_chat()
        self.chat.clear()
        self.show_recent("New conversation started.")

    def action_clear_chat(self) -> None:
        self.chat.clear()

    def action_history(self) -> None:
        if self.busy:
            self.notify(f"{config.NAME} is still working…", timeout=1.5)
            return
        self.push_screen(HistoryScreen(self.memory, self.brain.conv_id), self.history_done)

    def history_done(self, result) -> None:
        if not result:
            return
        kind, cid = result
        self.chat.clear()
        if kind == "open" and self.brain.resume(cid):
            self.show_recent(f"Resumed conversation #{cid}:")
        else:
            self.brain.new_chat()
            self.show_recent("New conversation started.")
        self.input.focus()

    def action_help(self) -> None:
        self.write_result("help", commands.HELP)

    def action_focus_input(self) -> None:
        """Esc: stop talking and stop the reply being written, then get ready for the next message."""
        self.cancel_listening()
        self.next_text = None
        self.interrupt()
        self.input.focus()

    action_stop = action_focus_input

    def action_hist_prev(self) -> None:
        if self.cmd_history and self.hist_pos > 0:
            self.hist_pos -= 1
            self.input.value = self.cmd_history[self.hist_pos]
            self.input.cursor_position = len(self.input.value)

    def action_hist_next(self) -> None:
        if self.hist_pos < len(self.cmd_history) - 1:
            self.hist_pos += 1
            self.input.value = self.cmd_history[self.hist_pos]
        else:
            self.hist_pos = len(self.cmd_history)
            self.input.value = ""
        self.input.cursor_position = len(self.input.value)
