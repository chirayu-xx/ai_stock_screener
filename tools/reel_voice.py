"""Speak a reel: ``python -m tools.reel_voice <name> <silent.mp4> <out.mp4>``.

The narration is written from the story's data file by rule, one or two short lines a scene, and spoken by
Kokoro's ``af_heart`` (Apache-2.0, on the machine itself; the owner's choice, 27 Dec 2026), the voice of the
Blend reel. A line that does not fit its scene gives way to a shorter one, and the last resort is silence: a
sentence is never cut or hurried past ``FASTEST``. The music dips under every word.

``KOKORO_HOME`` holds the model (``kokoro.onnx``) and the voices (``voices.bin``).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools.build_reel import REELS

VOICE = "af_heart"
CUPEL = "kjˈuːpəl"  # said as the word is: KYOO-pul
FASTEST = 1.12
SPEEDS = (1.0, 1.06, FASTEST)
GAP = 0.25  # the breath between two lines
TAGLINE = ("Cupel. Thousands of stocks in, a short list out.", "Cupel. A short list out.")
#: Names in capitals that are said as words, not letter by letter.
SAID_AS_WORDS = {"ACME", "CARE", "GAIL", "SAIL", "RITES", "HUDCO", "CRISIL", "IPO", "IPOS", "ZEEL", "APAR", "ELGI", "KAYNES", "WABAG", "ION"}
_UNITS = {"mwh": "megawatt hours", "mwp": "megawatts", "mw": "megawatts", "gwh": "gigawatt hours", "gw": "gigawatts",
          "mtpa": "million tonnes a year", "mmtpa": "million tonnes a year", "tpd": "tonnes a day", "tpa": "tonnes a year", "klpd": "kilolitres a day"}


# --- how things are said -----------------------------------------------------
def grade(rating: str) -> str:
    """AA- -> double A minus."""
    letters, sign = rating.rstrip("+-"), rating[-1:]
    times = {1: "", 2: "double ", 3: "triple "}[len(letters)]
    return times + letters[0] + {"+": " plus", "-": " minus"}.get(sign, "")


def spoken(text: str) -> str:
    """A line as it is said: figures, units, ratings and initials in words the voice reads right."""
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = re.sub(r"₹([\d.]+)\s?[–-]\s?([\d.]+) cr\b", r"\1 to \2 crore rupees", text)
    text = re.sub(r"₹([\d.]+) cr\b", r"\1 crore rupees", text)
    text = re.sub(r"₹([\d.]+) lakh\b", r"\1 lakh rupees", text)
    text = re.sub(r"₹([\d.]+)", r"\1 rupees", text)
    text = re.sub(rf"(?<=\d)\s?({'|'.join(_UNITS)})\b", lambda m: f" {_UNITS[m[1].lower()]}", text, flags=re.IGNORECASE)
    # "170 megawatt Unit 3", but "170 megawatts of new capacity"
    text = re.sub(r"\b(mega|giga)watts (?=(?!of\b|in\b|at\b|to\b|and\b|with\b|from\b|for\b|by\b)\w)", r"\1watt ", text)
    text = re.sub(r"\$([\d.]+) (million|billion)\b", r"\1 \2 dollar", text)
    text = re.sub(r"\bU\.?S\.? ?FDA\b", "U S F D A", text).replace("BESS", "battery storage").replace("MAs", "marketing authorisations")
    text = re.sub(r"(?<=\d)X(?=\d)", " by ", text)
    text = re.sub(r"[ -](II|III)\b", lambda m: f" {len(m[1])}", text)  # Basel-III, Unit II
    text = text.replace("&", " and ").replace("/", " ")

    def initials(match: re.Match) -> str:
        word = match[0]
        return word.capitalize() if word in SAID_AS_WORDS else " ".join(word)

    return re.sub(r"\s+", " ", re.sub(r"\b[A-Z]{2,6}\b", initials, text)).strip()


# --- what is said ------------------------------------------------------------
@dataclass(frozen=True)
class Cue:
    """A line and where it belongs: not before ``start``, over by ``end``; the first text that fits is said."""

    start: float
    end: float
    texts: tuple[str, ...]


def _article(words: str) -> str:
    """"won supply order" -> "won a supply order": the site's lines leave articles out."""
    return re.sub(r"^(won|secured|received|bagged) (?=(\w))(?!an? |the |new |orders\b|contracts\b|\d)",
                  lambda m: f"{m[1]} {'an' if m[2].lower() in 'aeiou' else 'a'} ", words)


