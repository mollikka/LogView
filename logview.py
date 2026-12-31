#!/usr/bin/env python3
"""View a stream of [program] log lines in an interactive terminal."""
import argparse
import bisect
import collections
import curses
import fcntl
import functools
import hashlib
import itertools
import json
import os
import queue
import re
import sys
import threading
import time
import unicodedata

ESCAPE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[P^_X].*?\x1b\\|\x1b[ -/]*[@-Z\\-_]"
)
PREFIX = re.compile(r"^\s*\[([^\[\]]+)\]")
BASIC = (
    (0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0),
    (0, 0, 238), (205, 0, 205), (0, 205, 205), (229, 229, 229),
    (127, 127, 127), (255, 0, 0), (0, 255, 0), (255, 255, 0),
    (92, 92, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255),
)
LEVELS = (0, 95, 135, 175, 215, 255)
PALETTE = BASIC + tuple((r, g, b) for r in LEVELS for g in LEVELS for b in LEVELS)
PALETTE += tuple((v, v, v) for v in range(8, 239, 10))
DEFAULT = (-1, -1, 0)
PROGRAM_COLORS = (45, 214, 141, 82, 205, 75, 220, 48, 203, 111, 177, 208)
BASIC_PROGRAM_COLORS = (6, 3, 5, 2, 4, 1)
ATTRS = {
    1: curses.A_BOLD, 2: curses.A_DIM, 3: getattr(curses, "A_ITALIC", 0),
    4: curses.A_UNDERLINE, 5: curses.A_BLINK, 7: curses.A_REVERSE,
    8: getattr(curses, "A_INVIS", 0),
}
CLEAR = {22: (1, 2), 23: (3,), 24: (4,), 25: (5,), 27: (7,), 28: (8,)}


def sgr(sequence, style):
    fg, bg, flags = style
    fields = iter(sequence[2:-1].split(";"))
    for field in fields:
        parts = field.split(":")
        try:
            code = int(parts[0] or 0)
            if code in (38, 48):
                if len(parts) > 1:
                    mode = int(parts[1])
                    values = list(map(int, parts[-3:] if mode == 2 else parts[2:]))
                else:
                    mode = int(next(fields))
                    values = [int(next(fields)) for _ in range({2: 3, 5: 1}.get(mode, 0))]
                if mode == 2 and len(values) == 3 and all(0 <= v <= 255 for v in values):
                    color = tuple(values)
                elif mode == 5 and len(values) == 1 and 0 <= values[0] < 256:
                    color = values[0]
                else:
                    continue
                if code == 38:
                    fg = color
                else:
                    bg = color
            elif code == 0:
                fg, bg, flags = DEFAULT
            elif code in ATTRS:
                flags |= ATTRS[code]
            elif code in CLEAR:
                for attr in CLEAR[code]:
                    flags &= ~ATTRS[attr]
            elif 30 <= code <= 37 or 90 <= code <= 97:
                fg = code - (30 if code < 90 else 82)
            elif 40 <= code <= 47 or 100 <= code <= 107:
                bg = code - (40 if code < 100 else 92)
            elif code == 39:
                fg = -1
            elif code == 49:
                bg = -1
        except (ValueError, StopIteration):
            continue
    return fg, bg, flags


def parse_line(raw, styles):
    raw = raw.rstrip("\r\n")
    spans = []
    prefix = PREFIX.match(ESCAPE.sub("", raw))
    name = prefix[1] if prefix else None
    style = styles.get(name, DEFAULT)
    offset = 0

    def append(chunk):
        if not chunk.isprintable():
            chunk = "".join(c for c in chunk if c.isprintable() or c == "\t")
        if chunk:
            spans.append((chunk, style))

    for match in ESCAPE.finditer(raw):
        append(raw[offset:match.start()])
        seq = match.group()
        if seq.startswith("\x1b[") and seq.endswith("m"):
            style = sgr(seq, style)
        offset = match.end()
    append(raw[offset:])
    plain = "".join(chunk for chunk, _ in spans)
    styles[name] = style
    return name, plain.casefold(), spans


