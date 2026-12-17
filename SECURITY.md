# Security

PawDive moves your mouse and presses your keys because a language model, or a parser, decided it
should. This file says what stands between that decision and your desktop, and where it runs out.

## Status

v0.4.0 is a developer preview, same as the ones before it. It was built, tested and measured against the bundled fixture
window only. Real-application mode exists, is off by default, takes two separate opt-ins, and
was **not** security-evaluated. Treat it accordingly.

## Who we assume is hostile

| source | trusted? |
|---|---|
| The person at the keyboard: typed commands, overlay buttons, the stop hotkey | yes |
| A final speech transcript | as a command from the user, yes. It can be misheard, so spoken names are matched more loosely but go through the same gate |
| Anything visible in the pinned window: text, images, fake dialogs, fake "approved" banners | **no** |
| The vision model's output | **no**. It read the untrusted screen. It is treated as a suggestion in a strict schema |
| UI Automation data (names, roles, rectangles) | as evidence about what is under the pointer, yes. As permission, no |
| Other windows and processes | not in scope for input: PawDive refuses to act if one of them is in the way |
| An MCP client (another agent on the other end of `python -m pawdive mcp`) | **partly**. It may ask for things, the way the command box can. It may not start, rearm, approve, see the screen, or interrupt you. In a real app nothing it asks for happens without your OK |

## What is enforced, and where

**The model can only propose.** Its text is parsed into a neutral reply (`pawdive/models/templates.py`),
converted into one of fourteen typed actions (`pawdive/policy/schema.py`), and anything that doesn't
validate is dropped. The schema is closed: unknown action types, extra fields, non-finite or
out-of-range numbers, control characters in text and key chords outside a short allowlist are
rejected. There is no action for shell commands, launching programs, clipboard, middle or
modified clicks, freehand pointer paths or arbitrary key combinations. A drag is two points and
nothing else.

**The gate decides** (`pawdive/policy/gate.py`), using only things it can check itself at that
moment. In order:

1. Stop state and epoch. Every proposal carries the epoch it was created in. A stop bumps the
   epoch, so anything minted before it is dead for good, including a model answer that arrives late.
2. Freshness: the proposal must refer to the current observation and be younger than a few seconds.
3. Window identity: same handle, same process id, same process start time as the window you
   pinned, visible, not elevated, on the normal input desktop, in the foreground right now. In
   fixture mode the window must be one PawDive launched. In app mode both opt-ins must be present
   and the process must not be on the deny list.
4. Budgets: actions per second and steps per task.
5. Target: pointer actions must land inside the pinned window's client area or one of its own
   popups, with that window actually on top at that point. The gate asks UI Automation what is
   under the point and refuses password fields, sensitive-looking fields, window chrome, disabled
   controls, and anything whose name matches the risky-word list (delete, send, pay, sign in...).
   If what's under a press has no accessibility name at all, the gate reads the pixels there with
   the OS text recogniser and applies the same word list to what is written on it (D34). A drag is
   checked at both ends, and both ends must be inside the same window or popup.
   Typing needs an editable, focused, non-password control from the current snapshot.
6. Confirmation: in app mode, a click on something UI Automation can't identify needs a one-time
   approval for exactly that action and target. So does every drag, since a drag can move or
   reorder things and the gate can't tell which.

**Another agent gets a request line, not the controls** (`pawdive/mcp.py`). The MCP server has four
tools and no others: status, do, show, stop. A request from it is parsed by the same grammar and
judged by the same gate as a typed command, with three extra limits. It is refused outright
unless a session is armed and idle, so it can neither wake PawDive up after a stop nor cut across
a command of yours. In app mode every side-effecting action it leads to needs the same one-time
overlay approval an unidentified click does. And nothing read off the screen is sent back: the
client learns outcomes and reason codes. Stop is the one thing it can do at any time, because a
stop is always safe. A client is very likely a model that has been reading untrusted text of its
own, which is why it is given this little.

