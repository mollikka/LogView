# Logview

View live `[program-name]` logs in an interactive terminal.

![Search results across program tabs](examples/search.png)

## Quick start

Run the demo from the repository root.

```sh
bash examples/replay-sample-logs.sh | python3 logview.py
```

In LogView, press **/**, type `demo-001`, then press **Enter** to see logs for that sample request across services.

## Use with your project

Pipe your existing launcher into LogView from the checkout:

```sh
/path/to/your-script.sh 2>&1 | python3 logview.py
```

Or copy [examples/example.sh](examples/example.sh) into your project. Set `PROJECT_DIRECTORY` and `SCRIPT_DIRECTORY` to your project and LogView checkout, respectively. Replace the sample npm commands and run the copy with Bash.

## Long-running sessions

LogView keeps the latest **50,000 input lines** across all programs. Use `python3 logview.py --max-lines 100000` to keep more history. Larger buffers use more memory and can make new searches slower.

Live search updates as lines arrive and expire. JSON formatting and word wrap run only on records needed to display or scroll the current page. Both modes leave the search text and line limit unchanged.

## Controls

- **Tab / Shift+Tab** switches views. Program tabs show time since the last log line.
- **/** searches live. Matching tabs are highlighted and unmatched tabs are skipped. **Esc** clears an applied search.
- **w** toggles word wrap. **j** toggles JSON formatting.
- **↑ / ↓** scrolls. **← / →** pans with wrap off. **End** resumes following.
- **Ctrl+C** exits.

## Screenshots

**All programs**

![Combined live log feed](examples/all.png)

**JSON formatting**

![Indented JSON logs for one program](examples/json.png)

## Develop

Run `python3 -m unittest discover -s tests` for terminal, navigation, and performance regression checks.
