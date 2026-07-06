from recorder.models import get_enabled_actions


def playback_actions(actions, controller=None, sleep_func=None, after_action=None, should_stop=None):
    if controller is None:
        import pyautogui as controller

        controller.FAILSAFE = True
        controller.PAUSE = 0.0
    if sleep_func is None:
        from time import sleep as sleep_func
    if should_stop is None:
        should_stop = lambda: False

    for index, action in enumerate(get_enabled_actions(actions), start=1):
        if should_stop():
            break
        _play_action(action, controller=controller, sleep_func=sleep_func)
        if should_stop():
            break
        if after_action is not None:
            after_action(index, action)
        if should_stop():
            break


def _play_action(action, controller, sleep_func):
    action_type = action["type"]

    if action_type == "click":
        controller.click(action["x"], action["y"], button=action["button"])
        return
    if action_type == "right_click":
        controller.click(action["x"], action["y"], button="right")
        return
    if action_type == "double_click":
        controller.doubleClick(action["x"], action["y"], button=action["button"])
        return
    if action_type == "scroll":
        controller.moveTo(action["x"], action["y"])
        controller.scroll(action["dy"])
        return
    if action_type == "drag":
        controller.moveTo(action["start_x"], action["start_y"])
        controller.dragTo(action["end_x"], action["end_y"], button=action["button"])
        return
    if action_type == "type_text":
        controller.write(action["text"], interval=0.02)
        return
    if action_type == "hotkey":
        controller.hotkey(*action["keys"])
        return
    if action_type == "wait":
        sleep_func(action["seconds"])