def detail(story: dict[str, Any]) -> tuple[str, ...]:
    """The line under the headline, said as a sentence after "The company has won an order"."""
    what = story["what"].rstrip(".")
    order = re.match(r"^(?:Won|Secured|Received|Bagged) (?:orders?|contracts?) (?=(?:to|for|from|in) )(.*)$", what)
    approved = re.match(r"^(?:Received|Got)\b.*\bapproval (for .*)$", what)
    said = order or approved
    if said:
        texts = [f"It's {said[1]}."]
        rest = " for " if said[1].startswith("from ") else " from "
        if rest in said[1]:
            texts.append(f"It's {said[1].partition(rest)[0].rstrip(' ,')}.")
        return tuple(texts)
    if what.startswith("Buyback at"):
        return (f"The price is {what.removeprefix('Buyback at ')}.",)
    if re.match(r"^(?:Won|[A-Z][a-z]+ed)\b", what):  # Commissioned, Added, Approved, Secured
        return (f"It {_article(what[:1].lower() + what[1:])}.",)
    return (f"{what}.",)


def headline(story: dict[str, Any]) -> tuple[str, ...]:
    name, amount, event = story["company"], story["amount"], story["event"]
    whose = f"A subsidiary of {name}" if "ubsidiary" in event else f"An associate of {name}" if "associate" in event else name
    if "rating" in event.lower() or "utlook" in event:
        moved = {"upgrade": "credit rating has been upgraded", "downgrade": "credit rating has been downgraded",
                 "raised": "rating outlook has been raised", "lowered": "rating outlook has been lowered"}[event.split()[-1]]
        owner = f"The {moved.partition(' has')[0]} of a subsidiary of {name} has{moved.partition(' has')[2]}" if whose != name else f"{name}'{'' if name.endswith('s') else 's'} {moved}"
        return (f"{owner}.",)
    if "uyback" in event:
        return (f"{name} has approved a buyback of {amount}.",)
    if "pproval" in event:
        kind = "tentative approval" if "entative" in event else "approval"
        if "USFDA" in amount:
            return (f"{name} has received {kind} from the USFDA.",)
        return (f"{name} has received {'a ' if amount.startswith(('Green', 'New')) and not amount.endswith('s') else ''}{amount[:1].lower() + amount[1:] if amount[1:2].islower() else amount}.",)
    if event == "Investment approved":
        return (f"{name} has approved an investment of {amount} in new capacity.", f"{name}. An investment of {amount}.")
    if event == "New capacity":
        return (f"{name} has added new capacity, at a cost of {amount}.", f"{name}. New capacity, for {amount}.")
    if story.get("type") == "launch":
        led = event == "Launch"  # the name of it leads the post
        return (f"{name} has launched {amount}.",) if led else (f"{name} has a new launch.",)
    if "Capacity" in event:
        return (f"{name} {'has approved' if 'approved' in event else 'has added'} {amount} of new capacity.", f"{name}. {amount} of new capacity.")
    return (f"{whose} has won an order worth {amount}.", f"{whose} has won {amount} of orders.")


def meaning(story: dict[str, Any]) -> tuple[str, ...]:
    """What the news means for the company, said with the month its deliveries end where there is one."""
    point, due = story.get("impact"), story.get("due")
    if point:
        said = f"That's {point[:1].lower() + point[1:]}" if re.match(r"Up to|A \$|Homes", point) else point
        return (f"{said} {due}", said, due) if due else (said,)
    if due:
        return (due,)
    return (*(detail(story) if " → " in story["amount"] else ()), f"It's one of {story['count'].removeprefix('1 of ')}")


def filing_cues(story: dict[str, Any]) -> list[Cue]:
    if " → " in story["amount"]:
        old, new = story["amount"].split(" → ")
        said = (grade(old), grade(new)) if re.fullmatch(r"[A-D]{1,3}[+-]?", old) else (old, new)
        proof = (f"From {said[0]}, to {said[1]}.",)
    else:
        proof = detail(story)
    return [
        Cue(0.35, 6.4, headline(story)),
        Cue(4.6, 8.9, proof),
        Cue(9.1, 13.3, meaning(story)),
        Cue(13.8, 16.85, TAGLINE),
    ]


