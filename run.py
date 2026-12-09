
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent
API_SCRIPT = ROOT / "accounting_api.py"
API_HEALTH_URL = "http://127.0.0.1:8080/health"
API_STARTUP_TIMEOUT = 20


def api_is_healthy() -> bool:
    try:
        with urlopen(API_HEALTH_URL, timeout=2) as response:
            return response.status == 200
    except (URLError, OSError, TimeoutError):
        return False


def stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return

    process.terminate()

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def start_api() -> subprocess.Popen | None:
    if api_is_healthy():
        print("Accounting API is already running.")
        return None

    print("Starting assessment-provided accounting API...")

    process = subprocess.Popen(
        [sys.executable, str(API_SCRIPT)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        deadline = time.monotonic() + API_STARTUP_TIMEOUT

        while time.monotonic() < deadline:
            if api_is_healthy():
                print("Accounting API is ready.")
                return process

            if process.poll() is not None:
                raise RuntimeError(
                    "Accounting API stopped before becoming healthy. "
                    "Check whether port 8080 is available."
                )

            time.sleep(0.25)

        raise RuntimeError(
            f"Accounting API did not become healthy within "
            f"{API_STARTUP_TIMEOUT} seconds."
        )

    except BaseException:
        stop_process(process)
        raise


def main() -> int:
    if not API_SCRIPT.is_file():
        print(f"Accounting API script not found: {API_SCRIPT}")
        return 1

    arguments = sys.argv[1:]

    if not arguments:
        print(
            "Usage: uv run python run.py "
            "<invoice-path> [--extract | --validate | --register] "
            "[--approve-review]"
        )
        return 2

    needs_api = "--validate" in arguments or "--register" in arguments

    api_process = None
    cli_process = None

    try:
        if needs_api:
            api_process = start_api()

        command = [
            sys.executable,
            "-m",
            "invoice_intake.cli",
            *arguments,
        ]

        cli_process = subprocess.Popen(command, cwd=ROOT)
        result = cli_process.wait()

        if api_process is not None:
            print()
            print("The accounting API will remain running.")
            print("You can verify registered invoices through the API.")
            print("Press Ctrl+C when you want to stop the API.")

            while True:
                time.sleep(1)

        return result

    except KeyboardInterrupt:
        print("\nInterrupted. Shutting down...")
        stop_process(cli_process)
        return 130

    except (RuntimeError, OSError) as exc:
        print(f"Startup error: {exc}")
        return 1

    finally:
        if api_process is not None:
            print("Stopping accounting API started by this launcher...")
            stop_process(api_process)


if __name__ == "__main__":
    raise SystemExit(main())
