"""Spoken prompts in MiniDisc Manager's natural (offline) voices."""
import os
import sys

import natural_voice

# inside MiniDisc Manager (its needledrop folder) the voices beside it are used, not a second copy
_beside = os.path.join(os.path.dirname(os.path.dirname(sys.executable)), "tts")
if getattr(sys, "frozen", False) and os.path.isdir(os.path.join(_beside, "voices")):
    natural_voice.BUNDLE = _beside

if not os.path.exists(natural_voice.BUNDLE):          # running from source
    natural_voice.BUNDLE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "MiniDiscManager", "tts-bundle")


class Voice(natural_voice.NaturalVoiceMixin):
    def __init__(self, data):
        natural_voice.CACHE = os.path.join(str(data), "tts-cache")

    def choices(self, language=""):
        return [{"id": v["id"], "name": v["name"]} for v in self.nv_status()["voices"] if v["lang"] == (language or "en")]

    def pick(self, voice, language):
        """The chosen voice if it speaks this language, else that language's usual one."""
        language = language if language in natural_voice.DEFAULT else "en"
        return voice if voice.startswith(language + "_") else natural_voice.DEFAULT[language]

    def speak(self, text, voice):
        return self.nv_speak(text, voice or natural_voice.DEFAULT["en"]).get("audio", "")
