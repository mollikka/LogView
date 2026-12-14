# Logview

View live `[program-name]` logs in an interactive terminal.

```sh
./your-script.sh 2>&1 | python3 logview.py
```

- **Tab / Shift+Tab** switches between All and program tabs. Each program shows time since its last log line.
- **/** searches live. Matching tabs are highlighted, and Tab skips tabs without matches. **Esc** clears an applied search.
- **w** toggles word wrap. **j** toggles JSON formatting.
- **↑ / ↓** scrolls. **← / →** pans. **End** resumes following.
- **Ctrl+C** exits.