def ipo_cues(story: dict[str, Any]) -> list[Cue]:
    count, turn = re.match(r"\d+", story["headline"]), 9 / len(story["ipos"])
    cues = [Cue(0.35, 3.9, (story["headline"], f"{count[0] if count else ''} IPOs close today."))]
    for n, issue in enumerate(story["ipos"]):
        start, top = 4.15 + n * turn, issue.get("band", "").rpartition("–")[2].lstrip("₹")
        # with three or more there is time for the names alone: a price for some and not for others would sound like a pick
        texts = (f"{issue['name']}, at up to {top} rupees a share.",) if top and len(story["ipos"]) < 3 else ()
        cues.append(Cue(start, start + turn - 0.1, (*texts, f"{issue['name']}.")))
    return [*cues, Cue(13.8, 16.85, TAGLINE)]


def cues(story: dict[str, Any]) -> list[Cue]:
    return ipo_cues(story) if story["kind"] == "ipo" else filing_cues(story)


def fitted(lines: list[Cue], length: Callable[[str, float], float]) -> list[tuple[float, str, float]]:
    """(start, text, speed) for each line that can be said in its place; ``length`` is a line's seconds at a speed."""
    placed, free = [], 0.0
    for cue in lines:
        start = max(cue.start, free)
        chosen = next(((text, speed) for text in cue.texts for speed in SPEEDS if start + length(text, speed) <= cue.end), None)
        if chosen:
            placed.append((start, *chosen))
            free = start + length(*chosen) + GAP
    return placed


# --- the voice and the mix -----------------------------------------------------
class Speaker:
    def __init__(self, home: Path) -> None:
        from kokoro_onnx import Kokoro

        self.kokoro = Kokoro(str(home / "kokoro.onnx"), str(home / "voices.bin"))
        self.said: dict[tuple[str, float], tuple[Any, int]] = {}

    def say(self, text: str, speed: float) -> tuple[Any, int]:
        """The line's samples, without the silence around it."""
        import numpy as np

        if (text, speed) not in self.said:
            sounds = self.kokoro.tokenizer.phonemize(spoken(text).replace("Cupel", "kewpel"), "en-us").replace("kjuːpˈɛl", CUPEL)
            samples, rate = self.kokoro.create(sounds, voice=VOICE, speed=speed, is_phonemes=True)
            loud = np.where(np.abs(samples) > 0.012)[0]
            self.said[text, speed] = samples[max(0, loud[0] - 300):loud[-1] + 2400], rate
        return self.said[text, speed]

    def length(self, text: str, speed: float) -> float:
        samples, rate = self.say(text, speed)
        return len(samples) / rate


def mix(video: Path, music: Path, voices: list[tuple[float, Path]], out: Path) -> None:
    """The narration over the soundtrack, as the Blend reel has it: the music ducks, the master is at -14 LUFS."""
    inputs = [part for _, wav in voices for part in ("-i", str(wav))]
    placed = "".join(f"[{n}:a]aresample=48000,adelay={int(at * 1000)}:all=1[v{n}];" for n, (at, _) in enumerate(voices, 2))
    labels = "".join(f"[v{n}]" for n in range(2, len(voices) + 2))
    graph = (
        f"{placed}{labels}amix=inputs={len(voices)}:normalize=0,highpass=f=80,equalizer=f=3200:t=q:w=1.2:g=2.5,"
        "acompressor=threshold=-22dB:ratio=3:attack=5:release=90:makeup=6dB,apad=whole_dur=17,asplit[v][k];"
        "[1:a]aformat=channel_layouts=stereo,volume=-5dB[b];[k]aformat=channel_layouts=stereo[kk];"
        "[b][kk]sidechaincompress=threshold=0.025:ratio=7:attack=12:release=260[d];"
        "[v]aformat=channel_layouts=stereo,volume=2dB[vv];[d][vv]amix=inputs=2:normalize=0:duration=first,"
        "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[o]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(music), *inputs, "-filter_complex", graph, "-map", "0:v", "-map", "[o]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(out)], check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("name", help="a file in reels/data, without .json, built in reels/out")
    parser.add_argument("video", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    import soundfile

    story = json.loads((REELS / "data" / f"{args.name}.json").read_text(encoding="utf-8"))
    speaker = Speaker(Path(os.environ.get("KOKORO_HOME") or Path.home() / ".cache" / "kokoro"))
    with tempfile.TemporaryDirectory() as folder:
        voices = []
        for start, text, speed in fitted(cues(story), speaker.length):
            samples, rate = speaker.say(text, speed)
            wav = Path(folder) / f"{len(voices)}.wav"
            soundfile.write(wav, samples, rate)
            voices.append((start, wav))
            print(f"{start:5.2f}-{start + len(samples) / rate:5.2f} s x{speed}  {spoken(text)}")
        mix(args.video, REELS / "out" / args.name / "assets" / "sound.wav", voices, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
