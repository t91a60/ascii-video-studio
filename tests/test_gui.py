"""GUI logic, off-screen (QT_QPA_PLATFORM=offscreen): queue, probing, live preview, export, cancel, overwrite
protection, presets, drag & drop and saved window state."""

import glob
import os
import subprocess
import sys
import tempfile
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPointF, QSettings, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import ascii_video as av  # noqa: E402
from asciigui.app import make_app  # noqa: E402
from asciigui.models import QueueModel, Status, expand_paths, output_path, unique_path  # noqa: E402

FAST = {"columns": 48, "font_size": 6, "fps": 20}


@pytest.fixture(scope="module")
def app():
    return make_app(["test"])


def wait_until(app, cond, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    raise AssertionError("condition not reached in time")


def new_window(cfg):
    from asciigui.main_window import MainWindow

    return MainWindow(str(cfg), settings=QSettings(str(cfg / "gui.ini"), QSettings.Format.IniFormat))


@pytest.fixture
def window(app, tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    w = new_window(cfg)
    w.defaults = av.Settings(**FAST)
    w.panel.set_settings(w.defaults)
    w.resize(1280, 800)
    w.show()
    w.confirm = lambda *_a: True  # no modal dialogs in tests
    w.errors = []
    w.error = lambda title, text, details=None: w.errors.append((title, text, details))
    w.warn = w.error
    yield w
    w.close()
    app.processEvents()


@pytest.fixture
def clip(tmp_path):
    return av.synthetic_gif(str(tmp_path / "clip.gif"), frames=12, delay_ms=50)


def add_ready(app, window, path):
    (item,) = window.add_paths([path])
    wait_until(app, lambda: item.status == Status.READY)
    return item


# ----------------------------------------------------------------------------- model helpers
def test_queue_model_dedupes_and_removes(app, clip):
    m = QueueModel()
    a = m.add(clip, av.Settings())
    assert m.add(clip, av.Settings()) is None  # already queued
    assert m.rowCount() == 1 and m.data(m.index(0)) == "clip.gif"
    m.update(a.id, status=Status.DONE)
    assert m.counts()[Status.DONE] == 1
    assert m.remove([a.id, 12345]) == [a] and m.rowCount() == 0


def test_expand_paths_and_names(tmp_path, clip):
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / "b.MP4").write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    found = expand_paths([str(tmp_path)])
    assert [os.path.basename(p) for p in found] == ["b.MP4", "clip.gif"]
    assert output_path(clip, None, ".gif") == str(tmp_path / "clip_ascii.gif")
    assert output_path(clip, "/out", ".mp4") == os.path.join("/out", "clip_ascii.mp4")
    (tmp_path / "clip_ascii.gif").write_bytes(b"x")
    first = unique_path(str(tmp_path / "clip_ascii.gif"))
    assert first == str(tmp_path / "clip_ascii (2).gif")
    assert unique_path(str(tmp_path / "clip_ascii.gif"), {os.path.normcase(first)}).endswith("(3).gif")


# ----------------------------------------------------------------------------- window
def test_empty_state(window):
    assert window.stack.currentIndex() == 0 and not window.queue_panel.isVisible()
    assert not window.btn_export.isEnabled()


def test_add_probe_and_preview(app, window, clip):
    item = add_ready(app, window, clip)
    assert window.stack.currentIndex() == 1 and window.current is item
    assert item.media.width == 160 and item.seconds == pytest.approx(0.6) and item.thumb is not None
    wait_until(app, lambda: window.preview_done and len(window.frames) == 12)
    wait_until(app, lambda: window.estimate is not None)
    assert set(window.estimate) == {"gif", "mp4", "png"}
    a, o = window.frames[0]
    plan = window.preview_plan
    assert (a.width(), a.height()) == (plan.width, plan.height) and o is not None
    assert "12</b> frames" in window.estimate_label.text()


def test_unsupported_file_is_marked(app, window, tmp_path):
    bad = tmp_path / "fake.mp4"
    bad.write_bytes(b"not a video at all" * 10)
    (item,) = window.add_paths([str(bad)])
    wait_until(app, lambda: item.status == Status.INVALID)
    assert "unsupported" in item.message
    assert window.canvas.message


def test_settings_change_rerenders_debounced(app, window, clip):
    add_ready(app, window, clip)
    wait_until(app, lambda: window.preview_done)
    gen = window.generation
    first = window.frames[0][0]
    window.panel.gamma.setValue(1.8, emit=True)
    window.panel.gamma.setValue(2.0, emit=True)  # two edits inside the debounce window -> one render
    assert window.generation == gen
    wait_until(app, lambda: window.generation == gen + 1 and window.preview_done)
    assert window.current.settings.gamma == 2.0
    assert window.frames[0][0] != first


def test_new_preview_cancels_the_running_one(app, window, clip):
    add_ready(app, window, clip)
    task = window.preview_task
    window.start_preview()
    assert task is None or task.cancelled()


def test_export_writes_files_and_matches_cli(app, window, clip, tmp_path):
    item = add_ready(app, window, clip)
    for k, b in window.format_btns.items():
        b.setChecked(k in ("gif", "png"))
    assert window.export_items([item]) == 1
    wait_until(app, lambda: item.status == Status.DONE, 60)
    gif, png = str(tmp_path / "clip_ascii.gif"), str(tmp_path / "clip_ascii.png")
    assert item.outputs == [gif, png]
    cli = str(tmp_path / "cli.gif")
    a = av.parse_args([clip, "--out", cli, "--columns", "48", "--font-size", "6", "--fps", "20"])
    av.convert(clip, a, log=lambda _m: None)
    with open(gif, "rb") as f1, open(cli, "rb") as f2:
        assert f1.read() == f2.read()  # the GUI exports exactly what the CLI writes


def test_existing_outputs_are_never_overwritten_silently(app, window, clip, tmp_path):
    item = add_ready(app, window, clip)
    target = tmp_path / "clip_ascii.gif"
    target.write_bytes(b"precious")
    window._ask_overwrite = lambda existing: "cancel"
    assert window.export_items([item]) == 0
    assert target.read_bytes() == b"precious"
    window._ask_overwrite = lambda existing: "keep"
    assert window.export_items([item]) == 1
    wait_until(app, lambda: item.status == Status.DONE, 60)
    assert target.read_bytes() == b"precious"
    assert item.outputs == [str(tmp_path / "clip_ascii (2).gif")]
    window._ask_overwrite = lambda existing: "replace"
    assert window.export_items([item]) == 1
    wait_until(app, lambda: item.status == Status.DONE, 60)
    assert target.read_bytes() != b"precious"


def test_cancel_running_export_leaves_no_files(app, window, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    long_clip = av.synthetic_gif(str(tmp_path / "long.gif"), frames=120, delay_ms=40)
    window.defaults = av.Settings(columns=200, font_size=8, fps=25)
    item = add_ready(app, window, long_clip)
    window._set_dest(str(out))
    for k, b in window.format_btns.items():
        b.setChecked(k in ("gif", "mp4"))
    window.export_items([item])
    wait_until(app, lambda: item.status == Status.EXPORTING and item.progress > 0, 60)
    window.cancel_selected()
    wait_until(app, lambda: item.status == Status.CANCELLED, 60)
    assert os.listdir(out) == []
    window.retry_selected()  # retry after a cancel works and produces both files
    wait_until(app, lambda: item.status == Status.DONE, 120)
    assert sorted(os.listdir(out)) == ["long_ascii.gif", "long_ascii.mp4"]


def test_cancel_queued_export(app, window, tmp_path):
    clips = [av.synthetic_gif(str(tmp_path / f"c{k}.gif"), frames=60) for k in range(3)]
    window.defaults = av.Settings(columns=160, font_size=8, fps=25)
    items = [add_ready(app, window, c) for c in clips]
    window.export_items(items)
    wait_until(app, lambda: items[0].status == Status.EXPORTING)
    assert items[2].status == Status.QUEUED
    window._cancel_export(items[2])
    assert items[2].status == Status.CANCELLED  # taken out of the pool before it started
    wait_until(app, lambda: all(not it.status.busy for it in items), 120)
    assert items[0].status == items[1].status == Status.DONE
    assert not os.path.exists(tmp_path / "c2_ascii.gif")


def test_bad_item_is_reported_not_crashing(app, window, clip):
    item = add_ready(app, window, clip)
    item.settings = av.Settings(**FAST, start=50)  # past the end of the clip
    assert window.export_items([item]) == 0
    assert item.status == Status.FAILED and "past the end" in item.message
    assert window.errors


def test_preset_apply_save_and_custom(app, window, clip):
    add_ready(app, window, clip)
    window.apply_preset("Retro amber")
    assert window.current.settings.color == "amber"
    assert window.panel.current_preset() == "Retro amber"
    window.presets.put("Mine", window.panel.settings())
    window.panel.refresh_presets("Mine")
    assert window.panel.preset_box.findData("Mine") >= 0
    window.panel.gamma.setValue(2.5, emit=True)
    assert window.panel.current_preset() == ""  # edited -> custom


def test_panel_roundtrip(app, window):
    from asciigui.presets import BUILTIN, apply_preset

    for values in BUILTIN.values():
        s = apply_preset(av.Settings(start=1.5, max_seconds=7, font=None), values)
        window.panel.set_settings(s)
        assert window.panel.settings() == s
    s = av.Settings(color="#abcdef", charset="xyz", message="HI", intro=1.0, dither=True)
    window.panel.set_settings(s)
    assert window.panel.settings() == s


def test_invalid_custom_charset_does_not_reach_workers(app, window, clip):
    add_ready(app, window, clip)
    wait_until(app, lambda: window.preview_done)
    panel = window.panel
    panel.charset.setCurrentIndex(panel.charset.findData("custom"))
    panel.custom.setText("x")
    panel.custom.textEdited.emit("x")
    app.processEvents()
    assert window.current.settings.charset != "x"
    assert panel.custom.property("invalid") is True


def test_drop_files(app, window, clip):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(clip), QUrl("https://example.com/x.mp4")])
    ev = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)  # fmt: skip
    window.dropEvent(ev)
    assert [it.path for it in window.model.items] == [os.path.abspath(clip)]  # the URL is ignored


