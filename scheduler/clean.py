"""No links and no keys in the public run logs (user 2026-12-31). install() cleans everything that a script prints, error texts too;
clean() is for texts that go into a file or an issue. Links to this repo's own pages on github.com stay."""
import re
import sys

RULES = [(re.compile(r"https?://(?!(?:www\.|api\.)?github\.com/)[^\s\"'<>)\]]+"), "(link)"),
         (re.compile(r"(?i)(with url: )\S+"), r"\1(link)"),          # requests writes the path with its parameters like this
         (re.compile(r"(?i)((?:access_token|refresh_token|client_secret|api_key|key|token)=)[^\s&\"']+"), r"\1(key)")]


def clean(text):
    for rule, new in RULES:
        text = rule.sub(new, text)
    return text


class Out:
    def __init__(self, raw):
        self.raw = raw

    def write(self, text):
        try:
            text = clean(text)
        except Exception:  # noqa: BLE001 - printing must never stop a post
            text = "(line not shown)\n"
        return self.raw.write(text)

    def __getattr__(self, name):
        return getattr(self.raw, name)


def install():
    if not isinstance(sys.stdout, Out):
        sys.stdout, sys.stderr = Out(sys.stdout), Out(sys.stderr)
