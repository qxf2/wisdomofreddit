"""
Run the high priority UI and API tests and report the results to Testiny (#77).

    python tests/report_to_testiny.py              run the tests and upload
    python tests/report_to_testiny.py --no-upload  run the tests, only write results.xml

Needs the app running, Node.js (for npx) and a Testiny API key in the
TESTINY_API_KEY environment variable. Never put the key in a file in this repo.
tests/testiny_cases.json says which Testiny test case each test belongs to.
"""
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(TESTS_DIR)
RESULTS = os.path.join(REPO_DIR, "results.xml")
TEST_FILES = ["tests/ui/test_high_priority_ui.py", "tests/api/test_high_priority_api.py"]
CLI = "@testiny/cli@1.43.3"
PROJECT = os.environ.get("TESTINY_PROJECT", "1")    # 1 = Wisdom of Reddit


def link_to_test_cases(results_file, cases):
    """Make one result per Testiny test case, named e.g. 'TC-1 test_homepage_loads'.
    Testiny finds the test case from the TC number. A test that runs several
    times (parametrize) is one test case: it fails if any of the runs fail."""
    tree = ET.parse(results_file)
    for suite in tree.iter("testsuite"):
        kept = {}
        for result in suite.findall("testcase"):
            name = result.get("name").split("[")[0]
            if name not in cases:
                raise SystemExit(f"Add {name} to tests/testiny_cases.json first.")
            result.set("name", f"{cases[name]} {name}")
            if name not in kept:
                kept[name] = result
                continue
            first = kept[name]
            total = float(first.get("time", 0)) + float(result.get("time", 0))
            first.set("time", f"{total:.3f}")
            first.extend(list(result))    # failure details, if any
            suite.remove(result)
        results = suite.findall("testcase")
        suite.set("tests", str(len(results)))
        for kind, tag in (("failures", "failure"), ("errors", "error"), ("skipped", "skipped")):
            suite.set(kind, str(sum(r.find(tag) is not None for r in results)))
    tree.write(results_file, encoding="utf-8", xml_declaration=True)


def main():
    upload = "--no-upload" not in sys.argv
    npx = shutil.which("npx")
    if upload and not os.environ.get("TESTINY_API_KEY"):
        raise SystemExit("Set TESTINY_API_KEY first (or use --no-upload).")
    if upload and not npx:
        raise SystemExit("npx not found. Install Node.js first (or use --no-upload).")

    if os.path.exists(RESULTS):
        os.remove(RESULTS)    # never upload results from an older run
    tests = subprocess.run([sys.executable, "-m", "pytest", *TEST_FILES, "-v",
                            f"--junitxml={RESULTS}"], cwd=REPO_DIR)
    if tests.returncode not in (0, 1) or not os.path.exists(RESULTS):
        raise SystemExit("The tests did not run properly, so nothing was uploaded.")

    with open(os.path.join(TESTS_DIR, "testiny_cases.json"), encoding="utf-8") as fp:
        link_to_test_cases(RESULTS, json.load(fp))
    print("Results are in", RESULTS)

    if upload:
        # --testcases fail: stop if a TC number is not in Testiny, don't make a new case
        done = subprocess.run([npx, "--yes", CLI, "testrun", "--confirm", "--quiet",
                               "--project", PROJECT, "--junit", RESULTS, "--testcases", "fail",
                               "--junit-ignore-classname", "--name", "Automated UI + API %date"],
                              cwd=REPO_DIR)
        if done.returncode:
            raise SystemExit("The upload to Testiny failed. See the message above.")
    sys.exit(tests.returncode)


if __name__ == "__main__":
    main()
