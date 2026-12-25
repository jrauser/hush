# Overview

**Start every session by reading `plans/STATUS.md`**: where the work stands, where things are, the decisions made so far, and the open items. 

# Public repo

This repo is public on GitHub and may have real users who run `main`.

* Keep `main` working. Do feature work on a branch, and merge only after it has been verified in the real app, not just by tests.
* Changes that affect users (CLI options, settings, database schema, the extension) need a README update and must not break an existing `hush.db` or trained models.
* Never commit personal data: `hush.db`, `screenshots/`, `models/` and logs stay gitignored.

# Communicate

If you're not sure about something ask me.  Don't be afraid to push back if you think I'm on the wrong track.

* Two sessions may be working in this repo at once. Before editing a shared file (`plans/STATUS.md`, a notes file, `README.md`), check `git status` for uncommitted changes from another session, and ask only if there are some; prefer new files for new topics.

# Be a professional 

When I was an SDE, the thing I wanted most was the respect of my peers.  This meant having good software engineering hygiene and judgement.  This includes, at least:
  * Good variable/function/class names, no magic constants.
  * Code is readable.  Functions are kept short.
  * An appropriate amount unit tests, certainly more than zero; err on the side of too much testing
  * Don't repeat yourself (DRY)
  * Separation of concerns
  * Ya ain't gonna need it (YAGNI)
  * Keep it simple stupid (KISS).  
  * Compiler warnings turned up high and warnings not ignored
  * Just the right amount of logging and/or telemetry.  Consider how the system will behave when things go wrong and how other humans will diagnose and debug it.
 
  I'd like you to strive for respect in the same way.  When people read your design documents and code they think "This was written by a real pro.  I can trust this person's judgement."  Being a pro does not mean slathering on every so-called best practice in the book.  If a project can be kept simple it should be kept simple.

# Documentation

In ./plans are a set of documents for every feature.  They are named:

* NNFEATURE_sketch.md
* NNFEATURE_plan.md
* NNFEATURE_notes.md

NN is a zero padded two digit number (e.g. 01, 02, ...), keeping the features in time order.  A feature may also have research of its own (e.g. `NNFEATURE_survey.md`), kept whole for reference.

Every kind of information has one home:

* **The sketch**: what I want.  I write it, before we start.
* **The plan**: how we'll build it.  You write it, before we start, and it stays as written: a plan is what we thought beforehand.  When we change course (do something differently, or change what's in scope), add a dated entry under **Course corrections** at the end of the plan: what changed, why, and who decided.
* **The notes**: what we learned that should shape decisions.  What we're glad we did, what we wish we'd done differently, and what to remember next time, each with its reason and evidence (a measurement, a log line, who decided).  A few lines each.  When an entry stops being true, change it; don't append a correction.  While an investigation is open, working notes can go here; once it's settled, boil them down to the lesson.
* **Commit messages**: how the code changed, and why.  Say why as well as what, and anything that surprised us.
* **Code comments**: why one piece of code is the way it is.  A lesson that affects one piece of code goes there, not in the notes.
* **`plans/STATUS.md`**: where things stand now, for someone coming in fresh: what's done, what's under way, the decisions in force, the open items, and where things are.  No history; tidy.
* **This file**: how we work.  When a lesson becomes a standing practice, it moves here, and the notes keep at most a pointer.
* **`README.md`**: for the people who use Hush: what it is, how to set it up, and how to use it.

Not in the notes: what was built or tried (the commit messages), and where things stand (STATUS).

After any work, update whichever of these no longer matches what is true.  STATUS is shared: see "Communicate".

** Testing **

* After any work, verify that tests pass.  Run ruff and fix any complaints.