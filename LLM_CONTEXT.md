# Logview development context

## Required after every change

Update all four in the same change, including for follow-up fixes.

- Update `README.md` with the current user or developer guidance.
- Append the request and outcome to `PROMPT.md`.
- Update `LLM_CONTEXT.md` with the decisions and behavior future work must preserve.
- Add or revise regression coverage in `tests/` and run `python3 -m unittest discover -s tests`.

Logview is a standalone Python curses CLI for following logs from several programs in one interactive terminal. The implementation is in [logview.py](logview.py). It uses the Python standard library and was developed and exercised on macOS with Python 3.9.

## Input and launch

- The user's scripts launch multiple programs and combine their live output. The usual format is `[program-name] <text>`, one record per line.
- Some messages end in JSON. The observed format is a bracketed program name, whitespace, optional intervening text, whitespace, then a JSON payload. The intervening text is arbitrary and can contain brackets.
- Program identity is the exact text of the bracketed name. Two scripts emitting the same name share a tab, color, and idle timer. To separate them, use distinct prefixes such as `[script-a/api]` and `[script-b/api]`.
- The viewer consumes a single combined stream on stdin. The terminal handles the UI and keyboard. It also accepts redirected log files if launched from an interactive terminal.

Run one script:

```sh
./your-script.sh 2>&1 | python3 logview.py
```

Run several scripts in parallel into one viewer:

```sh
{
  ./script-a.sh &
  ./script-b.sh &
  ./script-c.sh &
  wait
} 2>&1 | python3 logview.py
```

Programs may buffer output or disable colors when writing to a pipe. Configure those producers to flush lines and emit ANSI color when needed.

## Behavior to preserve

- **Tabs and idle timers.** Show **All** first, **Unprefixed** second once an unprefixed line arrives, then named tabs in case-insensitive alphabetical order. Keep the current tab selected when new programs appear. Show elapsed time since the viewer received the last line for each source.
- **Program colors.** Use the same color for a program's tab label and the name inside its log prefix. Preserve the message's ANSI styling in the raw view. Color assignment must be independent of discovery order and Python's randomized hash seed. The current implementation uses BLAKE2b with rejection sampling to give each entry in the chosen palette equal probability under uniform hashing. The same exact name maps to the same color across runs with the same palette. Palette sizes depend on terminal support, and distinct names can share a color. RGB ANSI colors are approximated with the terminal palette.
- **Search.** Typing after `/` filters live via case-insensitive substring matching on the original ANSI-stripped log line, including the prefix. Search one program from its tab or all programs from **All**. The query stays active across tab switches. Enter finishes editing. Esc cancels an edit and restores the previous query, or clears an applied query when outside the editor.
- **Search tab state.** With a nonempty query, mark tabs with retained matches using a bold **•** while keeping their program colors. Gray out tabs without matches, including their idle timers. Limited-color terminals use dim text as a fallback. Tab and Shift+Tab cycle only through tabs with results, even while the query is being edited. **All** participates whenever any retained line matches. If there are zero matches, selection stays put. Update highlights and eligible tabs as logs arrive or age out of the retained buffer. Clearing search restores normal colors and navigation.
- **Word wrap.** `w` toggles wrapping, off by default. Wrap to the log pane width, prefer whitespace boundaries, split long words when necessary, and retain styling. Scroll through wrapped display rows.
- **JSON formatting.** `j` toggles pretty-printing, off by default. Look for an object or array that parses from a candidate start through the end of the message, allowing trailing whitespace. Keep the prefix and intervening text, indent the payload by two spaces per level, and leave malformed or unsupported messages as received. Formatting changes the display only. Preserve key order, duplicate keys, and literal spellings. The formatted payload uses the ANSI style at its opening character, so color changes inside the original payload are flattened in this mode. JSON formatting composes with word wrap.
- **Scrolling.** Follow the newest matching rows by default. Up and Down scroll by display row, Page Up and Page Down scroll by a page, Home jumps to the beginning, and End resumes following. Left and Right pan horizontally when wrap is off. `[` and `]` are additional tab shortcuts outside search editing.
- **Exit.** Ctrl+C is the only exit shortcut. The user specifically removed `q` because it was easy to hit accidentally. Keep `q` and `Q` free of exit behavior.
- **Process lifecycle.** A program's tab stays visible after it exits, its retained logs remain browsable, and its idle timer keeps counting. The viewer receives log text and cannot distinguish an exited producer from a quiet one. When the combined input closes, the viewer shows **EOF** and stays open for browsing and searching until Ctrl+C. Ctrl+C in a foreground pipeline can also interrupt the upstream scripts.
- **Retention.** Keep the most recent 50,000 input lines across all programs by default. `--max-lines N` overrides that limit. Search covers retained lines. Tab identity and idle state persist even after a program's old lines are evicted.

## Implementation and verification

- `main()` duplicates the piped input before restoring terminal file descriptors for curses. A daemon reader thread timestamps incoming records with a monotonic clock and passes them through a bounded queue. The UI checks for keys after 1,000 records or about 20 ms of input processing, whichever comes first. It polls without waiting after a full batch and waits up to 100 ms when the queue drains.
- `parse_line()` recognizes prefixes and builds styled spans from ANSI SGR sequences. `LogBuffer` retains those spans and the case-folded search text. Its global and per-program result deques reference the same records. Append and evict from these in order, removing empty result groups while preserving tab metadata. With an unchanged query, test only new lines. A narrower query can filter prior matches. Broadening the query must consider all retained records.
- `LogPage` applies program colors, JSON formatting, and wrapping only to records needed for display or navigation. Keep the header count in input lines and scroll in display rows. The paused anchor identifies the bottom record by sequence number and row offset. If it expires, show the earliest retained page until the user scrolls or resumes following. Avoid building a list of display rows for the entire history.
- Run the regression suite from the repository root with `python3 -m unittest discover -s tests`. The pseudo-terminal checks exercise tab order, search styling and navigation, wrap, JSON formatting, EOF, and Ctrl+C. Scripted window tests check scrolling, eviction, and keyboard polling under load. Count search checks and formatter calls to catch repeated work independently of machine speed.
- Per-process exit detection has no defined input protocol. Any future feature that marks a specific program as exited would need an explicit lifecycle signal from the producer or launcher.
