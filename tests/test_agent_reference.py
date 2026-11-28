import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


TEST_DIR = Path(__file__).resolve().parent
RUNTIME = TEST_DIR.parent / "dotconfig" / "nvim"
AGENT_COMMANDS = ("codex", "pi", "claude", "dsclaude", "opencode")


class AgentReferenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for command in ("nvim", "tmux", "cc"):
            if shutil.which(command) is None:
                raise RuntimeError(f"Install {command} to run the file reference tests")
        cls.tmux_executable = shutil.which("tmux")

        binaries = tempfile.TemporaryDirectory(prefix="nvim-ref-bin-", dir="/tmp")
        cls.addClassCleanup(binaries.cleanup)
        cls.binaries = Path(binaries.name)
        capture = cls.binaries / "capture_input"
        subprocess.run(
            ["cc", "-Wall", "-Wextra", str(TEST_DIR / "fixtures/capture_input.c"), "-o", str(capture)],
            check=True,
            timeout=30,
        )
        for name in (*AGENT_COMMANDS, "unrelated"):
            shutil.copy2(capture, cls.binaries / name)

    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="nvim-ref-", dir="/tmp")
        self.addCleanup(workspace.cleanup)
        self.directory = Path(workspace.name).resolve()
        self.project = self.directory / "project"
        self.source = self.project / "src/main.rs"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("line\n" * 20)
        self.socket = self.directory / "tmux.sock"
        self.clipboard = self.directory / "clipboard"
        self.clipboard.write_bytes(b"")

        self.env = os.environ.copy()
        for name in ("TMUX", "TMUX_PANE", "NVIM", "NVIM_LISTEN_ADDRESS"):
            self.env.pop(name, None)
        self.tools = self.directory / "bin"
        self.tools.mkdir()
        self.env.update(
            PATH=f"{self.tools}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
            NVIM_LOG_FILE=os.devnull,
            XDG_STATE_HOME=str(self.directory / "state"),
            AGENT_REFERENCE_TEST_RUNTIME=str(RUNTIME),
            AGENT_REFERENCE_TEST_CLIPBOARD=str(self.clipboard),
        )
        self.write_executable("pbcopy", '#!/bin/sh\ncat > "$AGENT_REFERENCE_TEST_CLIPBOARD"\n')
        self.write_executable("pbpaste", '#!/bin/sh\ncat "$AGENT_REFERENCE_TEST_CLIPBOARD"\n')

        self.addCleanup(self.stop_tmux)
        self.left_pane = self.tmux(
            "-f", os.devnull, "new-session", "-d", "-P", "-F", "#{pane_id}", "sleep", "300"
        ).decode().strip()

    def write_executable(self, name, source):
        executable = self.tools / name
        executable.write_text(source)
        executable.chmod(0o755)

    def run_command(self, args, env=None):
        result = subprocess.run(
            args, cwd=self.project, env=self.env if env is None else env,
            capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return result.stdout

    def tmux(self, *args):
        return self.run_command([self.tmux_executable, "-S", str(self.socket), *args])

    def stop_tmux(self):
        subprocess.run(
            [self.tmux_executable, "-S", str(self.socket), "kill-server"],
            env=self.env, capture_output=True, timeout=5,
        )

    def press_mapping(self, keys=",a", *, file=None, setup="", check="", in_tmux=True, socket=None):
        environment = self.env.copy()
        if in_tmux:
            environment.update(TMUX=f"{socket or self.socket},0,0", TMUX_PANE=self.left_pane)

        initialize = (
            "vim.opt.runtimepath:prepend(vim.env.AGENT_REFERENCE_TEST_RUNTIME); "
            "vim.g.mapleader = ','; require('agent_reference').setup()"
        )
        exercise = (
            "local ok, err = pcall(function()\n"
            f"{setup}\n"
            f"vim.api.nvim_feedkeys({json.dumps(keys)}, 'mx', false)\n"
            f"{check}\n"
            "end); if not ok then vim.api.nvim_err_writeln(tostring(err)); vim.cmd.cquit() end"
        )
        args = ["nvim", "--headless", "-u", "NONE", "-i", "NONE", "--cmd", f"lua {initialize}"]
        if file is not None:
            args.append(str(file))
        self.run_command([*args, f"+lua {exercise}", "+qa!"], environment)

    def start_capture_pane(self, name, direction="-h"):
        capture = self.directory / f"{name}.input"
        pane = self.tmux(
            "split-window", "-d", direction, "-t", self.left_pane,
            "-P", "-F", "#{pane_id}", str(self.binaries / name), str(capture),
        ).decode().strip()
        self.wait_for(lambda: capture.exists(), f"{name} did not open its capture file")
        return pane, capture

    def wait_for(self, condition, message):
        deadline = time.monotonic() + 3
        while not condition():
            if time.monotonic() >= deadline:
                self.fail(message)
            time.sleep(0.02)

    def active_pane(self):
        return self.tmux("display-message", "-p", "#{pane_id}").decode().strip()

    def assert_buffer(self, expected):
        self.assertEqual(self.tmux("save-buffer", "-"), expected)

    def test_normal_mode_copies_path_from_launch_directory(self):
        self.press_mapping(
            "12G,a", file=self.source, setup="vim.cmd.lcd('src')",
            check="assert(vim.fn.mode() == 'n')",
        )
        self.assert_buffer(b"src/main.rs ")

    def test_file_outside_launch_directory_uses_absolute_path(self):
        sibling = self.directory / "project-other"
        sibling.mkdir()
        outside = sibling / "shared.lua"
        outside.write_text("line\n" * 20)
        self.press_mapping(file=outside)
        self.assert_buffer(f"{outside} ".encode())
        self.press_mapping("12GV6j,a", file=outside)
        self.assert_buffer(f"{outside}:12-18 ".encode())

    def test_visual_mode_copies_line_or_range_and_returns_to_normal(self):
        for keys, expected in (
            ("12Gv,a", b"src/main.rs:12 "),
            ("12GV6j,a", b"src/main.rs:12-18 "),
            ("18GV6k,a", b"src/main.rs:12-18 "),
        ):
            with self.subTest(keys=keys):
                self.press_mapping(keys, file=self.source, check="assert(vim.fn.mode() == 'n')")
                self.assert_buffer(expected)

        self.press_mapping(
            "18GV6k,agv", file=self.source,
            check="assert(vim.fn.mode() == 'V' and vim.fn.line('v') == 18 and vim.fn.line('.') == 12)",
        )

    def test_unnamed_and_terminal_buffers_warn_without_copying(self):
        self.tmux("set-buffer", "previous reference")
        for setup in ("", "vim.api.nvim_open_term(0, {})"):
            with self.subTest(setup=setup):
                self.press_mapping(
                    setup=setup,
                    check="assert(vim.fn.execute('messages'):find('named file', 1, true))",
                )
                self.assert_buffer(b"previous reference")

    def test_supported_right_pane_receives_exact_reference_and_focus(self):
        for agent in AGENT_COMMANDS:
            with self.subTest(agent=agent):
                right, capture = self.start_capture_pane(agent)
                try:
                    self.press_mapping("12GV6j,a", file=self.source, check="assert(vim.fn.mode() == 'n')")
                    expected = b"src/main.rs:12-18 "
                    self.wait_for(lambda: capture.stat().st_size >= len(expected), f"Nothing pasted to {agent}")
                    self.assertEqual(capture.read_bytes(), expected)
                    self.assertEqual(self.active_pane(), right)
                    self.assert_buffer(expected)

                    self.tmux("paste-buffer", "-p", "-t", right)
                    self.wait_for(
                        lambda: capture.stat().st_size >= 2 * len(expected), f"Could not paste again to {agent}",
                    )
                    self.assertEqual(capture.read_bytes(), expected * 2)
                finally:
                    self.tmux("kill-pane", "-t", right)

    def test_originating_pane_determines_target_even_in_inactive_window(self):
        right, capture = self.start_capture_pane("codex")
        other = self.tmux("new-window", "-P", "-F", "#{pane_id}", "sleep", "300").decode().strip()
        self.assertEqual(self.active_pane(), other)

        self.press_mapping(file=self.source)
        expected = b"src/main.rs "
        self.wait_for(
            lambda: capture.stat().st_size >= len(expected), "Nothing pasted to the originating pane's neighbor",
        )
        self.assertEqual(capture.read_bytes(), expected)
        self.assertEqual(self.active_pane(), right)
        self.assert_buffer(expected)

    def test_unrelated_right_pane_and_agent_below_use_manual_paste(self):
        _, unrelated = self.start_capture_pane("unrelated")
        _, below = self.start_capture_pane("codex", "-v")
        self.press_mapping(file=self.source)
        self.assertEqual(self.active_pane(), self.left_pane)
        self.assert_buffer(b"src/main.rs ")
        self.assertEqual(unrelated.read_bytes(), b"")
        self.assertEqual(below.read_bytes(), b"")

    def test_tmux_copy_failure_keeps_visual_selection(self):
        self.tmux("set-buffer", "previous reference")
        self.press_mapping(
            "12GV6j,a", file=self.source, socket=self.directory / "missing.sock",
            check="assert(vim.fn.mode() == 'V' and vim.fn.line('v') == 12 and vim.fn.line('.') == 18)",
        )
        self.assert_buffer(b"previous reference")

    def test_paste_failure_after_copy_still_returns_to_normal_mode(self):
        _, capture = self.start_capture_pane("codex")
        # Fail the paste at the tmux boundary while the buffer copy still runs.
        self.write_executable(
            "tmux",
            "#!/usr/bin/env python3\n"
            "import os, sys\n"
            "args = sys.argv[1:]\n"
            "if 'paste-buffer' in args:\n"
            "    args[args.index('-t', args.index('paste-buffer')) + 1] = '%999999'\n"
            f"os.execv({self.tmux_executable!r}, ['tmux', *args])\n",
        )
        self.press_mapping("12Gv,a", file=self.source, check="assert(vim.fn.mode() == 'n')")
        self.assert_buffer(b"src/main.rs:12 ")
        self.assertEqual(capture.read_bytes(), b"")
        self.assertEqual(self.active_pane(), self.left_pane)

    @unittest.skipUnless(sys.platform == "darwin", "macOS clipboard fallback")
    def test_standalone_clipboard_success_and_failure(self):
        self.press_mapping(file=self.source, in_tmux=False)
        self.assertEqual(self.clipboard.read_bytes(), b"src/main.rs ")
        self.press_mapping(
            "12GV6j,a", file=self.source, in_tmux=False, check="assert(vim.fn.mode() == 'n')",
        )
        self.assertEqual(self.clipboard.read_bytes(), b"src/main.rs:12-18 ")

        self.write_executable("pbcopy", "#!/bin/sh\nexit 1\n")
        self.press_mapping(
            "12Gv,a", file=self.source, in_tmux=False, check="assert(vim.fn.mode() == 'v')",
        )
        self.assertEqual(self.clipboard.read_bytes(), b"src/main.rs:12-18 ")


if __name__ == "__main__":
    unittest.main()
