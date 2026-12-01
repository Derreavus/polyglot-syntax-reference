"""The checker tests that need a real toolchain must not be skippable by accident.

A skipped test reports success. If a CI job's toolchain step breaks, or moves after the tests, the job would pass while running
none of them. So the jobs that install a toolchain set ``REQUIRE_<NAME>_TOOLCHAIN``, and the test modules turn a missing
toolchain into an error under that variable. These tests guard the helper, the modules that use it and the CI file that sets it.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from support import skip_unless_toolchain, toolchain_required  # noqa: E402

WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
CHECKER_TESTS = ("test_cpp_examples_check", "test_csharp_examples_check", "test_python_examples_check", "test_rust_examples_check")


def run_decorated(available: bool) -> unittest.TestResult:
    @skip_unless_toolchain("DEMO", available, "no demo toolchain")
    class Demo(unittest.TestCase):
        def test_it_runs(self) -> None:
            pass

    result = unittest.TestResult()
    unittest.TestLoader().loadTestsFromTestCase(Demo).run(result)
    return result


class HelperTests(unittest.TestCase):
    def test_only_a_non_empty_non_zero_value_makes_a_toolchain_required(self) -> None:
        for value, expected in (("1", True), ("true", True), (" 1 ", True), ("", False), ("0", False), ("  ", False)):
            with mock.patch.dict(os.environ, {"REQUIRE_DEMO_TOOLCHAIN": value}):
                self.assertEqual(toolchain_required("DEMO"), expected, repr(value))
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("REQUIRE_DEMO_TOOLCHAIN", None)
            self.assertFalse(toolchain_required("DEMO"))

    def test_a_missing_toolchain_is_a_skip_when_it_is_not_required(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("REQUIRE_DEMO_TOOLCHAIN", None)
            result = run_decorated(available=False)
        self.assertEqual((len(result.skipped), result.testsRun), (1, 1))

    def test_a_missing_toolchain_is_an_error_when_it_is_required(self) -> None:
        with mock.patch.dict(os.environ, {"REQUIRE_DEMO_TOOLCHAIN": "1"}):
            with self.assertRaisesRegex(RuntimeError, "REQUIRE_DEMO_TOOLCHAIN is set.*no demo toolchain"):
                run_decorated(available=False)

    def test_an_available_toolchain_runs_the_tests_whether_or_not_it_is_required(self) -> None:
        for required in ("1", ""):
            with mock.patch.dict(os.environ, {"REQUIRE_DEMO_TOOLCHAIN": required}):
                result = run_decorated(available=True)
            self.assertEqual((len(result.skipped), len(result.failures), len(result.errors), result.testsRun), (0, 0, 0, 1), required)


class ModuleTests(unittest.TestCase):
    def test_every_checker_test_module_goes_through_the_helper(self) -> None:
        for name in CHECKER_TESTS:
            text = (ROOT / "tests" / "checkers" / f"{name}.py").read_text(encoding="utf-8")
            self.assertIn("skip_unless_toolchain(", text, name)
            self.assertNotRegex(text, r"unittest\.skipUnless\((HAS_COMPILER|HAVE_ALL|ON_PROBED_PYTHON)", name)

    def test_a_required_but_missing_toolchain_stops_the_module_from_loading(self) -> None:
        """With no rustc on the path and the variable set, the Rust tests must fail loudly, not pass by skipping."""
        env = {**os.environ, "REQUIRE_RUST_TOOLCHAIN": "1", "PATH": os.devnull}
        run = subprocess.run([sys.executable, "-m", "unittest", "tests.checkers.test_rust_examples_check"], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("REQUIRE_RUST_TOOLCHAIN is set", run.stderr + run.stdout)
        env.pop("REQUIRE_RUST_TOOLCHAIN")
        quiet = subprocess.run([sys.executable, "-m", "unittest", "tests.checkers.test_rust_examples_check"], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(quiet.returncode, 0, quiet.stderr[-600:])
        self.assertIn("skipped", quiet.stderr)


def workflow_steps() -> list[tuple[str, str, str]]:
    """(job, step name, step text) for every step in the CI file, in order."""
    steps, job, name, body = [], "", None, []
    in_jobs = False

    def close() -> None:
        if name is not None:
            steps.append((job, name, "\n".join(body)))

    for line in WORKFLOW.splitlines():
        if line == "jobs:":
            in_jobs = True
        elif in_jobs and (match := re.match(r"^  ([\w-]+):\s*$", line)):
            close(); job, name, body = match.group(1), None, []
        elif in_jobs and (match := re.match(r"^      - name: (.+?)\s*$", line)):
            close(); name, body = match.group(1), [line]
        elif name is not None:
            body.append(line)
    close()
    return steps


class CiWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.steps = workflow_steps()

    def index(self, job: str, phrase: str) -> int:
        found = [i for i, (j, n, _) in enumerate(self.steps) if j == job and phrase in n]
        self.assertEqual(len(found), 1, f"expected one step in {job!r} with {phrase!r} in its name, found {len(found)}")
        return found[0]

    def test_the_parser_sees_both_jobs(self) -> None:
        self.assertEqual({j for j, _, _ in self.steps}, {"validate", "cpp-toolchains"})

    def test_the_python_checker_tests_are_required_in_the_main_unit_test_step(self) -> None:
        body = self.steps[self.index("validate", "Unit tests")][2]
        self.assertIn('REQUIRE_PYTHON_TOOLCHAIN: "1"', body)
        self.assertIn("unittest discover -s tests", body)

    def test_the_rust_tests_run_after_the_toolchains_on_the_oldest_and_newest(self) -> None:
        installed, tests = self.index("validate", "Install the Rust toolchains"), self.index("validate", "Rust checker tests")
        self.assertGreater(tests, installed)
        body = self.steps[tests][2]
        for part in ('REQUIRE_RUST_TOOLCHAIN: "1"', "tests.checkers.test_rust_examples_check", "RUSTUP_TOOLCHAIN", "1.75.0", "1.95.0"):
            self.assertIn(part, body)
        for version in ("1.75.0", "1.95.0"):  # the pinned versions are the ones the checker itself runs on
            self.assertIn(version, self.steps[self.index("validate", "Rust examples and probes")][2])

    def test_the_csharp_tests_run_after_the_sdks_and_mono(self) -> None:
        for before in ("Install the .NET SDKs", "Install Mono"):
            self.assertGreater(self.index("validate", "C# checker tests"), self.index("validate", before))
        body = self.steps[self.index("validate", "C# checker tests")][2]
        self.assertIn('REQUIRE_CSHARP_TOOLCHAIN: "1"', body)
        self.assertIn("tests.checkers.test_csharp_examples_check", body)

    def test_the_cpp_tests_run_in_the_job_that_installs_the_eighteen_configurations(self) -> None:
        self.assertGreater(self.index("cpp-toolchains", "C++ checker tests"), self.index("cpp-toolchains", "Install the GCC and Clang"))
        body = self.steps[self.index("cpp-toolchains", "C++ checker tests")][2]
        self.assertIn('REQUIRE_CPP_TOOLCHAIN: "1"', body)
        self.assertIn("tests.checkers.test_cpp_examples_check", body)

    def test_each_toolchain_variable_is_set_only_where_that_toolchain_is_installed(self) -> None:
        where = {}
        for job, name, body in self.steps:
            for variable in re.findall(r"REQUIRE_(\w+)_TOOLCHAIN", body):
                where.setdefault(variable, set()).add(job)
        self.assertEqual(where, {"PYTHON": {"validate"}, "RUST": {"validate"}, "CSHARP": {"validate"}, "CPP": {"cpp-toolchains"}})


if __name__ == "__main__":
    unittest.main()
