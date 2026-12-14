# Logview

View live `[program-name]` logs in an interactive terminal.

```sh
./your-script.sh 2>&1 | python3 logview.py
```

- **Tab / Shift+Tab** switches views. Program tabs show time since the last log line.
- **/** searches live. Matching tabs are highlighted and unmatched tabs are skipped. **Esc** clears an applied search.
- **w** toggles word wrap. **j** toggles JSON formatting.
- **↑ / ↓** scrolls. **← / →** pans with wrap off. **End** resumes following.
- **Ctrl+C** exits.

Run smoke tests with `python3 -m unittest discover -s tests`.
