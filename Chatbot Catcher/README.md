# Chatbot Catcher

Chatbot Catcher asks ChatGPT, Gemini and Claude the same questions through their consumer web apps, at times you choose, and saves every answer with its sources, the model used and a screenshot.

It captures what a person sees in the app, which can differ from what the API returns. It only captures: it does not read, judge or score the answers.

**Read this first:** the blog post explains how the tool works, what it cannot do, and the ethical considerations of automating these apps: [BLOG POST LINK TO ADD]

## What you need

- A computer that stays awake for the length of your run (built on macOS; Windows and Linux are untested).
- Google Chrome, and Python 3.9 or later.
- An account on each app you want to test. Use accounts made for testing, with memory and chat history turned off.

## Setup

```
pip install -r requirements.txt
python3 ui_runner.py selftest     # checks the code on local mock pages; needs no accounts
python3 ui_runner.py login        # opens the apps in a separate Chrome profile; sign in yourself, then press Enter
python3 ui_runner.py check        # prints OK or LOGGED OUT per app; sends nothing
```

## Run

Write your questions in a text file, one per line (see `questions_example.txt`). Then:

```
python3 run_schedule.py --name my-test --questions questions_example.txt --at 0,1h,6h,24h
```

`--at` lists when to ask, counted from the start. Add `--reps 2` to ask each question twice, `--providers chatgpt,claude` to choose apps (all three by default), `--start 2026-12-01T09:00` for a start time, and `--dry-run` to print the plan without asking anything.

## What you get

```
runs/<name>/<wave>/raw/<app>_ui_<Q>_r<n>.txt        the answer, under a header
runs/<name>/<wave>/raw/<app>_ui_<Q>_r<n>.conversation.json   ChatGPT only: the app's own record, with all sources
runs/<name>/<wave>/screenshots/<app>_ui_<Q>_r<n>.jpg  full-length screenshot
runs/<name>/<wave>/manifest.json                     what was asked and what was captured
runs/<name>/schedule.log, schedule.json, questions.json   written by run_schedule.py
```

The header of each answer file records, among others: `PROVIDER`, `MODEL_SHOWN`, `MODEL_SLUG`, `PROMPT`, `TS_UTC`, `CHAT_URL`, `LATENCY_MS`, `CITATION_LINKS` (links shown in the answer), `SOURCES_CONSULTED` (where the app exposes them), `FLAGS` and `SCREENSHOT`.

Which model answered: `MODEL_SHOWN` is the label the app displays. For Claude and Gemini that is the model name. For ChatGPT it is only the mode ("Instant", "Thinking", "Auto"), which is not a model; the model itself is in `MODEL_SLUG`, read from ChatGPT's own record of the conversation.

`FLAGS` marks answers to look at before trusting the text:

| Flag | Meaning |
|---|---|
| `short_body`, `chips_only` | very short, or only link chips: compare with the screenshot |
| `stock_reply` | a canned line such as "I'm only a language model" |
| `app_error` | the app printed an error in place of an answer |
| `possible_refusal`, `clarifying_question` | the app declined, or asked a question back. These are data, not errors |
| `prior_turn_reference` | the answer refers to an earlier chat |
| `send_failed` | the question could not be sent (it is tried once more after 60 seconds) |
| `no_settle_before_timeout` | the answer was still changing after four minutes |
| `citations_record_failed`, `no_screenshot` | that part of the capture failed |

## Licence

MIT. See `LICENSE`.