def program_color(name, palette):
    # Reject the incomplete final bucket to give every color the same odds.
    seed = name.encode("utf-8")
    space = 1 << 64
    limit = space - space % len(palette)
    attempt = 0
    while True:
        digest = hashlib.blake2b(attempt.to_bytes(8, "big") + seed, digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        if value < limit:
            return palette[value % len(palette)]
        attempt += 1


def color_name(spans, color):
    prefix = PREFIX.match("".join(chunk for chunk, _ in spans))
    if prefix is None:
        return spans
    start, end = prefix.span(1)
    result = []
    offset = 0
    for chunk, style in spans:
        left = max(0, start - offset)
        right = min(len(chunk), end - offset)
        if left < right:
            fg, bg, flags = style
            if left:
                result.append((chunk[:left], style))
            result.append((chunk[left:right], (color, bg, flags)))
            if right < len(chunk):
                result.append((chunk[right:], style))
        else:
            result.append((chunk, style))
        offset += len(chunk)
    return result


class Colors:
    def __init__(self):
        self.pairs = {}
        self.indices = {}
        self.count = min(256, getattr(curses, "COLORS", 0))
        self.defaults = False
        if self.count:
            try:
                curses.use_default_colors()
                self.defaults = True
            except curses.error:
                pass

    def index(self, color):
        if isinstance(color, int) and color < self.count:
            return color
        if color not in self.indices:
            rgb = PALETTE[color] if isinstance(color, int) else color
            self.indices[color] = min(
                range(self.count),
                key=lambda i: sum((a - b) ** 2 for a, b in zip(rgb, PALETTE[i])),
            )
        return self.indices[color]

    def attr(self, style):
        fg, bg, flags = style
        if not self.count or (fg == bg == -1):
            return flags
        pair = (
            self.index(fg) if fg != -1 else (-1 if self.defaults else curses.COLOR_WHITE),
            self.index(bg) if bg != -1 else (-1 if self.defaults else curses.COLOR_BLACK),
        )
        if pair not in self.pairs:
            number = len(self.pairs) + 1
            if number >= min(curses.COLOR_PAIRS, 256):
                return flags
            try:
                curses.init_pair(number, *pair)
            except curses.error:
                return flags
            self.pairs[pair] = number
        return flags | curses.color_pair(self.pairs[pair])


def age(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02}s"
    if seconds < 86400:
        return f"{seconds // 3600}h {(seconds // 60) % 60:02}m"
    return f"{seconds // 86400}d {(seconds // 3600) % 24:02}h"


def draw(window, row, col, words, width, attr=0, skip=0):
    """Draw styled text clipped to terminal columns, including wide characters."""
    position = 0
    limit = skip + width
    for chunk, style in words:
        flags = attr(style) if callable(attr) else attr
        visible = []
        start = None
        for char in chunk:
            if position >= limit and not unicodedata.combining(char):
                break
            chars = " " * (8 - position % 8) if char == "\t" else char
            cells = (len(chars) if char == "\t" else
                     cell_width(char))
            if char == "\t":
                left = max(position, skip)
                right = min(position + cells, limit)
                if right > left:
                    if start is None:
                        start = left
                    visible.append(" " * (right - left))
            elif position >= skip and position + cells <= limit and (cells or visible):
                if start is None:
                    start = position
                visible.append(chars)
            position += cells
        if visible:
            try:
                window.addstr(row, col + start - skip, "".join(visible), flags)
            except curses.error:
                pass
        if position >= limit:
            break


def cell_width(char):
    if unicodedata.category(char) in ("Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


@functools.lru_cache(maxsize=4096)
def wrap_spans(spans, width):
    """Wrap at whitespace where possible, keeping styles with each character."""
    lines = []
    pending = []
    used = 0
    column = 0
    boundary = 0

    def emit(items):
        runs = []
        for char, style, _ in items:
            if runs and runs[-1][1] == style:
                runs[-1][0].append(char)
            else:
                runs.append(([char], style))
        lines.append(tuple(("".join(chars), style) for chars, style in runs))

    for chunk, style in spans:
        for char in chunk:
            chars = " " * (8 - column % 8) if char == "\t" else char
            for glyph in chars:
                cells = cell_width(glyph)
                if pending and used + cells > width:
                    split = boundary if boundary and not glyph.isspace() else len(pending)
                    emit(pending[:split])
                    pending = pending[split:]
                    used = sum(item[2] for item in pending)
                    boundary = 0
                    if pending and used + cells > width:
                        emit(pending)
                        pending = []
                        used = 0
                pending.append((glyph, style, cells))
                used += cells
                column += cells
                if glyph.isspace():
                    boundary = len(pending)
    emit(pending)
    return tuple(lines)


JSON_START = re.compile(r"[{\[]")
JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[^\s{}\[\],:]+|[{}\[\],:]')
JSON_DECODER = json.JSONDecoder()


def indent_json(payload):
    """Format validated JSON without rewriting keys, strings, or numbers."""
    tokens = JSON_TOKEN.findall(payload)
    lines = []
    line = ""
    depth = 0

    def emit():
        nonlocal line
        lines.append("  " * depth + line)
        line = ""

    for index, token in enumerate(tokens):
        if token in ("{", "["):
            line += token
            if tokens[index + 1] not in ("}", "]"):
                emit()
                depth += 1
        elif token in ("}", "]"):
            if tokens[index - 1] not in ("{", "["):
                if line:
                    emit()
                depth -= 1
            line += token
        elif token == ",":
            line += token
            emit()
        else:
            line += ": " if token == ":" else token
    emit()
    return lines


@functools.lru_cache(maxsize=4096)
def pretty_spans(spans):
    plain = "".join(chunk for chunk, _ in spans)
    prefix = PREFIX.match(plain)
    if prefix is None:
        return (spans,)
    for match in JSON_START.finditer(plain, prefix.end()):
        start = match.start()
        try:
            _, end = JSON_DECODER.raw_decode(plain, start)
        except (ValueError, RecursionError):
            continue
        if plain[end:].strip():
            continue

        leading = []
        offset = 0
        for chunk, style in spans:
            remaining = start - offset
            if remaining < len(chunk):
                if remaining:
                    leading.append((chunk[:remaining], style))
                break
            leading.append((chunk, style))
            offset += len(chunk)

        lines = indent_json(plain[start:end])
        return (tuple(leading) + ((lines[0], style),),) + tuple(
            ((line, style),) for line in lines[1:]
        )
    return (spans,)


def label(window, row, col, value, width, attr=0):
    draw(window, row, col, [(value, DEFAULT)], width, attr)


def read_logs(source, inbox):
    try:
        with source:
            for raw in source:
                inbox.put((time.monotonic(), raw))
    except OSError as error:
        inbox.put((None, str(error)))
    finally:
        inbox.put((None, None))


Record = collections.namedtuple("Record", "number name text spans")


class LogBuffer:
    """Keep ordered references to the active query's results for All and each tab."""

    def __init__(self, capacity):
        self.capacity = capacity
        self.sequence = 0
        self.records = collections.deque()
        self.needle = ""
        self.matches = collections.deque()
        self.by_name = collections.defaultdict(collections.deque)

    def _add_match(self, record):
        self.matches.append(record)
        self.by_name[record.name].append(record)

    def append(self, name, text, spans):
        """Store the case-folded search text and original ANSI spans from parse_line."""
        if len(self.records) == self.capacity:
            oldest = self.records.popleft()
            if self.matches and self.matches[0] is oldest:
                self.matches.popleft()
                program = self.by_name[oldest.name]
                program.popleft()
                if not program:
                    del self.by_name[oldest.name]

        self.sequence += 1
        record = Record(self.sequence, name, text, spans)
        self.records.append(record)
        if not self.needle or self.needle in text:
            self._add_match(record)

    def search(self, query):
        needle = query.casefold()
        if needle == self.needle:
            return
        # Extending a query can only remove matches. Backspacing can restore them.
        candidates = self.matches if self.needle in needle else self.records
        self.needle = needle
        self.matches = collections.deque()
        self.by_name.clear()
        for record in candidates:
            if not needle or needle in record.text:
                self._add_match(record)


class LogPage:
    """Walk display rows from a (record number, row offset) scroll position."""

    def __init__(self, records, height, program_colors, pretty_json, wrap_width):
        self.records = records
        self.height = height
        self.program_colors = program_colors
        self.pretty_json = pretty_json
        self.wrap_width = wrap_width

    def _rows(self, record):
        spans = record.spans
        if record.name is not None:
            spans = tuple(color_name(spans, self.program_colors[record.name]))
        lines = pretty_spans(spans) if self.pretty_json else (spans,)
        if self.wrap_width:
            return [row for line in lines for row in wrap_spans(line, self.wrap_width)]
        return lines

    def _walk(self, anchor, direction):
        if anchor is None:
            index = 0 if direction == 1 else len(self.records) - 1
        else:
            # Record numbers are ordered even in a sparse search or program tab.
            index = bisect.bisect_left(self.records, (anchor[0],))
        while 0 <= index < len(self.records):
            record = self.records[index]
            rows = self._rows(record)
            if anchor is not None:
                offset = min(anchor[1], len(rows) - 1)
                anchor = None
            else:
                offset = 0 if direction == 1 else len(rows) - 1
            while 0 <= offset < len(rows):
                yield (record.number, offset), rows[offset]
                offset += direction
            index += direction

    def visible(self, anchor):
        if anchor and self.records and anchor[0] < self.records[0].number:
            # The paused position aged out. Show the first retained page.
            return list(itertools.islice(self._walk(None, 1), self.height))
        return list(itertools.islice(self._walk(anchor, -1), self.height))[::-1]

    def scroll(self, shown, key):
        bottom = shown[-1][0]
        step = self.height if key in (curses.KEY_PPAGE, curses.KEY_NPAGE) else 1
        if key in (curses.KEY_UP, curses.KEY_PPAGE):
            previous = list(itertools.islice(self._walk(bottom, -1), step, step + self.height))
            if len(previous) == self.height:
                return previous[0][0]
            # Clamp at the first full page, just like Home.
        if key in (curses.KEY_DOWN, curses.KEY_NPAGE):
            rows = self._walk(bottom, 1)
            step = max(step, self.height - len(shown))
        else:
            rows = self._walk(None, 1)
            step = self.height - 1
        # Look one row ahead to resume following at the end.
        target = list(itertools.islice(rows, step, step + 2))
        return target[0][0] if len(target) == 2 else None


def view(window, inbox, capacity):
    colors = Colors()
    try:
        curses.curs_set(0)
    except curses.error:
        pass

    logs = LogBuffer(capacity)
    last = {}
    styles = {}
    program_colors = {}
    palette = PROGRAM_COLORS if colors.count == 256 else BASIC_PROGRAM_COLORS
    selected = 0
    tabs = [None]
    query = ""
    editing = False
    previous_query = ""
    anchor = None
    horizontal = 0
    wrapped = False
    pretty_json = False
    eof = False
    input_error = None
    dirty = True
    previous_size = None
    previous_second = None

    while True:
        # Bound time as well as line count when producers send large messages.
        deadline = time.monotonic() + 0.020
        timeout = 0
        for _ in range(1000):
            try:
                received, raw = inbox.get_nowait()
            except queue.Empty:
                timeout = 100
                break
            if received is None:
                if raw is None:
                    eof = True
                else:
                    input_error = raw
                dirty = True
                continue
            name, plain, spans = parse_line(raw, styles)
            if name is not None and name not in program_colors:
                program_colors[name] = program_color(name, palette)
            last[name] = received
            logs.append(name, plain, tuple(spans))
            dirty = True
            if time.monotonic() >= deadline:
                break

        if len(tabs) != len(last) + 1:
            active = tabs[selected]
            programs = sorted((name for name in last if name is not None),
                              key=lambda name: (name.casefold(), name))
            tabs = [None] + ([None] if None in last else []) + programs
            selected = tabs.index(active, 1) if selected else 0
        height, width = window.getmaxyx()
        now = time.monotonic()
        size = (height, width)
        page = max(1, height - 3)
        sidebar = min(34, max(11, width // 3))
        content_col = sidebar + 1
        content_width = max(2, width - content_col - 1)
        if dirty or previous_size != size:
            logs.search(query)
            matching_names = logs.by_name if query else ()
            matches = logs.by_name.get(tabs[selected], ()) if selected else logs.matches
            viewport = LogPage(matches, page, program_colors, pretty_json,
                               content_width if wrapped else None)
            shown = viewport.visible(anchor)
        if dirty or previous_size != size or previous_second != int(now):
            window.erase()
            if height < 5 or width < 24:
                label(window, 0, 0, "Resize terminal (Ctrl+C exits)", max(0, width - 1))
            else:
                label(window, 0, 0, "Program / idle", sidebar, curses.A_BOLD)
                first = min(max(0, selected - (page - 1)), max(0, len(tabs) - page))
                for row, index in enumerate(range(first, min(first + page, len(tabs))), 1):
                    name = tabs[index]
                    title = "All" if index == 0 else name if name is not None else "Unprefixed"
                    idle = age(now - last[name]) if index else ""
                    flags = curses.A_REVERSE if index == selected else 0
                    has_matches = bool(matching_names) if index == 0 else name in matching_names
                    if has_matches:
                        flags |= curses.A_BOLD
                        title = "• " + title
                    name_width = sidebar - len(idle) - bool(idle)
                    if query and not has_matches:
                        flags = curses.A_UNDERLINE if index == selected else 0
                    elif index == selected:
                        label(window, row, 0, " " * sidebar, sidebar, flags)
                    title_flags = idle_flags = flags
                    if query and not has_matches:
                        gray = 245 if colors.count == 256 else 8 if colors.count >= 16 else -1
                        dim = curses.A_DIM if gray == -1 else 0
                        title_flags = idle_flags = colors.attr((gray, -1, flags | dim))
                    elif index and name is not None:
                        title_flags = colors.attr((program_colors[name], -1, flags))
                    label(window, row, 0, title, name_width, title_flags)
                    if idle:
                        label(window, row, sidebar - len(idle), idle, len(idle), idle_flags)
                for row in range(height - 2):
                    label(window, row, sidebar, "│", 1, curses.A_DIM)
                scope = "All programs" if not selected else (tabs[selected] or "Unprefixed")
                status = "EOF" if eof else "Live"
                if input_error:
                    status = f"Read error: {input_error}"
                label(window, 0, content_col, f"{scope} · {status} · {len(matches):,} lines",
                      content_width, curses.A_BOLD)
                for row, (_, spans) in enumerate(shown, 1):
                    draw(window, row, content_col, spans, content_width, colors.attr, horizontal)
                if not shown:
                    message = "No matches" if query else "Waiting for logs…" if not eof else "No logs"
                    label(window, 1, content_col, message, content_width, curses.A_DIM)
                state = "Following" if anchor is None else "Paused (End to follow)"
                wrap_state = "Wrap on" if wrapped else "Wrap off"
                json_state = "JSON on" if pretty_json else "JSON off"
                search = f"Search: {query}" if query or editing else f"{state} · {wrap_state} · {json_state}"
                if editing:
                    search += "▏"
                label(window, height - 2, 0, search, width - 1, curses.A_REVERSE)
                help_text = ("Type to filter · Tab matching tabs · Enter apply · Esc cancel" if editing else
                             "Tab select · / search · w wrap · j JSON · ↑↓ scroll · ←→ pan · Ctrl+C exit")
                label(window, height - 1, 0, help_text, width - 1)
            window.refresh()
            previous_size, previous_second = size, int(now)
            dirty = False

        # Poll for keys between full batches without sleeping on a backlog.
        window.timeout(timeout)
        try:
            key = window.get_wch()
        except curses.error:
            continue
        if key == curses.KEY_RESIZE:
            dirty = True
            continue
        tab_keys = ("\t", curses.KEY_BTAB)
        if key in tab_keys or (not editing and key in ("[", "]")):
            direction = -1 if key in (curses.KEY_BTAB, "[") else 1
            for offset in range(1, len(tabs) + 1):
                candidate = (selected + direction * offset) % len(tabs)
                eligible = bool(matching_names) if candidate == 0 else tabs[candidate] in matching_names
                if not query or eligible:
                    if candidate != selected:
                        selected = candidate
                        anchor, horizontal = None, 0
                    break
        elif editing:
            if key in ("\n", "\r", curses.KEY_ENTER):
                editing = False
            elif key == "\x1b":
                query, editing = previous_query, False
            elif key in ("\b", "\x7f", curses.KEY_BACKSPACE):
                query = query[:-1]
            elif key == "\x15":
                query = ""
            elif isinstance(key, str) and key.isprintable():
                query += key
            anchor = None
        elif key in ("w", "W"):
            wrapped = not wrapped
            horizontal = 0
        elif key in ("j", "J"):
            pretty_json = not pretty_json
        elif key == "/":
            editing, previous_query = True, query
        elif key == "\x1b":
            query, anchor = "", None
        elif key == curses.KEY_END:
            anchor = None
        elif not wrapped and key in (curses.KEY_LEFT, curses.KEY_RIGHT):
            horizontal = max(0, horizontal + (-8 if key == curses.KEY_LEFT else 8))
        elif shown and key in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_PPAGE,
                               curses.KEY_NPAGE, curses.KEY_HOME):
            anchor = viewport.scroll(shown, key)
        dirty = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-lines", type=int, default=50_000,
                        help="total lines retained in memory (default: %(default)s)")
    args = parser.parse_args()
    if args.max_lines < 1:
        parser.error("--max-lines must be positive")
    if sys.stdin.isatty():
        parser.error("pipe your script's output or redirect a log file to stdin")

    try:
        if os.isatty(1) and fcntl.fcntl(1, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDWR:
            tty = os.dup(1)
        else:
            tty = os.open("/dev/tty", os.O_RDWR)
    except OSError as error:
        parser.exit(1, f"logview needs an interactive terminal: {error}\n")

    source = os.fdopen(os.dup(0), encoding="utf-8", errors="replace")
    try:
        os.dup2(tty, 0)
        os.dup2(tty, 1)
    finally:
        os.close(tty)
    inbox = queue.Queue(maxsize=4096)
    threading.Thread(target=read_logs, args=(source, inbox), daemon=True).start()
    try:
        return int(curses.wrapper(view, inbox, args.max_lines))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
