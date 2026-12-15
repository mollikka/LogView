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

Run smoke tests with `python3 -m unittest discover -s tests`.
