"""Check your database against the chapters.

    python check.py 3                 chapters 1 to 3, using workspace/main.py
    python check.py 3 --only          chapter 3 alone
    python check.py 2 --server "node workspace/main.js"
"""
import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    files = sorted((ROOT / "tests").glob("test_*.py"))
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("chapter", nargs="?", type=int, default=len(files),
                   choices=range(1, len(files) + 1), metavar=f"1-{len(files)}")
    p.add_argument("--only", action="store_true", help="skip the earlier chapters")
    p.add_argument("--server", default="python workspace/main.py",
                   help="command that starts your database")
    p.add_argument("--all-failures", action="store_true",
                   help="keep going after the first failure in a chapter")
    p.add_argument("--jobs", type=int, default=min(4, max(1, (os.cpu_count() or 2) // 2)),
                   help="chapters to check at the same time")
    options = p.parse_args()
    environment = os.environ | {"DATABASE_SERVER": options.server}

    def run(path):
        command = [sys.executable, "-W", "ignore::ResourceWarning", "-m", "unittest", f"tests.{path.stem}"]
        if not options.all_failures:
            command.append("--failfast")
        return subprocess.run(command, cwd=ROOT, env=environment, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    chosen = files[options.chapter - 1 if options.only else 0:options.chapter]
    with ThreadPoolExecutor(options.jobs) as pool:
        results = pool.map(run, chosen)
        for path, result in zip(chosen, results):
            title = path.stem[5:].replace("_", " ")
            if result.returncode == 0:
                print(f"pass  {title}", flush=True)
                continue
            print(f"FAIL  {title}\n\n{result.stdout}")
            print(f"Start with this one. The chapter is lessons/{path.stem[5:]}.md")
            pool.shutdown(cancel_futures=True)
            return 1
    print("\nAll passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
