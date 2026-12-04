import json
import re
import select
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from tests.fixtures import http


ROOT = Path(__file__).resolve().parent


def load_score():
    return json.loads((ROOT / "samples" / "bridge_reply.json").read_text(encoding="utf-8"))


@contextmanager
def start_node(database):
    argv = [sys.executable, "-B", "-m", "floor.http", "serve", "--db", str(Path(database).resolve()), "--port", "0"]
    with subprocess.Popen(argv, cwd=ROOT, stdout=subprocess.PIPE, text=True, encoding="utf-8") as child:
        try:
            if not select.select([child.stdout], [], [], 5)[0]:
                raise RuntimeError("Reading service did not announce its port")
            line = child.stdout.readline().strip()
            address = re.search(r"127\.0\.0\.1:([0-9]+)$", line)
            if address is None:
                raise RuntimeError(f"Reading service did not start: {line!r}")
            yield int(address[1])
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


def request(port, path, body=None, *, drop_reply=False):
    response = http(port, path, body)
    if drop_reply:
        return None
    return response


def expect(port, path, body=None, *, status=200):
    actual, value = request(port, path, body)
    if actual != status:
        raise RuntimeError(f"{path} returned {actual}, expected {status}: {value}")
    return value


def smoke():
    score = load_score()
    edition = {key: score[key] for key in ("score", "version")}
    session = "bridge"
    question = {"session": session, "request": "q", "role": "host"}
    receipt_path = "/receipt?session=bridge&request=q"
    with tempfile.TemporaryDirectory(prefix="reading-reply-fixture-") as directory:
        main_db = Path(directory) / "main.sqlite3"
        guest_db = Path(directory) / "guest.sqlite3"
        with start_node(guest_db) as guest:
            with start_node(main_db) as main:
                expect(main, "/proof", score)
                expect(main, "/publish", edition)
                expect(main, "/open", {**edition, "session": session})
                request(main, "/next", question, drop_reply=True)
                first = expect(main, receipt_path)
                expect(guest, receipt_path, status=404)
            guest_proof = expect(guest, "/proof", score)
            if not guest_proof["passed"]:
                raise RuntimeError("Independent service failed to proof the sample")
            with start_node(main_db) as main:
                if expect(main, receipt_path) != first or expect(main, "/next", question) != first:
                    raise RuntimeError("The original question receipt changed after restart")
                expect(main, "/next", {**question, "request": "n"})
                finished = expect(main, "/next", {**question, "request": "end"})
                if finished["kind"] != "finished":
                    raise RuntimeError(f"Unexpected end of the sample: {finished}")
                volume = expect(main, "/close", {"session": session, "request": "close"})
                book_id = volume["book"]
                archived = expect(main, f"/book?book={book_id}")
    heard = [(item["seq"], item["text"]) for item in archived["entries"]]
    if heard != [(1, "请说说那座桥"), (2, "接回正文")]:
        raise RuntimeError(f"Unexpected ordinary playback: {heard}")
    print(json.dumps({"ordinary_book": heard, "question_receipt": first, "guest_proof": guest_proof["proof"]}, ensure_ascii=False))


if __name__ == "__main__":
    smoke()
