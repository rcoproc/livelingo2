"""Live Captions window policy: no minimize, no kill-restart loop."""

from __future__ import annotations

from livelingo.livecaptions import (
    caption_window_action,
    rect_needs_onscreen_fix,
    relaunch_decision,
    should_enqueue_caption,
)


def test_minimize_sentinel_is_repaired():
    # SW_MINIMIZE parks the HWND near (-32000, 0). That spot must be fixed.
    assert rect_needs_onscreen_fix(-32000, 0, 600, 200) is True


def test_offscreen_park_is_not_treated_as_broken():
    # Intentional park (-2400, 80). The minimize-repair path must not treat
    # it as the (-32000, 0) sentinel.
    assert rect_needs_onscreen_fix(-2400, 80, 640, 180) is False


def test_parked_window_comes_back_when_not_hiding():
    # Windows stops drawing captions at the old park. Bring that spot back
    # unless the user asked to hide. A left monitor around -1920 stays put.
    assert caption_window_action(-2400, 80, 640, 180, hide=False) == "restore"
    assert caption_window_action(-2400, 80, 640, 180, hide=True) == "park"
    assert caption_window_action(-1920, 100, 640, 180, hide=False) == "keep"
    assert caption_window_action(-2560, 0, 2560, 1440, hide=False) == "keep"
    assert caption_window_action(800, 600, 600, 200, hide=False) == "keep"
    assert caption_window_action(-32000, 0, 600, 200, hide=False) == "restore"


def test_tiny_window_is_repaired():
    assert rect_needs_onscreen_fix(100, 100, 40, 40) is True


def test_normal_window_stays():
    assert rect_needs_onscreen_fix(800, 600, 600, 200) is False


def test_running_process_is_never_relaunched():
    assert (
        relaunch_decision(
            window_ok=False,
            process_running=True,
            elapsed_s=100.0,
        )
        == "reattach"
    )


def test_dead_process_waits_out_the_backoff():
    assert (
        relaunch_decision(
            window_ok=False,
            process_running=False,
            elapsed_s=0.2,
        )
        == "wait"
    )


def test_dead_process_relaunches_after_backoff():
    assert (
        relaunch_decision(
            window_ok=False,
            process_running=False,
            elapsed_s=5.0,
        )
        == "relaunch"
    )


def test_same_caption_is_not_sent_again():
    assert (
        should_enqueue_caption(
            new_norm="thanks for watching",
            last_norm="thanks for watching",
            since_last_s=10.0,
            min_interval_s=1.2,
        )
        is False
    )


def test_new_caption_waits_for_interval():
    assert (
        should_enqueue_caption(
            new_norm="the next sentence is different",
            last_norm="thanks for watching",
            since_last_s=0.2,
            min_interval_s=1.2,
        )
        is False
    )


def test_new_caption_sends_after_interval():
    assert (
        should_enqueue_caption(
            new_norm="the next sentence is different",
            last_norm="thanks for watching",
            since_last_s=1.3,
            min_interval_s=1.2,
        )
        is True
    )


def test_rate_limit_blocks_even_a_new_caption():
    assert (
        should_enqueue_caption(
            new_norm="brand new line",
            last_norm="",
            since_last_s=100.0,
            min_interval_s=1.2,
            blocked=True,
        )
        is False
    )


def test_visible_window_is_left_alone():
    assert (
        relaunch_decision(
            window_ok=True,
            process_running=False,
            elapsed_s=100.0,
        )
        == "ok"
    )
