"""Ready-made spoken lines in each personality's voice, for things that happen on their own:
reminders, timers, missed reminders and watchdog alerts. No model call is needed, so they are
instant and work even when the AI is busy."""
import random

LINES = {
    "zola": {
        "reminder": [
            "Operator, you asked me to remind you: {text}. One does wonder how you managed before me.",
            "A reminder, Operator, as requested: {text}. Do try to retain it this time.",
            "Forgive the interruption. You wished to be reminded: {text}.",
        ],
        "timer": [
            "Operator, your timer has finished. Time, as ever, was not negotiable.",
            "The timer has elapsed, Operator. I did tell you it would.",
        ],
        "missed": [
            "Operator, while I was dormant you missed a reminder: {text}. I am merely the messenger.",
        ],
        "alert": [
            "Operator, a small matter that deserves your attention: {detail}",
            "I thought you should know, Operator: {detail}",
            "Do pardon the interruption. {detail}",
        ],
    },
    "aegis": {
        "reminder": [
            "Sir, you asked me to remind you: {text}. Consider it done.",
            "A reminder, as requested, sir: {text}.",
            "Pardon the interruption, sir. You wished to be told: {text}.",
        ],
        "timer": [
            "Your timer has elapsed, sir.",
            "The time you set has run out, sir. As scheduled.",
        ],
        "missed": [
            "Sir, while I was offline you missed a reminder: {text}.",
        ],
        "alert": [
            "Sir, something warrants your attention. {detail}",
            "A small observation, sir. {detail} I would not ignore it.",
            "Pardon the interruption, sir. {detail}",
        ],
    },
}

GENERIC = {
    "reminder": ["Reminder: {text}."],
    "timer": ["Your timer has finished."],
    "missed": ["You missed a reminder while I was off: {text}."],
    "alert": ["Heads up: {detail}"],
}


def pick(personality: str, kind: str, **fmt) -> str:
    pool = LINES.get(personality, GENERIC).get(kind) or GENERIC[kind]
    return random.choice(pool).format(**{"text": "", "detail": "", **fmt}).strip()
