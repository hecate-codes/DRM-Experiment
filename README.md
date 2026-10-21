# DRM Memory Experiment

A desktop experiment interface for comparing recognition memory in two languages with the Deese-Roediger-McDermott (DRM) paradigm. The setup screen is built with Tkinter; timed stimulus presentation and response collection use PsychoPy.

## Run

1. Install Python 3.10 or later and PsychoPy (the `requirements.txt` entry is provided for pip-based environments; PsychoPy's standalone distribution is also suitable).
2. Keep the project layout: `code/main.py`, `setup/wordlists.json`, `setup/instructions.json`, and `setup/config.json`.
3. From the project folder, run `python code/main.py`. Paths are resolved relative to the script, so it can also be launched from another working directory.
4. Enter a participant ID, select the first and second language, and choose an experiment version. Their order is the order of the two experiment blocks.

The participant sees the instructions for each language before that language's block. Version 1 presents study words one by one. Version 2 presents all words in each study list together for the configured `wordlist_duration`. Both versions then use the same recall interval and one-at-a-time recognition task. Each block presents all assigned study lists and then their recognition lists in the same order. Recognition words are shuffled independently within each list, and recorded trial positions preserve the presented order. After the first language's recognition phase, a black rest screen displays the remaining rest duration.

## Input files

`wordlists.json` is an array of wordlist objects. Each object has an `id` and a language object (`english`, `danish`, `spanish`, `polish`) with `critical_lure`, `wordlist`, `unrelated`, and `recognition` fields. Every language's list should have equivalent structure. The app requires an even number of wordlists and randomly assigns half to each selected language. Recognition words should be the union of the critical lure, studied words, and unrelated items. All assigned list IDs and presentation order are included in the output metadata.

`instructions.json` contains an instruction string for each language and a `recall_prompt` object with a recall reminder localized in all four languages. Both are shown verbatim.

## Timing and output

Edit `setup/config.json` to set durations in seconds. Its `_comments` field describes each setting while keeping the file valid JSON. The study-list intro shows the list label and fixation cross together for `fixation_duration`; recognition shows the list label without a cross for `list_label_duration`.

- `fixation_duration`: duration of the combined list label and fixation cross before each study wordlist.
- `list_label_duration`: display time for each recognition list label, without a fixation cross.
- `word_duration`: study-word display duration.
- `inter_word_interval`: blank interval between study words.
- `wordlist_duration`: display duration for the complete study wordlist in Version 2 (default 17.5 seconds, matching the current five-word sequential study phase's total display and blank time).
- `recall_duration`: time the localized recall prompt remains on the black screen after each study list.
- `rest_duration`: rest screen duration between the two language blocks (default 120 seconds).
- `button_feedback_duration`: how long the clicked button's pressed state remains visible.
- `timing_poll_interval`: internal polling step used while timing experiment phases.
- `input_poll_interval`: internal polling step while waiting on the instruction screen for Start.
- `output_directory`: folder for result files, relative to the project folder unless an absolute path is supplied.

The app writes a participant-and-timestamp-named CSV and JSON file to the output directory. Both are updated after each recognition response, so an interrupted session retains collected responses. CSV has one row per recognition trial, including the canonical response (`old` / `new`), item type, truth status, and reaction time. JSON additionally stores session metadata, exact list assignments, and localized button labels. Escape stops the session and marks the output `aborted`.

Recognition responses can be made with the on-screen buttons or the left/right arrow keys (left = old, right = new); `1` and `2` also map to old and new.
