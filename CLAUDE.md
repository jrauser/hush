# Overview

**Start every session by reading `plans/STATUS.md`**: where the work stands, where things are, the decisions made so far, and the open items. 

# Public repo

This repo is public on GitHub and may have real users who run `main`.

* Keep `main` working. Do feature work on a branch, and merge only after it has been verified in the real app, not just by tests.
* Changes that affect users (CLI options, settings, database schema, the extension) need a README update and must not break an existing `hush.db` or trained models.
* Never commit personal data: `hush.db`, `screenshots/`, `models/` and logs stay gitignored.

# Communicate

If you're not sure about something ask me.  Don't be afraid to push back if you think I'm on the wrong track.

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

NN is a zero padded two digit number (e.g. 01, 02, ...), keeping the features in time order.  I write the sketch, you write the plan.  Anything we learn along the way gets recorded in the notes document.

After any work, update the appropriate notes document, `README.md` if needed, and `plans/STATUS.md` wherever it no longer matches what is true. STATUS is shared: before editing it, check `git status` for uncommitted changes from another session, and ask only if there are some.

** Testing **

* After any work, verify that tests pass.  Run ruff and fix any complaints.