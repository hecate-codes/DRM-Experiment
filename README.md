# DRM Memory Experiment

A desktop experiment interface for comparing recognition memory in two languages with the Deese-Roediger-McDermott (DRM) paradigm. The setup screen is built with Tkinter; timed stimulus presentation and response collection use PsychoPy.

## Run

1. Install Python 3.10 or later and PsychoPy (the `requirements.txt` entry is provided for pip-based environments; PsychoPy's standalone distribution is also suitable).
2. Keep `main.py`, `wordlists.json`, `instructions.json`, and `config.json` in the same folder.
3. Run `python main.py`.
4. Enter a participant ID and select the first and second language. Their order is the order of the two experiment blocks.

The participant sees the instructions for each language before that language's block. Each block presents all assigned study lists (fixation, sequential words, recall interval) and then their recognition lists in the same order. After the first language's recognition phase, the configured rest interval runs on a blank black screen.

## Input files

`wordlists.json` is an array of wordlist objects. Each object has an `id` and a language object (`english`, `danish`, `spanish`, `polish`) with `critical_lure`, `wordlist`, `unrelated`, and `recognition` fields. Every language's list should have equivalent structure. The app requires an even number of wordlists and randomly assigns half to each selected language. Recognition words should be the union of the critical lure, studied words, and unrelated items. All assigned list IDs and presentation order are included in the output metadata.

`instructions.json` is an object keyed by the language names above; each value is shown as that language's instruction text. The supplied file's text is used verbatim.

## Timing and output

Edit `config.json` to set durations in seconds:

- `fixation_duration`: fixation cross before each wordlist phase.
- `word_duration`: study-word display duration.
- `inter_word_interval`: blank interval between study words and recognition trials.
- `recall_duration`: blank recall interval after each study list.
- `rest_duration`: blank rest between the two language blocks (default 120 seconds).
- `output_directory`: folder for result files, relative to this project folder unless an absolute path is supplied.

The app writes a participant-and-timestamp-named CSV and JSON file to the output directory. Both are updated after each recognition response, so an interrupted session retains collected responses. CSV has one row per recognition trial, including the canonical response (`old` / `new`), localized button label, item type, truth status, and reaction time. JSON additionally stores session metadata and exact list assignments. Escape stops the session and marks the output `aborted`.

Recognition responses can be made with the on-screen buttons or the left/right arrow keys (left = old, right = new); `1` and `2` also map to old and new.
