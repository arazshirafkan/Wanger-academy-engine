"""Measure a real server with a large project. Standard library only.

    python tests/performance/measure.py EMPTY_FOLDER [--upload-mb 300]

Starts its own server, fills one project, and prints response times, memory,
upload speed, and backup time as JSON. Numbers depend on the computer; compare
runs from the same one.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PORT = 8799
CLAIMS, SCENES = 500, 200


class Client:
    def __init__(self):
        self.cookie = ""

    def call(self, method, path, body=None, headers=None):
        link = http.client.HTTPConnection("127.0.0.1", PORT, timeout=300)
        values = {"Origin": f"http://127.0.0.1:{PORT}", "Cookie": self.cookie}
        if body is not None and not hasattr(body, "read"):
            body = json.dumps(body)
            values["Content-Type"] = "application/json"
        link.request(method, path, body=body, headers={**values, **(headers or {})})
        answer = link.getresponse()
        data = answer.read()
        if cookie := answer.getheader("Set-Cookie"):
            self.cookie = cookie.split(";")[0]
        link.close()
        if answer.status >= 400:
            raise SystemExit(f"{method} {path}: {answer.status} {data[:300]!r}")
        return json.loads(data) if data[:1] in (b"{", b"[") else data


def memory_mb(pid: int, name: str) -> float | None:
    try:
        text = Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return None  # Only Linux shows this without extra software.
    line = next(row for row in text.splitlines() if row.startswith(name))
    return round(int(line.split()[1]) / 1024, 1)


def timed(action, times=20):
    values = []
    for _ in range(times):
        started = time.perf_counter()
        action()
        values.append((time.perf_counter() - started) * 1000)
    values.sort()
    return {
        "median_ms": round(statistics.median(values), 1),
        "p95_ms": round(values[int(len(values) * 0.95) - 1], 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--upload-mb", type=int, default=300)
    options = parser.parse_args()
    options.folder.mkdir(parents=True, exist_ok=True)
    database = options.folder.resolve() / "w.db"
    command = [sys.executable, "-m", "wanger_academy_engine", "--database"]
    started = time.perf_counter()
    with open(options.folder / "server.log", "wb") as log:
        server = subprocess.Popen(
            [*command, str(database), "web", "--port", str(PORT)],
            stdout=log,
            stderr=log,
            env={**os.environ, "WANGER_MAX_UPLOAD_MB": str(options.upload_mb + 10)},
        )
    report: dict = {"claims": CLAIMS, "upload_mb": options.upload_mb}
    try:
        client = Client()
        while True:
            try:
                client.call("GET", "/api/health")
                break
            except OSError:
                if time.perf_counter() - started > 60:
                    raise SystemExit("the server did not start") from None
                time.sleep(0.05)
        report["start_seconds"] = round(time.perf_counter() - started, 2)
        client.call(
            "POST",
            "/api/auth/bootstrap",
            {"email": "owner@example.org", "password": "a-long-password-1"},
        )
        project = client.call("POST", "/api/projects", {"title": "Large"})["id"]
        base = f"/api/projects/{project}"
        started = time.perf_counter()
        with ThreadPoolExecutor(8) as pool:
            list(
                pool.map(
                    lambda n: client.call(
                        "POST",
                        f"{base}/research/claims",
                        {"statement": f"Statement number {n} about bridges"},
                    ),
                    range(CLAIMS),
                )
            )
        report["writes_per_second_8_people"] = round(
            CLAIMS / (time.perf_counter() - started), 1
        )
        document = {
            "tracks": [
                {
                    "id": "t",
                    "kind": "text",
                    "name": "Titles",
                    "clips": [
                        {
                            "id": f"c{n}",
                            "text": f"Title {n}",
                            "style": "title",
                            "start_ms": n * 3000,
                            "duration_ms": 2500,
                        }
                        for n in range(SCENES)
                    ],
                }
            ]
        }
        edit = client.call(
            "POST",
            f"{base}/timelines",
            {"title": "Long edit", "format": "landscape_fhd", "language": "en"},
        )
        item = client.call("GET", f"{base}/timelines/{edit['id']}")
        item["document"]["tracks"] = document["tracks"]
        for number in range(30):
            item["document"]["tracks"][0]["clips"][0]["text"] = f"Version {number}"
            item["version"] = client.call(
                "PUT",
                f"{base}/timelines/{edit['id']}",
                {
                    "expected_version": item["version"],
                    "document": item["document"],
                    "title": "Long edit",
                },
            )["version"]
        report["pages"] = {
            name: timed(lambda path=path: client.call("GET", path))
            for name, path in {
                "projects": "/api/projects",
                "research": f"{base}/research",
                "workspace": f"{base}/workspace",
                "media": f"{base}/media",
                "timeline_200_clips": f"{base}/timelines/{edit['id']}",
            }.items()
        }
        report["memory_mb_after_pages"] = memory_mb(server.pid, "VmRSS")
        source = options.folder / "upload.bin"
        block = os.urandom(1024 * 1024)
        with source.open("wb") as stream:
            for _ in range(options.upload_mb):
                stream.write(block)
        started = time.perf_counter()
        with source.open("rb") as stream:
            client.call(
                "PUT",
                f"/api/files/{project}/large.bin",
                stream,
                {"Content-Length": str(source.stat().st_size)},
            )
        report["upload_seconds"] = round(time.perf_counter() - started, 2)
        report["memory_mb_peak"] = memory_mb(server.pid, "VmHWM")
        started = time.perf_counter()
        subprocess.run(
            [*command, str(database), "infra", "backup-full"]
            + [str(options.folder / "backup.zip")],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        report["backup_seconds"] = round(time.perf_counter() - started, 2)
        report["database_mb"] = round(
            sum(
                item.stat().st_size
                for item in options.folder.glob("w.db*")
                if item.is_file()
            )
            / 1024**2,
            1,
        )
    finally:
        server.terminate()
        server.wait(timeout=20)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
