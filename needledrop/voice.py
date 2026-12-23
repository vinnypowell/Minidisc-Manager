"""Spoken prompts in MiniDisc Manager's natural (offline) voices."""
import os

import natural_voice

if not os.path.exists(natural_voice.BUNDLE):          # running from source
    natural_voice.BUNDLE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "MiniDiscManager", "tts-bundle")


class Voice(natural_voice.NaturalVoiceMixin):
    def __init__(self, data):
        natural_voice.CACHE = os.path.join(str(data), "tts-cache")

    def choices(self):
        return [{"id": v["id"], "name": v["name"]} for v in self.nv_status()["voices"] if v["lang"] == "en"]

    def speak(self, text, voice):
        return self.nv_speak(text, voice or natural_voice.DEFAULT["en"]).get("audio", "")
