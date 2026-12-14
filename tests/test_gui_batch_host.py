"""BatchThread pure-path coverage: submit/cancel/run without starting a real QThread."""

from __future__ import annotations

from core.tasks import Task, TaskKind


def test_batch_thread_submit_stores_batch_and_calls_start(qapp, monkeypatch):
    from gui.batch_host import BatchThread

    thread = BatchThread()
    monkeypatch.setattr(thread, "isRunning", lambda: False)
    started = []
    monkeypatch.setattr(thread, "start", lambda: started.append(True))

    task = Task(sources=[], kind=TaskKind.IMAGE_CONVERT)
    thread.submit([task])

    assert started == [True]
    assert thread._batch == [task]


def test_batch_thread_submit_is_noop_while_running(qapp, monkeypatch):
    from gui.batch_host import BatchThread

    thread = BatchThread()
    seed = Task(sources=[], kind=TaskKind.GIF_SPLIT)
    thread._batch = [seed]
    monkeypatch.setattr(thread, "isRunning", lambda: True)
    started = []
    monkeypatch.setattr(thread, "start", lambda: started.append(True))

    thread.cancel()
    thread.submit([Task(sources=[], kind=TaskKind.IMAGE_CONVERT)])

    assert thread.runner.cancel_event.is_set()
    assert started == []
    assert thread._batch == [seed]


def test_batch_thread_cancel_forwards_to_runner(qapp, monkeypatch):
    from gui.batch_host import BatchThread

    thread = BatchThread()
    calls = []
    monkeypatch.setattr(thread.runner, "request_cancel", lambda: calls.append(1))
    thread.cancel()
    assert calls == [1]


def test_batch_thread_run_calls_run_batch_and_clears(qapp, monkeypatch):
    from gui.batch_host import BatchThread

    thread = BatchThread()
    batches = []
    monkeypatch.setattr(thread.runner, "run_batch", lambda b: batches.append(list(b)))

    task = Task(sources=[], kind=TaskKind.UNPACK_PKG)
    thread._batch = [task]
    thread.run()

    assert batches == [[task]]
    assert thread._batch == []


def test_cancel_after_submit_before_run_preserves_files_and_allows_next_batch(
    qapp, tmp_path, png_64, monkeypatch
):
    from PIL import Image

    from gui.batch_host import BatchThread

    thread = BatchThread()
    # Hold the worker at the scheduling boundary without relying on a timing delay.
    monkeypatch.setattr(thread, "start", lambda: None)
    messages = []
    thread.status_text.connect(messages.append)
    original = png_64.read_bytes()
    output = tmp_path / "new.png"

    def resize(target):
        return Task(
            sources=[png_64],
            kind=TaskKind.IMAGE_CONVERT,
            params={"max_width": 32},
            outputs=[target],
        )

    queued = [resize(png_64), resize(output)]
    thread.submit(queued)
    thread.cancel()
    thread.run()

    assert png_64.read_bytes() == original
    assert not output.exists()
    assert [task.status for task in queued] == ["cancelled", "cancelled"]
    assert messages == ["已取消"]

    following = resize(output)
    thread.submit([following])
    thread.run()
    assert following.status == "done"
    with Image.open(output) as image:
        assert image.size == (32, 24)


def test_cancel_after_last_image_write_keeps_result_but_skips_next_job(
    qapp, tmp_path, png_64, monkeypatch
):
    from gui.batch_host import BatchThread

    thread = BatchThread()
    monkeypatch.setattr(thread, "start", lambda: None)
    messages = []
    thread.status_text.connect(messages.append)

    def cancel_after_first(pct):
        if pct == 50:
            thread.cancel()

    thread.runner.progress_pct.connect(cancel_after_first)
    first = Task(
        sources=[png_64],
        kind=TaskKind.IMAGE_EDIT,
        params={"op": "crop", "box": (0, 0, 30, 20)},
        outputs=[tmp_path / "crop.png"],
    )
    second = Task(sources=[png_64], kind=TaskKind.IMAGE_CONVERT, outputs=[tmp_path / "second.png"])
    thread.submit([first, second])
    thread.run()

    assert first.outputs[0].is_file() and first.status == "done"
    assert not second.outputs[0].exists() and second.status == "cancelled"
    assert messages[-1] == "完成：成功 1，失败 0，已取消 1"
