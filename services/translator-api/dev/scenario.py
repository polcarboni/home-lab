#!/usr/bin/env python3
"""Play through what several visitors do and check each answer.

    dev/scenario.py           pauses 3 s between steps (watch it in dev/watch.py)
    dev/scenario.py --fast    pauses 0.5 s

Needs dev/serve.sh running, idle, with the fake taking >= 30 s (the default).
Everything the scenario creates is deleted at the end.
"""

import sys
import time

from devclient import call

PAUSE = 0.5 if "--fast" in sys.argv else 3.0
COLOR = sys.stdout.isatty()
results: list[bool] = []
created: list[str] = []  # every job id, deleted at the end


def paint(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if COLOR else text


def step(title: str) -> None:
    time.sleep(PAUSE)
    print("\n" + paint(f"▶ {title}", "1"))


def check(what: str, ok: bool, got: object = "") -> None:
    results.append(ok)
    mark = paint("OK  ", "32") if ok else paint("FAIL", "31")
    print(f"  {mark} {what}" + ("" if ok else f"   (got: {got})"))


def ask(visitor: str, video: str = "dQw4w9WgXcQ") -> tuple[int, dict]:
    code, body = call("POST", "/v1/jobs", {"video_id": video, "target": "de", "client": visitor})
    if "id" in body:
        created.append(body["id"])
    print(f"  {visitor} asks → HTTP {code} {body}")
    return code, body


def status_of(job_id: str) -> dict:
    return call("GET", f"/v1/jobs/{job_id}")[1]


def waiting_clients() -> list[str]:
    return [w["client"] for w in call("GET", "/v1/status")[1]["waiting"]]


def running_client() -> str | None:
    r = call("GET", "/v1/status")[1]["running"]
    return r["client"] if r else None


def main() -> int:
    try:
        code, s = call("GET", "/v1/status")
    except ConnectionError:
        print("server not reachable: start dev/serve.sh first")
        return 1
    if code != 200:
        print(f"HTTP {code}: restart dev/serve.sh (new key)")
        return 1
    if s["running"] or s["waiting"]:
        print("server is busy: wait until it is idle (dev/watch.py) or restart dev/serve.sh")
        return 1
    max_waiting = s["max_waiting"]

    step("1. anna asks for a translation: it starts at once")
    code, a = ask("anna")
    check("accepted (202)", code == 202, code)
    time.sleep(0.5)
    check("anna's job is running", status_of(a["id"])["status"] == "running", status_of(a["id"]))

    step("2. anna asks again while hers is running: refused, hers keeps running")
    code, body = ask("anna", "aaaaaaaaaaa")
    check("refused (409 already running)", code == 409, code)
    check("anna's first job still running", status_of(a["id"])["status"] == "running")

    step("3. bruno and carla ask: they wait in line")
    code, b1 = ask("bruno")
    check("bruno accepted, position 1", code == 202 and status_of(b1["id"]).get("position") == 1)
    code, c = ask("carla")
    check("carla accepted, position 2", code == 202 and status_of(c["id"]).get("position") == 2)

    step("4. bruno changes his mind (another video): replaced, he keeps his place")
    code, b2 = ask("bruno", "bbbbbbbbbbb")
    check("new request accepted (202)", code == 202, code)
    check("bruno's old job cancelled", status_of(b1["id"])["status"] == "cancelled", status_of(b1["id"]))
    check("line is still bruno, carla", waiting_clients() == ["bruno", "carla"], waiting_clients())

    step("5. carla leaves the page (cancel): she leaves the line")
    code, body = call("DELETE", f"/v1/jobs/{c['id']}")
    print(f"  carla cancels → HTTP {code} {body}")
    check("carla's job cancelled", body.get("status") == "cancelled", body)
    check("only bruno waits", waiting_clients() == ["bruno"], waiting_clients())

    step(f"6. many visitors at once: the line holds {max_waiting}, then 'busy'")
    accepted = 1  # bruno is waiting
    refused_at = None
    for i in range(1, max_waiting + 2):
        code, body = call("POST", "/v1/jobs", {"video_id": "dQw4w9WgXcQ", "target": "de", "client": f"v{i:02d}"})
        if code == 202:
            created.append(body["id"])
            accepted += 1
        elif code == 429:
            refused_at = f"v{i:02d}"
            break
    print(f"  {accepted} waiting, then {refused_at} got 429 busy")
    check(f"line full at {max_waiting}", accepted == max_waiting, accepted)
    check("next visitor refused (429)", refused_at is not None)
    step("   ...the extra visitors leave again")
    for job_id in created[-(max_waiting - 1):]:
        call("DELETE", f"/v1/jobs/{job_id}")
    check("only bruno waits", waiting_clients() == ["bruno"], waiting_clients())

    step("7. anna leaves while hers is running: translator stopped, bruno starts")
    code, body = call("DELETE", f"/v1/jobs/{a['id']}")
    print(f"  anna cancels → HTTP {code} {body}")
    check("anna's job cancelled", body.get("status") == "cancelled", body)
    time.sleep(1)
    check("bruno is running now", running_client() == "bruno", running_client())

    step("8. clean up: cancel bruno, delete every job")
    for job_id in created:
        call("DELETE", f"/v1/jobs/{job_id}")  # running/queued → cancelled
        call("DELETE", f"/v1/jobs/{job_id}")  # finished → deleted
    time.sleep(1)
    check("server idle again", running_client() is None and waiting_clients() == [])

    passed = sum(results)
    print("\n" + paint(f"{passed} of {len(results)} checks OK", "32" if passed == len(results) else "31"))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
