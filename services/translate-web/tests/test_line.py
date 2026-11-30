"""The line on its own (no HTTP): the per-visitor rules and the worker side."""

import pytest

from app.line import AlreadyRunning, Busy, Line

V = "jNQXAC9IVRw"


def test_one_visitor_replace_keeps_place():
    line = Line()
    a1 = line.add("anna", V, "de")
    line.add("bruno", V, "de")
    a2 = line.add("anna", V, "it")  # anna changes her mind
    assert line.view(a1.id, "anna")["status"] == "cancelled"
    assert line.view(a2.id, "anna")["position"] == 1  # still ahead of bruno


def test_running_blocks_a_new_request():
    line = Line()
    a = line.add("anna", V, "de")
    assert line.take_next(0).id == a.id
    with pytest.raises(AlreadyRunning):
        line.add("anna", V, "de")
    assert line.view(a.id, "anna")["status"] == "running"


def test_full_line_is_busy_but_replacing_is_allowed():
    line = Line(max_waiting=2)
    line.add("anna", V, "de")
    line.add("bruno", V, "de")
    with pytest.raises(Busy):
        line.add("carla", V, "de")
    line.add("anna", V, "it")  # replaces her own place: no Busy


def test_worker_takes_in_order_and_finishes():
    line = Line()
    a = line.add("anna", V, "de")
    b = line.add("bruno", V, "de")
    assert line.take_next(0).id == a.id
    assert line.view(b.id, "bruno")["position"] == 1
    line.finish(a.id, "done")
    view = line.view(a.id, "anna")
    assert view["status"] == "done" and view["files"] == [] and view["expires_in"] > 0
    assert line.take_next(0).id == b.id


def test_take_next_waits_then_gives_up():
    assert Line().take_next(timeout=0.1) is None


def test_cancel_queued_frees_the_place():
    line = Line(max_waiting=1)
    a = line.add("anna", V, "de")
    assert line.cancel(a.id, "anna") == "cancelled"
    line.add("bruno", V, "de")  # place free again
    assert line.take_next(0).visitor == "bruno"


def test_cancel_running_asks_the_worker_to_stop():
    line = Line()
    a = line.add("anna", V, "de")
    job = line.take_next(0)
    assert line.cancel(a.id, "anna") == "cancelled"
    assert job.cancel_requested
    line.finish(a.id, "done")  # the worker reports late
    assert line.view(a.id, "anna")["status"] == "cancelled"  # stays cancelled


def test_failed_shows_error_code():
    line = Line()
    a = line.add("anna", V, "de")
    line.take_next(0)
    line.finish(a.id, "failed", "not_available")
    assert line.view(a.id, "anna") == {"id": a.id, "status": "failed", "error": "not_available"}


def test_others_see_nothing():
    line = Line()
    a = line.add("anna", V, "de")
    assert line.view(a.id, "bruno") is None
    assert line.cancel(a.id, "bruno") is None
    assert line.view(a.id, "anna")["status"] == "queued"  # untouched


def test_new_request_deletes_previous_result():
    forgotten = []
    line = Line(on_forget=forgotten.append)
    a = line.add("anna", V, "de")
    line.take_next(0)
    line.finish(a.id, "done", files=["video.mp4"])
    line.add("anna", V, "it")
    assert forgotten == [a.id] and line.view(a.id, "anna") is None


def test_results_expire():
    import time
    forgotten = []
    line = Line(keep=0.05, on_forget=forgotten.append)
    a = line.add("anna", V, "de")
    line.take_next(0)
    line.finish(a.id, "done", files=["video.mp4"])
    time.sleep(0.1)
    line.expire()
    assert forgotten == [a.id]


def test_delete_finished_result():
    forgotten = []
    line = Line(on_forget=forgotten.append)
    a = line.add("anna", V, "de")
    line.take_next(0)
    line.finish(a.id, "done", files=["video.mp4"])
    assert line.cancel(a.id, "bruno") is None  # not hers
    assert line.cancel(a.id, "anna") == "deleted" and forgotten == [a.id]


def test_late_files_of_cancelled_job_are_deleted():
    forgotten = []
    line = Line(on_forget=forgotten.append)
    a = line.add("anna", V, "de")
    line.take_next(0)
    line.cancel(a.id, "anna")
    line.finish(a.id, "done", files=["video.mp4"])  # the download finished anyway
    assert forgotten == [a.id]
