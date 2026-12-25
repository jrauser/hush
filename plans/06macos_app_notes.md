# Hush.app macOS Launcher — Notes

What we learned. The full build diary is this file at `5ded144`.

- **The launcher is compiled because a shell script shows up as "Python" in the Dock.** Homebrew's `python3.13` re-executes a binary inside its own `Python.app`, and macOS names a process after the bundle its running binary belongs to. Copying or symlinking the interpreter into our bundle didn't help. So `macos/launcher.c` embeds Python.
- **`__PYVENV_LAUNCHER__` makes the embedded interpreter use the venv.** It works only with framework builds of Python, which the build script checks for.
- **A patch upgrade of Python doesn't break the launcher; a minor one does,** as it breaks the venv. Rebuild with `macos/build_app.sh`. Moving the repo needs a rebuild too, since its path is compiled in.
- **macOS 26 puts our icon on a gray tile in Finder,** and in the Dock while Hush isn't running. The app sets its icon again at run time, which macOS draws as it is.
- **The 🤫 is rendered when the app is built,** which keeps Apple's emoji artwork out of a public repo.