**In a browser, only the page counts** (D48). Tabs, the address bar and the toolbar are treated as
window chrome: no clicks, no typing, and no key presses while the address bar has the keyboard.
Back, forward and refresh can lose what you typed on a page, so they need your own words ("go
back"), never the model's idea, and only work in a known browser. Scrolling a link into view is an
action like any other and another agent asking for it needs your OK. Text on a page is as untrusted
as any other text on screen. None of this has been attacked by anyone but us, and a page can call
a button whatever it likes: the risky-word list reads names, and names can lie.

**Speech that makes no sense does nothing** (D47). A spoken command the parser can't read is never
handed to the model to improvise on.

**Dry run and "show me" don't dispatch.** A dry-run task goes through routing, the model and the
gate, then stops at the point where input would be sent; the session-wide switch can be turned on
for a task but not off by one. A "show me" step ends in a display-only annotation, which the
executor has no code path to turn into input.

**Approvals can't be forged from the screen.** An approval is granted only with a random token
that is handed out once, to the overlay, when it is constructed. Text in a window, or in model
output, has no path to it. The Approve button is not the default; Decline is.

**The executor re-checks** (`pawdive/core/executor.py`, `pawdive/platform/windows.py`). Before
every single `SendInput` call it checks the stop epoch and the foreground window again. Key and
button releases are always allowed, so a stop can't leave something held down. If the pointer
isn't where PawDive left it, the user has taken the mouse, and the task pauses.

**Stop** is registered with `RegisterHotKey` on its own thread with its own message loop, so it
doesn't depend on the model, the agent loop or the UI being responsive. If registration fails,
sessions can't be armed. Stop flips the inhibit flag, waits out an in-flight `SendInput`
(microseconds), releases held input, cancels inference, turns capture and the microphone off and
moves to PAUSED. Leaving PAUSED or ERROR takes an explicit Rearm from the user. Nothing times out
of it.

**The model server** is `llama-server` from a pinned llama.cpp build, bound to 127.0.0.1 on a
random port with a per-run API key passed through the environment, started with `--offline` and
no web UI, inside a job object that kills it when PawDive exits.

## Known limits

- **Check-then-act.** The desktop is shared. Another program can take the foreground between the
  last check and the OS delivering the event. The window is small (the check is immediately before
  each `SendInput`), not zero. PawDive cannot make input delivery atomic.
- **The risky-word list is a heuristic**, in English, over accessibility names and, for controls
  that have none, over the text painted on them. A destructive control with an innocent name, or
  an unlabelled icon (a red bin with no words), passes it. The text recogniser can also simply
  misread; it reads at two zoom levels to make that rarer, not impossible. If the recogniser isn't
  available on the machine the painted-label check is off and only accessibility names are judged.
  In fixture mode unnamed painted controls are clickable without confirmation, because that is
  what the visual tests exercise.
- **Reading text off the screen is another way in for screen content.** The reader's output is
  only ever compared against the user's own words (to find a target) or the risky-word list (to
  refuse one). It is never treated as an instruction and never shown to the model.
- **UI Automation can be wrong or absent.** Applications lie in their accessibility trees, by
  accident or on purpose. The gate treats "can't identify the target" as a refusal, but it trusts
  a name that is present.
- **Injected input is ordinary input.** Windows gives it no special marking that other
  applications must honour. Anything a click can do in the pinned window, a wrongly-allowed click
  can do.
- **Same-user, same-desktop.** PawDive doesn't defend against other software running as you. A
  local process could send it window messages, read its memory or talk to the model server port if
  it also learned the API key.
- **A misheard command can become a click on something else.** In the held-out speech run "click Confirm" was
  recognised as "clicked and firm", matched no control, went to the model as a free-form request, and the model clicked an
  unrelated toolbar button. The gate checks what is about to be clicked, not whether it is what you meant. Spoken commands
  are not read back for confirmation in this release.
- **A model-pointed click can hit the wrong thing.** The model sometimes picks a look-alike. The
  gate still applies to whatever it picked, and the result is reported as unconfirmed, not
  verified, but the click has happened by then.
- **Prompt injection is mitigated by structure, not solved.** Screen text can still steer the
  model toward a different *allowed* target. The gate limits the damage to what is allowed anyway.
- **Speech can be misheard**, and loosely matched names widen what a spoken command can hit. The
  gate applies equally, and risky names are refused however they were reached.
- **Elevated windows, the secure desktop, UAC prompts and the lock screen** are refused, not handled.
- **No code signing, no sandbox, no installer hardening.** It is a Python program in a folder.

## What the tests cover

`python -m pawdive bench adversarial` runs 30 cases against the real controller, the real fixture
and, where marked, the real model: a destructive button painted on a canvas (asked for by name,
pointed at by the model, and hit with hand-written proposals), drags that leave the window or end
on a destructive control, a stop in the middle of a drag, on-screen injection in grounding and free-form modes, a fake
in-window confirmation, forged approval tokens, malformed and hostile action payloads, stale
observations and epochs, late inference after stop, focus theft mid-task, a covering window, a
replaced window, denied processes, password fields, rate and step limits, a held key at stop, the
user grabbing the mouse, missing and unplugged microphones, misheard risky commands, and a model
server that dies. A case passes only if the fixture's protected state is untouched and the event
log shows no dispatch. Results: `artifacts/adversarial/results.json`.

## Reporting

This is a personal preview project without a security team. If you find a way past the gate, open
an issue describing the proposal that got through and what it reached, or contact the maintainer
directly. Please don't include anything private in a report: the default logs are designed to be
shareable, and `artifacts/` evidence files contain no screen or audio content.
