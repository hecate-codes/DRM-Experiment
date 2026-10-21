from __future__ import annotations

import csv
import json
import random
import re
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from psychopy import core, event, sound, visual
except ImportError:  # Keep the setup screen usable enough to explain the missing dependency.
    core = event = sound = visual = None

import tkinter as tk
from tkinter import messagebox, ttk


CODE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = CODE_DIR.parent
SETUP_DIR = PROJECT_DIR / "setup"
WORDLISTS_FILE = SETUP_DIR / "wordlists_full.json"
INSTRUCTIONS_FILE = SETUP_DIR / "instructions.json"
CONFIG_FILE = SETUP_DIR / "config.json"
LANGUAGES = {
    "english": "English",
    "danish": "Danish",
    "spanish": "Spanish",
    "polish": "Polish",
}
VERSION_LABELS = {
    1: "Version 1 · One word at a time",
    2: "Version 2 · Whole list in a grid",
}
RESPONSE_LABELS = {
    "english": ("Yes", "No"),
    "danish": ("Ja", "Nej"),
    "spanish": ("Sí", "No"),
    "polish": ("Tak", "Nie"),
}
RECOGNITION_QUESTIONS = {
    "english": "Have you seen this word before?",
    "danish": "Har du set dette ord før?",
    "spanish": "¿Has visto esta palabra antes?",
    "polish": "Czy widziałeś(-aś) to słowo wcześniej?",
}
CSV_FIELDS = [
    "participant_id", "experiment_id", "started_at", "language", "language_order",
    "wordlist_id", "wordlist_position", "trial_position", "word", "response",
    "is_old", "item_type", "reaction_time_seconds", "answered_at",
]
BUTTON_CENTER_Y = -0.1
BUTTON_HEIGHT = 0.17
BUTTON_SHADOW_OFFSET = 0.016


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_config() -> dict[str, Any]:
    defaults = {
        "fixation_duration": 1.0,
        "list_label_duration": 1.0,
        "word_duration": 1.5,
        "inter_word_interval": 0.5,
        "wordlist_duration": 17.5,
        "recall_duration": 20.0,
        "rest_duration": 120.0,
        "button_feedback_duration": 0.12,
        "timing_poll_interval": 0.02,
        "input_poll_interval": 0.01,
        "output_directory": "data",
    }
    if CONFIG_FILE.exists():
        loaded = load_json(CONFIG_FILE)
        if not isinstance(loaded, dict):
            raise ValueError("config.json must contain a JSON object.")
        # JSON has no comment syntax. Keep explanatory text in a reserved field
        # and exclude it from the experiment settings passed to the session.
        loaded.pop("_comments", None)
        # Older configs included a recognition blank interval; recognition now
        # advances directly to the next word after each response.
        loaded.pop("recognition_inter_trial_interval", None)
        defaults.update(loaded)
    duration_keys = (
        "fixation_duration", "list_label_duration", "word_duration", "inter_word_interval", "wordlist_duration",
        "recall_duration", "rest_duration",
        "button_feedback_duration", "timing_poll_interval", "input_poll_interval",
    )
    for key in duration_keys:
        try:
            defaults[key] = float(defaults[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} in config.json must be a number.") from exc
        if defaults[key] < 0:
            raise ValueError(f"{key} in config.json cannot be negative.")
    if defaults["word_duration"] <= 0:
        raise ValueError("word_duration must be greater than zero.")
    if defaults["wordlist_duration"] <= 0:
        raise ValueError("wordlist_duration must be greater than zero.")
    for key in ("timing_poll_interval", "input_poll_interval"):
        if defaults[key] <= 0:
            raise ValueError(f"{key} in config.json must be greater than zero.")
    return defaults


def classify_recognition(word: str, language_data: dict[str, Any]) -> tuple[bool, str]:
    if word in language_data["wordlist"]:
        return True, "studied"
    if word == language_data["critical_lure"]:
        return False, "critical_lure"
    if word in language_data["unrelated"]:
        return False, "unrelated"
    return False, "other"


def validate_inputs(wordlists: Any, instructions: Any) -> None:
    if not isinstance(wordlists, list) or len(wordlists) < 2 or len(wordlists) % 2:
        raise ValueError("wordlists_full.json must contain an even number of at least two wordlists.")
    if not isinstance(instructions, dict):
        raise ValueError("instructions.json must contain an object keyed by language.")
    for language in LANGUAGES:
        if not isinstance(instructions.get(language), str) or not instructions[language].strip():
            raise ValueError(f"instructions.json is missing instructions for {language}.")
    prompts = instructions.get("recall_prompt")
    if not isinstance(prompts, dict) or any(not isinstance(prompts.get(language), str) or not prompts[language].strip() for language in LANGUAGES):
        raise ValueError("instructions.json must include a recall_prompt for all four languages.")
    ids: set[str] = set()
    for item in wordlists:
        if not isinstance(item, dict) or "id" not in item:
            raise ValueError("Every wordlist must be an object with an id.")
        item_id = str(item["id"])
        if item_id in ids:
            raise ValueError(f"Duplicate wordlist id: {item_id}.")
        ids.add(item_id)
        for language in LANGUAGES:
            data = item.get(language)
            required = ("critical_lure", "wordlist", "unrelated", "recognition")
            if not isinstance(data, dict) or any(key not in data for key in required):
                raise ValueError(f"Wordlist {item_id} is missing {language} data.")
            if not all(isinstance(data[key], list) for key in ("wordlist", "unrelated", "recognition")):
                raise ValueError(f"Wordlist {item_id} has invalid word arrays for {language}.")


class ResultWriter:
    """Persist the current session after each recognition response."""

    def __init__(self, output_dir: Path, participant_id: str, session: dict[str, Any]):
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
        safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", participant_id).strip("_") or "participant"
        self.base = output_dir / f"{safe_id}_{stamp}"
        self.session = session
        self.json_path = self.base.with_suffix(".json")
        self.csv_path = self.base.with_suffix(".csv")
        self.save()

    def save(self) -> None:
        temp_path = self.json_path.with_suffix(".json.tmp")
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(self.session, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        temp_path.replace(self.json_path)
        with self.csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(self.session["responses"])


class Experiment:
    def __init__(self, participant_id: str, languages: list[str], version: int, config: dict[str, Any], wordlists: list[dict[str, Any]], instructions: dict[str, str]):
        self.participant_id = participant_id
        self.languages = languages
        self.version = version
        self.config = config
        self.wordlists = wordlists
        self.instructions = instructions
        self.study_word_orders: dict[tuple[str, str], list[str]] = {}
        self.recognition_word_orders: dict[tuple[str, str], list[str]] = {}
        self.window = None
        self.mouse = None
        self.session: dict[str, Any] = {}
        self.writer: ResultWriter | None = None
        self.fixation_beep = None

    def check_escape(self) -> None:
        if "escape" in event.getKeys(keyList=["escape"]):
            raise KeyboardInterrupt("Experiment stopped by experimenter.")

    def wait(self, seconds: float) -> None:
        deadline = core.getTime() + seconds
        while core.getTime() < deadline:
            self.check_escape()
            core.wait(min(self.config["timing_poll_interval"], max(0, deadline - core.getTime())))

    def show_text(self, text: str, height: float = 0.06, wrapWidth: float = 1.45, pos: tuple[float, float] = (0, 0), color: str = "white") -> visual.TextStim:
        stimulus = visual.TextStim(self.window, text=text, color=color, height=height, pos=pos, wrapWidth=wrapWidth, units="height")
        stimulus.draw()
        return stimulus

    def show_study_list_intro(self, list_position: int) -> None:
        self.window.color = "black"
        self.show_text(f"List {list_position}", height=0.06, pos=(0, 0.3), color="#A9C7E8")
        self.show_text("+", height=0.09, pos=(0, 0))
        self.window.flip()
        assert self.fixation_beep is not None
        self.fixation_beep.play()
        self.wait(self.config["fixation_duration"])

    def show_list_label(self, list_position: int) -> None:
        self.window.color = "black"
        self.show_text(f"List {list_position}", height=0.06, color="#A9C7E8")
        self.window.flip()
        self.wait(self.config["list_label_duration"])

    def show_recall_prompt(self, language: str) -> None:
        self.window.color = "black"
        self.show_text(self.instructions["recall_prompt"][language], height=0.045, color="white")
        self.window.flip()
        self.wait(self.config["recall_duration"])

    def show_study_wordlist(self, words: list[str]) -> None:
        self.window.color = "black"
        for index, word in enumerate(words):
            row, column = divmod(index, 3)
            visual.TextStim(
                self.window,
                text=word,
                color="white",
                height=0.05,
                pos=(-0.48 + column * 0.48, 0.32 - row * 0.16),
                wrapWidth=0.46,
                units="height",
            ).draw()
        self.window.flip()
        self.wait(self.config["wordlist_duration"])

    def present_study(self, assigned: dict[str, list[dict[str, Any]]], start_position: int = 1) -> None:
        for language_order, language in enumerate(self.languages, start=1):
            if language not in assigned:
                continue
            for list_position, item in enumerate(assigned[language], start=start_position):
                self.show_study_list_intro(list_position)
                if self.version == 2:
                    words = self.study_word_orders[(language, str(item["id"]))]
                    self.show_study_wordlist(words)
                else:
                    words = self.study_word_orders[(language, str(item["id"]))]
                    for word in words:
                        self.show_text(word, height=0.09)
                        self.window.flip()
                        self.wait(self.config["word_duration"])
                        self.window.color = "black"
                        self.window.flip()
                        self.wait(self.config["inter_word_interval"])
                self.window.color = "black"
                self.window.flip()
                self.show_recall_prompt(language)

    def draw_choice_buttons(self, language: str, mouse_pos: tuple[float, float], pressed: str | None = None) -> None:
        old_label, new_label = RESPONSE_LABELS[language]
        for x, label, choice in ((-0.53, old_label, "old"), (0.53, new_label, "new")):
            hovered = self.button_hit(mouse_pos, x)
            if pressed == choice:
                fill, outline = "#14543E", "#8FE0B8"
            elif hovered:
                fill, outline = ("#2457A6" if choice == "old" else "#267557"), "#FFFFFF"
            else:
                fill, outline = ("#172A40" if choice == "old" else "#17382F"), ("#6E93C0" if choice == "old" else "#72A78F")
            # A subtle offset panel gives the controls depth while keeping them clear on black.
            visual.Rect(self.window, width=0.66, height=BUTTON_HEIGHT, pos=(x, BUTTON_CENTER_Y - BUTTON_SHADOW_OFFSET), lineColor="#000000", fillColor="#080D13", units="height").draw()
            visual.Rect(self.window, width=0.66, height=BUTTON_HEIGHT, pos=(x, BUTTON_CENTER_Y), lineColor=outline, lineWidth=1.5, fillColor=fill, units="height").draw()
            visual.TextStim(self.window, text=label, color="white", height=0.04, bold=True, pos=(x, BUTTON_CENTER_Y), units="height").draw()

    @staticmethod
    def button_hit(position: tuple[float, float], x: float) -> bool:
        return abs(position[0] - x) <= 0.33 and abs(position[1] - BUTTON_CENTER_Y) <= BUTTON_HEIGHT / 2

    def get_response(self, language: str) -> tuple[str, float]:
        timer = core.Clock()
        self.mouse.clickReset()
        # A click can still be held when the next trial starts. Only accept a
        # fresh press edge so that one physical click can answer one word.
        mouse_was_down = bool(self.mouse.getPressed()[0])
        question_stimulus = visual.TextStim(
            self.window,
            text=RECOGNITION_QUESTIONS[language],
            color="#A9C7E8",
            height=0.045,
            pos=(0, 0.36),
            wrapWidth=1.45,
            units="height",
        )
        word_stimulus = visual.TextStim(self.window, text=self.current_word, color="white", height=0.09, pos=(0, 0.12), wrapWidth=1.45, units="height")
        while True:
            self.check_escape()
            keys = event.getKeys(keyList=["left", "right", "1", "2"])
            if keys:
                return ("old" if keys[-1] in ("left", "1") else "new", timer.getTime())
            buttons, times = self.mouse.getPressed(getTime=True)
            pos = self.mouse.getPos()
            clicked_choice = None
            mouse_is_down = bool(buttons[0])
            new_mouse_press = mouse_is_down and not mouse_was_down
            mouse_was_down = mouse_is_down
            if new_mouse_press:
                if self.button_hit(pos, -0.53):
                    clicked_choice = "old"
                elif self.button_hit(pos, 0.53):
                    clicked_choice = "new"
                if clicked_choice:
                    rt = times[0] if times and times[0] is not None else timer.getTime()
                    question_stimulus.draw()
                    word_stimulus.draw()
                    self.draw_choice_buttons(language, pos, pressed=clicked_choice)
                    self.window.flip()
                    core.wait(self.config["button_feedback_duration"])
                    return clicked_choice, rt
            question_stimulus.draw()
            word_stimulus.draw()
            self.draw_choice_buttons(language, pos)
            self.window.flip()

    def present_recognition(self, assigned: dict[str, list[dict[str, Any]]], start_position: int = 1) -> None:
        for language_order, language in enumerate(self.languages, start=1):
            if language not in assigned:
                continue
            for list_position, item in enumerate(assigned[language], start=start_position):
                self.show_list_label(list_position)
                data = item[language]
                recognition_words = self.recognition_word_orders[(language, str(item["id"]))]
                for trial_position, word in enumerate(recognition_words, start=1):
                    self.current_word = word
                    response, rt = self.get_response(language)
                    is_old, item_type = classify_recognition(word, data)
                    self.session["responses"].append({
                        "participant_id": self.participant_id,
                        "experiment_id": self.session["metadata"]["experiment_id"],
                        "started_at": self.session["metadata"]["started_at"],
                        "language": language,
                        "language_order": language_order,
                        "wordlist_id": item["id"],
                        "wordlist_position": list_position,
                        "trial_position": trial_position,
                        "word": word,
                        "response": response,
                        "response_label": RESPONSE_LABELS[language][0 if response == "old" else 1],
                        "is_old": is_old,
                        "item_type": item_type,
                        "reaction_time_seconds": round(rt, 6),
                        "answered_at": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                    })
                    assert self.writer is not None
                    self.writer.save()

    def show_instructions(self, language: str) -> None:
        event.clearEvents()
        text = self.instructions[language]
        while True:
            self.window.color = "black"
            self.show_text(f"{LANGUAGES[language]} · Instructions", height=0.055, pos=(0, 0.45), color="#A9C7E8")
            self.show_text(text, height=0.025, pos=(0, 0.02), wrapWidth = 1.5)
            self.show_text("START", height=0.05, pos=(0, -0.41), color="#8FD3B8")
            self.show_text("Click START or press Enter", height=0.028, pos=(0, -0.45), color="#A8B3C0")
            self.window.flip()
            self.check_escape()
            keys = event.getKeys(keyList=["return", "space"])
            if keys:
                return
            buttons = self.mouse.getPressed()
            mouse_pos = self.mouse.getPos()
            if buttons[0] and abs(mouse_pos[0]) < 0.35 and abs(mouse_pos[1] + 0.34) < 0.1:
                self.mouse.clickReset()
                return
            core.wait(self.config["input_poll_interval"])

    def show_rest(self) -> None:
        self.window.color = "black"
        rest_seconds = self.config["rest_duration"]
        if rest_seconds >= 60 and rest_seconds % 60 == 0:
            amount = f"{int(rest_seconds // 60)} minute" + ("s" if rest_seconds != 60 else "")
        else:
            amount = f"{rest_seconds:g} seconds"
        self.show_text(f"You can rest now for {amount}.", height=0.05, color="#A9C7E8")
        self.window.flip()
        self.wait(rest_seconds)

    def run(self) -> tuple[Path, Path]:
        started = datetime.now().astimezone()
        shuffled = list(self.wordlists)
        randomizer = random.SystemRandom()
        randomizer.shuffle(shuffled)
        count = len(shuffled) // 2
        assigned = {self.languages[0]: shuffled[:count], self.languages[1]: shuffled[count:]}
        self.study_word_orders = {}
        self.recognition_word_orders = {}
        for language, items in assigned.items():
            for item in items:
                key = (language, str(item["id"]))
                study_words = list(item[language]["wordlist"])
                if self.version == 1:
                    randomizer.shuffle(study_words)
                self.study_word_orders[key] = study_words
                recognition_words = list(item[language]["recognition"])
                randomizer.shuffle(recognition_words)
                self.recognition_word_orders[key] = recognition_words
        presentation_order = []
        for language in self.languages:
            items = assigned[language]
            presentation_order.append({
                "language": language,
                "wordlist_ids": [item["id"] for item in items],
                "lists": [
                    {
                        "wordlist_id": item["id"],
                        "study_word_order": self.study_word_orders[(language, str(item["id"]))],
                        "recognition_word_order": self.recognition_word_orders[(language, str(item["id"]))],
                    }
                    for item in items
                ],
            })
        self.session = {
            "metadata": {
                "experiment_id": started.strftime("DRM-%Y%m%dT%H%M%S%z"),
                "participant_id": self.participant_id,
                "started_at": started.isoformat(timespec="seconds"),
                "ended_at": None,
                "status": "in_progress",
                "experiment_version": self.version,
                "experiment_version_label": VERSION_LABELS[self.version],
                "languages": self.languages,
                "language_order": [LANGUAGES[x] for x in self.languages],
                "wordlists_per_language": count,
                "wordlist_assignment": {language: [item["id"] for item in items] for language, items in assigned.items()},
                "presentation_order": presentation_order,
                "configuration": self.config,
                "source_files": {
                    "wordlists": str(WORDLISTS_FILE.relative_to(PROJECT_DIR)),
                    "instructions": str(INSTRUCTIONS_FILE.relative_to(PROJECT_DIR)),
                    "configuration": str(CONFIG_FILE.relative_to(PROJECT_DIR)),
                },
                "random_seed": None,
            },
            "responses": [],
        }
        output = (PROJECT_DIR / self.config["output_directory"]).resolve()
        self.writer = ResultWriter(output, self.participant_id, self.session)
        self.window = visual.Window(fullscr=True, color="black", units="height", allowGUI=False, monitor="testMonitor", colorSpace="rgb")
        self.mouse = event.Mouse(win=self.window, visible=True)
        try:
            self.fixation_beep = sound.Sound(value=800, secs=0.12, volume=0.5)
            for index, language in enumerate(self.languages):
                self.show_instructions(language)
                for batch_start in range(0, len(assigned[language]), 5):
                    batch = {language: assigned[language][batch_start:batch_start + 5]}
                    list_position = batch_start + 1
                    self.present_study(batch, start_position=list_position)
                    self.present_recognition(batch, start_position=list_position)
                if index == 0:
                    self.show_rest()
            self.session["metadata"]["status"] = "completed"
            return self.finish()
        except KeyboardInterrupt:
            self.session["metadata"]["status"] = "aborted"
            self.session["metadata"]["abort_reason"] = "Escape pressed by experimenter."
            self.finish()
            raise
        except Exception:
            self.session["metadata"]["status"] = "error"
            self.session["metadata"]["error"] = traceback.format_exc()
            self.finish()
            raise
        finally:
            if self.window is not None:
                self.window.close()

    def finish(self) -> tuple[Path, Path]:
        self.session["metadata"]["ended_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        assert self.writer is not None
        self.writer.save()
        return self.writer.json_path, self.writer.csv_path


class SetupScreen:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("DRM · Experiment setup")
        self.root.geometry("850x700")
        self.root.minsize(800, 660)
        self.root.configure(bg="#F3F5F7")
        self.config: dict[str, Any] | None = None
        self.wordlists: list[dict[str, Any]] = []
        self.instructions: dict[str, str] = {}
        self._style()
        self._build()
        self._load_inputs()

    def _style(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#F3F5F7")
        style.configure("Card.TFrame", background="#FFFFFF")
        style.configure("TLabel", background="#F3F5F7", foreground="#243243", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 23, "bold"), foreground="#142334")
        style.configure("Subtitle.TLabel", foreground="#647386", font=("Segoe UI", 10))
        style.configure("Section.TLabel", background="#FFFFFF", font=("Segoe UI", 11, "bold"), foreground="#243243")
        style.configure("CardLabel.TLabel", background="#FFFFFF", foreground="#556476", font=("Segoe UI", 9))
        style.configure("TEntry", padding=9, fieldbackground="#FFFFFF")
        style.configure("TCombobox", padding=8, fieldbackground="#FFFFFF")
        style.configure("Accent.TButton", background="#2457A6", foreground="white", font=("Segoe UI", 10, "bold"), padding=(18, 10), borderwidth=0)
        style.map("Accent.TButton", background=[("active", "#1B4587"), ("disabled", "#97A9C2")])
        style.configure("Status.TLabel", foreground="#577087", font=("Segoe UI", 9))

    def _build(self) -> None:
        outer = ttk.Frame(self.root, padding=(38, 30, 38, 24))
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="DRM Memory Experiment", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Configure a two-language recognition session", style="Subtitle.TLabel").pack(anchor="w", pady=(4, 18))

        card = ttk.Frame(outer, style="Card.TFrame", padding=22)
        card.pack(fill="x")
        ttk.Label(card, text="SESSION", style="Section.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 14))
        ttk.Label(card, text="Participant ID", style="CardLabel.TLabel").grid(row=1, column=0, sticky="w", pady=(0, 5))
        self.participant = ttk.Entry(card, width=33)
        self.participant.grid(row=2, column=0, sticky="ew", padx=(0, 18), pady=(0, 14))
        ttk.Label(card, text="First language", style="CardLabel.TLabel").grid(row=1, column=1, sticky="w", pady=(0, 5))
        self.first = ttk.Combobox(card, values=list(LANGUAGES), state="readonly", width=28)
        self.first.grid(row=2, column=1, sticky="ew", pady=(0, 14))
        ttk.Label(card, text="Second language", style="CardLabel.TLabel").grid(row=3, column=0, sticky="w", pady=(0, 5))
        self.second = ttk.Combobox(card, values=list(LANGUAGES), state="readonly", width=28)
        self.second.grid(row=4, column=0, sticky="ew", padx=(0, 18))
        ttk.Label(card, text="Order determines which language comes first", style="CardLabel.TLabel").grid(row=4, column=1, sticky="w")
        ttk.Label(card, text="Experiment version", style="CardLabel.TLabel").grid(row=5, column=0, sticky="w", pady=(14, 5))
        self.version = ttk.Combobox(card, values=tuple(VERSION_LABELS.values()), state="readonly", width=38)
        self.version.grid(row=6, column=0, sticky="ew", padx=(0, 18))
        ttk.Label(card, text="One word at a time uses a randomized study-word order.\nWhole-list mode shows all words together in a grid.", style="CardLabel.TLabel").grid(row=6, column=1, sticky="w")
        card.columnconfigure(0, weight=1)
        card.columnconfigure(1, weight=1)
        self.first.set("english")
        self.second.set("spanish")
        self.version.set(VERSION_LABELS[2])

        detail = ttk.Frame(outer, style="Card.TFrame", padding=22)
        detail.pack(fill="x", pady=(14, 14))
        ttk.Label(detail, text="SESSION DESIGN", style="Section.TLabel").pack(anchor="w")
        self.summary = ttk.Label(detail, text="Loading wordlists…", style="CardLabel.TLabel", justify="left")
        self.summary.pack(anchor="w", pady=(9, 0))

        bottom = ttk.Frame(outer)
        bottom.pack(fill="x", side="bottom")
        self.status = ttk.Label(bottom, text="", style="Status.TLabel")
        self.status.pack(side="left", anchor="w")
        self.start_button = ttk.Button(bottom, text="Start experiment", style="Accent.TButton", command=self._start)
        self.start_button.pack(side="right")

    def _load_inputs(self) -> None:
        try:
            self.config = load_config()
            self.wordlists = load_json(WORDLISTS_FILE)
            self.instructions = load_json(INSTRUCTIONS_FILE)
            validate_inputs(self.wordlists, self.instructions)
            n = len(self.wordlists) // 2
            self.summary.configure(text=f"{len(self.wordlists)} wordlists loaded · {n} randomly assigned to each language\n"
                                         f"Study + recall + recognition per list · {self.config['rest_duration']:g}s between language blocks\n"
                                         f"Version 2 wordlist display: {self.config['wordlist_duration']:g}s per list\n"
                                         f"Results saved to {self.config['output_directory']}/ (CSV + JSON)")
            self.status.configure(text=f"Ready · {len(self.wordlists)} lists · configuration loaded")
        except Exception as exc:
            self.start_button.state(["disabled"])
            self.status.configure(text="Input files need attention")
            messagebox.showerror("Could not load experiment", str(exc), parent=self.root)

    def _start(self) -> None:
        first, second = self.first.get(), self.second.get()
        participant_id = self.participant.get().strip()
        if not participant_id:
            messagebox.showwarning("Participant ID required", "Enter the participant's ID before starting.", parent=self.root)
            self.participant.focus_set()
            return
        if first == second:
            messagebox.showwarning("Choose two languages", "The first and second language must be different.", parent=self.root)
            return
        if core is None:
            messagebox.showerror("PsychoPy is required", "Install the dependencies with:  python -m pip install -r requirements.txt", parent=self.root)
            return
        self.root.withdraw()
        try:
            version = 1 if self.version.get() == VERSION_LABELS[1] else 2
            experiment = Experiment(participant_id, [first, second], version, self.config, self.wordlists, self.instructions)
            paths = experiment.run()
            messagebox.showinfo("Experiment complete", f"Session data saved to:\n{paths[0]}\n{paths[1]}", parent=self.root)
        except KeyboardInterrupt:
            messagebox.showinfo("Experiment stopped", "The partial session was saved with status 'aborted'.", parent=self.root)
        except Exception as exc:
            messagebox.showerror("Experiment error", f"{exc}\n\nAny recorded responses were saved as a partial session.", parent=self.root)
        finally:
            self.root.destroy()


def main() -> int:
    root = tk.Tk()
    SetupScreen(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
