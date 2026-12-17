"""Remote mode (Windows): local input is swallowed, injected input passes, the lock is hidden from capture.

`python tests/test_remote.py` runs everything, and covers the screen for about three seconds.
"""

import ctypes
import os
import queue
import sys
import tempfile
import tkinter as tk
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lockscreen as ls  # noqa: E402

DOWN, UP, MOVE, LDOWN, LUP = 0x0100, 0x0101, 0x0200, 0x0201, 0x0202
PWD = "Test-1234"


@unittest.skipUnless(ls.IS_WIN, "Windows only")
class Hooks(unittest.TestCase):
    def setUp(self):
        self.q = queue.Queue()
        self.m = ls.RemoteInputMonitor(dict(ls.DEFAULT_CONFIG), self.q)
        self.m.held, self.m.caps = set(), False

    def key(self, vk, msg=DOWN, injected=False):
        data = ls.KBDLLHOOKSTRUCT(vk, 0, 0x10 if injected else 0, 0, 0)
        return self.m._kb_hook(0, msg, ctypes.addressof(data))

    def mouse(self, msg, injected=False):
        data = ls.MSLLHOOKSTRUCT()
        data.flags = 1 if injected else 0
        return self.m._ms_hook(0, msg, ctypes.addressof(data))

    def typed(self):
        out = []
        while not self.q.empty():
            kind, text = self.q.get()
            if kind == "pwd":
                out.append(text)
        return out

    def test_local_keys_fill_the_password_and_go_no_further(self):
        for vk, msg in ((0xA0, DOWN), (0x41, DOWN), (0x41, UP), (0xA0, UP), (0x42, DOWN), (0x08, DOWN), (0x0D, DOWN)):
            self.assertEqual(self.key(vk, msg), 1)
        self.assertEqual(self.typed(), ["+A", "+b", "back", "enter"])

    def test_injected_keys_pass_and_are_not_recorded(self):
        for vk in (0x41, 0x5B, 0x09):  # A, Win, Tab
            self.assertNotEqual(self.key(vk, injected=True), 1)
        self.assertTrue(self.q.empty())

    def test_mouse(self):
        for msg in (MOVE, LDOWN, LUP):
            self.assertEqual(self.mouse(msg), 1)
            self.assertNotEqual(self.mouse(msg, injected=True), 1)

    def test_detection_switches_still_apply(self):
        self.m.report_mouse = self.m.cfg["keyboard_enabled"] = False
        self.assertEqual(self.mouse(MOVE), 1)  # still blocked, just not reported
        self.assertEqual(self.key(0x41), 1)
        kinds = set()
        while not self.q.empty():
            kinds.add(self.q.get()[0])
        self.assertEqual(kinds, {"pwd"})

    def test_release_of_what_was_held_at_the_start_passes_once(self):
        self.m.held = {0x0D, 0x01}
        self.assertNotEqual(self.key(0x0D, UP), 1)
        self.assertEqual(self.key(0x0D, UP), 1)
        self.assertNotEqual(self.mouse(LUP), 1)
        self.assertEqual(self.mouse(LUP), 1)


@unittest.skipUnless(ls.IS_WIN, "Windows only")
class RealScreen(unittest.TestCase):
    def test_lock(self):
        from PIL import ImageChops, ImageGrab
        ls.set_dpi_aware()
        ls.LOG_DIR = tempfile.mkdtemp(prefix="lockscreen-test-")
        salt = "00" * 16
        cfg = dict(ls.DEFAULT_CONFIG, remote_mode=True, pwd_salt=salt, pwd_hash=ls.hash_password(PWD, salt))
        root = tk.Tk()
        ls.pick_fonts(root)
        root.withdraw()
        root.after(20000, root.destroy)  # never leave the machine locked if something goes wrong
        result, seen = {}, {}
        u = ls._user32
        u.WindowFromPoint.argtypes, u.WindowFromPoint.restype = (ls.wt.POINT,), ls.wt.HWND
        root.update()
        seen["before"] = ImageGrab.grab()
        seen["front"] = u.GetForegroundWindow()
        lock = ls.LockScreen(root, cfg, lambda s: (result.update(s), root.after(100, root.destroy)))

        def look():
            seen["during"] = ImageGrab.grab()
            aff = ls.wt.DWORD()
            u.GetWindowDisplayAffinity(ls.wt.HWND(lock.hwnd), ctypes.byref(aff))
            seen["affinity"], seen["visible"] = aff.value, bool(u.IsWindowVisible(ls.wt.HWND(lock.hwnd)))
            w, h = seen["during"].size
            hit = u.WindowFromPoint(ls.wt.POINT(w // 2, h // 2))
            seen["click_through"] = u.GetAncestor(hit, 2) != lock.hwnd
            seen["front_kept"] = u.GetForegroundWindow() != lock.hwnd
            with self.assertRaises(OSError):
                ls.LockScreen(root, cfg, None)
            for ch in "wrong":
                lock.events.put(("pwd", "+" + ch))
            lock.events.put(("pwd", "enter"))
            root.after(700, right)

        def right():
            for ch in PWD:
                lock.events.put(("pwd", "+" + ch))
            lock.events.put(("pwd", "enter"))

        root.after(1500, look)
        root.mainloop()

        navy = tuple(int(ls.BG[i:i + 2], 16) for i in (1, 3, 5))
        im = seen["during"].convert("RGB").resize((200, 125))
        share = sum(n for n, p in im.getcolors(25000) if p == navy) / 25000
        diff = ImageChops.difference(seen["before"].convert("L"), seen["during"].convert("L")).resize((200, 125))
        changed = sum(diff.histogram()[25:]) / 25000
        print(f"\nlock colour in capture: {share:.1%}, capture changed: {changed:.1%}, affinity {seen['affinity']:#x}")
        self.assertTrue(seen["visible"])
        self.assertEqual(seen["affinity"], 0x11)
        self.assertLess(share, 0.05)
        self.assertTrue(seen["click_through"])
        self.assertTrue(seen["front_kept"])
        self.assertEqual(result.get("password"), 1)


if __name__ == "__main__":
    unittest.main()
