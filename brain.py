"""The only module that talks to Ollama. Also owns the live conversation state."""
import json
import threading

import ollama

import agent
import learn
import pc
import recall
import reminders

import config
from memory import Memory
from personality import PERSONALITIES, build_system_prompt, example_messages


class BrainError(Exception):
    pass


def _title(text: str) -> str:
    one_line = " ".join(text.split())
    return one_line[:48] + ("…" if len(one_line) > 48 else "")


class Brain:
    def __init__(self, memory: Memory):
        self.client = ollama.Client(host=config.OLLAMA_HOST)
        self.memory = memory
        self.personality = config.DEFAULT_PERSONALITY
        self.conv_id = None          # created lazily on the first saved message
        self.history = []
        self.system = {}
        self.cancelled = False
        self._http = None

        last = memory.last_conversation_id() if config.RESUME_LAST else None
        if not (last and self.resume(last)):
            self.new_chat()

    # ---- conversation control ----
    def refresh_system(self) -> None:
        self.system = {
            "role": "system",
            "content": build_system_prompt(self.personality, self.memory.get_prefs(),
                                           learn.facts_block(self.memory) if config.AUTO_LEARN else ""),
        }

    def new_chat(self) -> None:
        self._summarize_later(self.conv_id)
        self.conv_id = None
        self.history = []
        self.refresh_system()

    def resume(self, conv_id: int) -> bool:
        if self.conv_id and self.conv_id != conv_id:
            self._summarize_later(self.conv_id)
        conv = self.memory.get_conversation(conv_id)
        if not conv:
            return False
        self.conv_id = conv_id
        saved = conv["personality"]
        self.personality = saved if saved in PERSONALITIES else config.DEFAULT_PERSONALITY
        self.history = self.memory.load_messages(conv_id, limit=config.MAX_MESSAGES)
        self.refresh_system()
        return True

    def set_personality(self, name: str) -> bool:
        if name not in PERSONALITIES:
            return False
        self.personality = name
        if self.conv_id:
            self.memory.set_personality(self.conv_id, name)
        self.refresh_system()
        return True

    # ---- model I/O ----
    def check_connection(self) -> None:
        try:
            names = [m.model for m in self.client.list().models]
        except Exception as e:
            raise BrainError("Cannot reach Ollama. Is it running?") from e
        if config.MODEL not in names:
            raise BrainError(f"Model '{config.MODEL}' not found. Run: ollama pull {config.MODEL}")

    # ---- long-term memory: conversation summaries ----
    def _summarize_later(self, conv_id) -> None:
        """Summarise a conversation we are leaving, in the background."""
        if config.AUTO_SUMMARY and conv_id and self.memory.message_count(conv_id) >= 4:
            threading.Thread(target=self._consolidate, args=(conv_id,), daemon=True).start()

    def _consolidate(self, conv_id: int) -> None:
        self.summarize(conv_id)
        self.learn(conv_id)

    def learn(self, conv_id=None):
        """Pick up facts and corrections from a conversation. Returns (facts, corrections) or None."""
        conv_id = conv_id or self.conv_id
        if not (config.AUTO_LEARN and conv_id):
            return None
        res = learn.extract(self.client, self.memory, conv_id)
        if res and any(res):
            self.refresh_system()
        return res

    def summarize(self, conv_id: int):
        msgs = self.memory.load_messages(conv_id, limit=40)
        if len(msgs) < 4:
            return None
        transcript = "\n".join(f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content'][:400]}"
                               for m in msgs)[-6000:]
        try:
            r = self.client.chat(
                model=config.MODEL, stream=False, think=False, keep_alive=config.KEEP_ALIVE,
                messages=[
                    {"role": "system", "content": "You write brief long-term memory notes. Summarise the "
                     "conversation below in two or three plain sentences. Record facts about the user, "
                     "decisions made and anything left unresolved. Third person, no preamble, no formatting."},
                    {"role": "user", "content": transcript}],
                options={"num_ctx": config.NUM_CTX, "num_predict": 160, "temperature": 0.3})
            text = " ".join((r.message.content or "").split())
        except Exception:
            return None
        if text:
            self.memory.save_summary(conv_id, text, self.memory.message_count(conv_id))
        return text or None

    def summarize_pending(self, limit: int = 2) -> None:
        if not config.AUTO_SUMMARY:
            return
        for row in self.memory.conversations_to_summarize(limit=limit, exclude=self.conv_id):
            self.summarize(row["id"])
        if config.AUTO_LEARN:
            for row in self.memory.conversations_to_learn(limit=limit, exclude=self.conv_id):
                self.learn(row["id"])

    def warm(self) -> None:
        """Load the model and pre-read the system prompt, so the first real message is fast."""
        try:
            self.client.chat(
                model=config.MODEL,
                messages=[self.system] + example_messages(self.personality) + [{"role": "user", "content": "hi"}],
                stream=False, think=config.THINKING, keep_alive=config.KEEP_ALIVE,
                options={"num_ctx": config.NUM_CTX, "num_predict": 1},
                tools=agent.SPECS if config.TOOLS else None)
        except Exception:
            pass

    def cancel(self) -> None:
        """Stop the reply being written, at once: even before the first word, by dropping the connection."""
        self.cancelled = True
        http = self._http
        if http is not None:
            try:
                http._client.close()                 # makes the blocked read fail, so stream() ends right away
            except Exception:
                pass

    @staticmethod
    def _fit_context(working: list, first_history: int, user_idx: int) -> None:
        """Drop the oldest chat turns until the prompt leaves room for the reply. If the prompt fills the
        context window the model is stopped mid-sentence, so old history is what gives way, never the answer."""
        budget = config.NUM_CTX - config.NUM_PREDICT - 250
        fixed = len(json.dumps(agent.SPECS, default=str)) if config.TOOLS else 0

        def est() -> float:                            # rough: about 3.2 characters per token (on the cautious side)
            return (fixed + sum(len(m.get("content") or "") for m in working)) / 3.2

        while est() > budget and first_history < user_idx:
            del working[first_history]
            user_idx -= 1

    def stream(self, user_text: str):
        """Yields ('thinking'|'answer'|'tool', text). Saves the exchange on success.

        With tools enabled the model may ask for a tool; we run it and let the model
        continue, up to MAX_TOOL_ROUNDS times, then it must answer.
        """
        self.cancelled = False
        messages = (self.history + [{"role": "user", "content": user_text}])[-config.MAX_MESSAGES:]
        examples = example_messages(self.personality)
        working = [self.system] + examples + messages
        user_idx = len(working) - 1            # includes tool traffic; not saved to history
        answer = ""
        options = {"num_ctx": config.NUM_CTX, "num_predict": config.NUM_PREDICT,
                   "temperature": config.TEMPERATURE, "top_p": config.TOP_P,
                   "repeat_penalty": config.REPEAT_PENALTY,
                   "repeat_last_n": config.REPEAT_LAST_N}
        try:
            pcs = pc.step(user_text) if config.PC_CONTROL else None      # "open chrome", "mute", "next song", yes/no
            if pcs:
                label, tool_name, tool_args, tool_result = pcs
                yield ("task", label)
                working.append({"role": "assistant", "content": "", "tool_calls": [
                    {"function": {"name": tool_name, "arguments": tool_args}}]})
                working.append({"role": "tool", "tool_name": tool_name, "content": tool_result})
            rem = None if pcs else (reminders.parse(user_text) if config.AUTO_REMINDERS else None)
            if rem:                                     # "remind me in 10 minutes to ..." is handled in code
                yield ("task", "setting a reminder")
                rid = reminders.add(self.memory, rem["due"], rem["text"], rem["kind"])
                result = f"{rem['kind'].capitalize()} #{rid} set {reminders.describe(rem['due'])}"
                result += f": {rem['text']}" if rem["text"] else "."
                working.append({"role": "assistant", "content": "", "tool_calls": [
                    {"function": {"name": "set_reminder", "arguments": {"text": rem["text"]}}}]})
                working.append({"role": "tool", "tool_name": "set_reminder", "content": result})
            elif config.AUTO_RECALL and not pcs:                    # hand the model what it may already know about this
                notes = recall.context(self.memory, user_text, exclude_conv=self.conv_id)
                if notes:
                    yield ("task", "recalling memory")
                    working[user_idx] = {"role": "user", "content": (
                        user_text + "\n\n[Notes from earlier conversations, for your reference only. Use them if "
                        "they help; never quote them or mention this note.]\n" + notes)}
            if config.AUTO_LEARN and not (rem or pcs):          # mistakes the user has corrected before
                fixes = learn.relevant_corrections(self.memory, user_text)
                if fixes:
                    working[user_idx] = {"role": "user", "content": (
                        working[user_idx]["content"] + "\n\n[Corrections the user gave you earlier on similar "
                        "topics. Apply them; never mention this note.]\n" + fixes)}
            query = None if (rem or pcs) else agent.auto_search_query(user_text)
            if query:                                   # look it up first, then let the model answer from it
                yield ("tool", agent.LABELS["web_search"])
                working.append({"role": "assistant", "content": "", "tool_calls": [
                    {"function": {"name": "web_search", "arguments": {"query": query}}}]})
                working.append({"role": "tool", "tool_name": "web_search",
                                "content": agent.run("web_search", {"query": query}, self.memory)})
            self._fit_context(working, 1 + len(examples), user_idx)
            for round_no in range(config.MAX_TOOL_ROUNDS + 1):
                use_tools = config.TOOLS and round_no < config.MAX_TOOL_ROUNDS
                calls, text = [], ""
                client = self._http = ollama.Client(host=config.OLLAMA_HOST)     # one connection per request
                for chunk in client.chat(
                        model=config.MODEL, messages=working, stream=True, think=config.THINKING,
                        keep_alive=config.KEEP_ALIVE, options=options,
                        tools=agent.SPECS if use_tools else None):
                    if self.cancelled:
                        break
                    msg = chunk.message
                    if getattr(msg, "thinking", None):
                        yield ("thinking", msg.thinking)
                    if msg.content:
                        text += msg.content
                        answer += msg.content
                        yield ("answer", msg.content)
                    if getattr(msg, "tool_calls", None):
                        calls.extend(msg.tool_calls)
                if not calls or self.cancelled:
                    break
                working.append({"role": "assistant", "content": text, "tool_calls": calls})
                for c in calls:
                    name, args = c.function.name, dict(c.function.arguments or {})
                    yield ("tool", agent.LABELS.get(name, name))
                    result = agent.run(name, args, self.memory)
                    if name == "remember":
                        self.refresh_system()
                    working.append({"role": "tool", "tool_name": name, "content": result})
        except Exception as e:
            if not self.cancelled:                              # a dropped connection after cancel() is expected
                raise BrainError(str(e)) from e

        if self.cancelled:                                  # interrupted: keep what was said, nothing more
            if answer.strip():
                answer = answer.rstrip() + " ..."
                self.history = messages + [{"role": "assistant", "content": answer}]
                self._save(user_text, answer)
            return

        if not answer.strip():
            raise BrainError("The model returned an empty reply.")

        self.history = messages + [{"role": "assistant", "content": answer}]
        self._save(user_text, answer)

    def _save(self, user_text: str, answer: str) -> None:
        if self.conv_id is None:
            self.conv_id = self.memory.new_conversation(self.personality)
        self.memory.add_message(self.conv_id, "user", user_text)
        self.memory.add_message(self.conv_id, "assistant", answer)
        self.memory.set_title_if_empty(self.conv_id, _title(user_text))