def test_state_is_remembered(app, tmp_path):
    cfg = tmp_path / "state"
    cfg.mkdir()
    w = new_window(cfg)
    w.panel.set_settings(av.Settings(columns=222, color="cyan"))
    w._settings_edited()
    w.format_btns["mp4"].setChecked(True)
    w.set_view_mode("wipe")
    w.close()
    w2 = new_window(cfg)
    assert w2.defaults.columns == 222 and w2.defaults.color == "cyan"
    assert w2._formats() == ["gif", "mp4"] and w2.canvas.mode == "wipe"
    w2.close()


def test_corrupt_saved_state_falls_back_to_defaults(app, tmp_path):
    cfg = tmp_path / "bad"
    cfg.mkdir()
    qs = QSettings(str(cfg / "gui.ini"), QSettings.Format.IniFormat)
    qs.setValue("settings", '{"columns": "lots"}')
    qs.setValue("sections", "{broken")
    qs.sync()
    w = new_window(cfg)
    assert w.defaults == av.Settings()
    w.close()


def test_gallery_renders_every_preset(app, window, clip):
    add_ready(app, window, clip)
    wait_until(app, lambda: window.preview_done)
    window.show_gallery(True)
    wait_until(app, lambda: all(c.image is not None for c in window.gallery.cards.values()), 60)
    assert set(window.gallery.cards) == set(window.presets.names())
    window._gallery_chosen("Blocks")
    assert window.current.settings.charset == "blocks" and window.view_stack.currentIndex() == 0


def test_remove_while_exporting(app, window, tmp_path):
    c = av.synthetic_gif(str(tmp_path / "r.gif"), frames=80)
    window.defaults = av.Settings(columns=200, font_size=8, fps=25)
    item = add_ready(app, window, c)
    window.export_items([item])
    wait_until(app, lambda: item.status == Status.EXPORTING)
    window.remove_selected()
    assert window.model.rowCount() == 0 and window.stack.currentIndex() == 0
    window.export_pool.waitForDone(60000)
    app.processEvents()
    assert not os.path.exists(tmp_path / "r_ascii.gif")


def test_selftest_entry_point():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    pattern = os.path.join(tempfile.gettempdir(), "ascii-gui-selftest-*")
    before = set(glob.glob(pattern))
    r = subprocess.run([sys.executable, os.path.join(root, "ascii_gui.py"), "--selftest"], env=env,
                       capture_output=True, text=True, timeout=180)  # fmt: skip
    assert r.returncode == 0, r.stderr[-2000:]
    assert "self-test OK" in r.stdout
    leftover = set(glob.glob(pattern)) - before
    assert not leftover, leftover


def test_no_modal_dialog_left_open(app):
    assert not [w for w in QApplication.topLevelWidgets() if w.isVisible() and w.isModal()]
