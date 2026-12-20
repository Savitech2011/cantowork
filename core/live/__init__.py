"""
Live computer control — the fast engine behind every "use the computer" path.

  eyes.py      watches the screen ~20 times a second on this PC; knows when
               something changed and when the screen has settled
  guard.py     the user always wins (real mouse/keys pause it, Esc Esc stops),
               and a two-stage check before sending, deleting, paying …
  engine.py    LiveComputerAgent: streams the plan and acts on each step the
               moment it arrives, waits for "settled" instead of fixed sleeps;
               replaces core.computer_agent.computer_agent everywhere
  extras.py    faster exact routes: open a link or folder, screenshots, screen
               recordings, the webcam, finding a moment in a video file
  ears.py      microphone + computer-sound tagging + finger-snap / clap events
  addressee.py is this speech meant for us? (backup to the live model's own call)
  session.py   a live voice session (Gemini Live): always listening while it
               runs, ignores background talk, steers the running task by voice
"""
