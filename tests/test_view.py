"""Exercise the live viewer with deterministic input between keystrokes."""

import curses
import queue
import time
import unittest
from unittest import mock

import logview


class ScriptedWindow:
    def __init__(self, events):
        self.inbox = queue.Queue()
        self.events = iter(events)
        self.frames = []

    def feed(self, lines):
        for line in lines:
            self.inbox.put((time.monotonic(), line + "\n"))

    def getmaxyx(self):
        return 6, 60  # Three visible log rows.

    def timeout(self, milliseconds):
        pass

    def erase(self):
        height, width = self.getmaxyx()
        self.screen = [[" "] * width for _ in range(height)]

    def addstr(self, row, col, text, flags):
        self.screen[row][col:col + len(text)] = text

    def refresh(self):
        self.frames.append(["".join(row).rstrip() for row in self.screen])

    def get_wch(self):
        event = next(self.events)
        if isinstance(event, list):
            self.feed(event)
            raise curses.error  # No keystroke during this batch of logs.
        return event


def logs(frame):
    return [row.partition("│")[2] for row in frame[1:-2]]


class SearchTests(unittest.TestCase):
    def test_only_new_lines_are_checked_until_the_query_changes(self):
        checked = []

        class Text(str):
            def __contains__(self, needle):
                checked.append(self)
                return super().__contains__(needle)

        buffer = logview.LogBuffer(4)
        for text in ("hit", "miss", "history", "other"):
            buffer.append(None, Text(text), ())
        buffer.search("HI")
        checked.clear()
        buffer.append(None, Text("hitch"), ())
        buffer.search("hi")
        self.assertEqual(checked, ["hitch"])
        self.assertEqual([r.text for r in buffer.matches], ["history", "hitch"])

        checked.clear()
        buffer.search("hit")
        self.assertEqual(checked, ["history", "hitch"])
        self.assertEqual([r.text for r in buffer.matches], ["hitch"])
        buffer.search("hi")
        self.assertEqual([r.text for r in buffer.matches], ["history", "hitch"])
        buffer.search("")
        self.assertEqual([r.text for r in buffer.by_name[None]],
                         ["miss", "history", "other", "hitch"])


class ViewTests(unittest.TestCase):
    def replay(self, lines, *events, capacity=50_000):
        window = ScriptedWindow(events)
        window.feed(lines)
        with self.assertRaises(StopIteration):
            logview.view(window, window.inbox, capacity)
        return window.frames

    def test_slow_input_batch_polls_for_keys_before_draining_backlog(self):
        window = ScriptedWindow(["j"])
        window.timeout = mock.Mock()
        # Simulate one expensive record without sleeping or timing the test.
        with mock.patch.object(logview.time, "monotonic", return_value=0) as clock:
            window.feed(["first", '[api] {"i":2}'])
            get = window.inbox.get_nowait

            def receive():
                item = get()
                clock.return_value = 0.1
                return item

            window.inbox.get_nowait = receive
            with self.assertRaises(StopIteration):
                logview.view(window, window.inbox, 10)
        self.assertEqual(window.timeout.call_args_list[0], mock.call(0))
        self.assertEqual(logs(window.frames[0])[0], "first")
        self.assertEqual(logs(window.frames[1]), ["[api] {", '  "i": 2', "}"])

    def test_full_buffer_formats_only_the_visible_page(self):
        lines = [f"[svc-{i % 20}] event {i} {{}}" for i in range(500)]
        with mock.patch.object(logview, "pretty_spans", wraps=logview.pretty_spans) as pretty, \
                mock.patch.object(logview, "wrap_spans", wraps=logview.wrap_spans) as wrap:
            frames = self.replay(lines, "j", "w", *"/event\n", ["[svc-0] event 500 {}"],
                                 capacity=len(lines))
        self.assertIn("500 lines", frames[-1][0])
        self.assertEqual(logs(frames[-1])[-1], "[svc-0] event 500 {}")
        # Each record here fits on a single row. The terminal has three log rows.
        self.assertLessEqual(pretty.call_count, 3 * len(frames))
        self.assertLessEqual(wrap.call_count, 3 * len(frames))

    def test_scroll_by_display_row_across_wrapped_json_and_plain_logs(self):
        payload = '[api] {"msg":"word word word word word the-end"}'
        frames = self.replay(["before", payload, "after"], "j", "w", curses.KEY_UP,
                             curses.KEY_UP, curses.KEY_PPAGE, curses.KEY_DOWN,
                             curses.KEY_NPAGE, curses.KEY_HOME)
        tail, up, up_again, top, down, bottom, home = frames[-7:]
        message = '  "msg": "word word word word word'
        self.assertIn("3 lines", tail[0])
        self.assertEqual(logs(tail), ['the-end"', "}", "after"])
        self.assertEqual(logs(up), [message, 'the-end"', "}"])
        self.assertEqual(logs(up_again), ["[api] {", message, 'the-end"'])
        self.assertEqual(logs(top), ["before", "[api] {", message])
        self.assertEqual(logs(down), logs(up_again))
        self.assertEqual(logs(bottom), logs(tail))
        self.assertIn("Following", bottom[-2])
        self.assertEqual(logs(home), logs(top))

    def test_paused_rows_stay_put_until_evicted_then_end_resumes_following(self):
        frames = self.replay(list("123456"), curses.KEY_UP, ["7"], ["8", "9", "10", "11"],
                             curses.KEY_END, ["12"], capacity=6)
        _, paused, kept, evicted, end, live = frames
        self.assertEqual(logs(paused), ["3", "4", "5"])
        self.assertEqual(logs(kept), logs(paused))
        self.assertEqual(logs(evicted), ["6", "7", "8"])
        self.assertIn("Paused", evicted[-2])
        self.assertEqual(logs(end), ["9", "10", "11"])
        self.assertEqual(logs(live), ["10", "11", "12"])
        self.assertIn("Following", live[-2])

    def test_search_updates_matching_tabs_and_counts_as_results_expire(self):
        frames = self.replay(
            ['[api] {"Hit":1}', '[api] {"HIT":12}', "[job] idle"],
            "j", *'/hit":1\n', "\t", ['[job] {"hit":13}'], ['[job] {"hit":14}'],
            "\t", "\t", ["[api] idle"] * 3, capacity=3,
        )
        api, both, expired, job, combined, empty = frames[-6:]
        self.assertIn("api · Live · 2 lines", api[0])
        self.assertNotIn("• job", api[3])
        self.assertIn("api · Live · 1 lines", both[0])
        self.assertIn("• api", both[2])
        self.assertIn("• job", both[3])
        self.assertIn("api · Live · 0 lines", expired[0])
        self.assertNotIn("• api", expired[2])
        self.assertEqual(logs(expired)[0], "No matches")
        self.assertIn("job · Live · 2 lines", job[0])
        self.assertEqual(logs(job), ["[job] {", '  "hit": 14', "}"])
        self.assertIn("All programs · Live · 2 lines", combined[0])
        self.assertIn("All programs · Live · 0 lines", empty[0])
        self.assertNotIn("•", "".join(empty))
