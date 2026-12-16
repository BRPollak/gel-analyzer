"""Temporary WebView2 inspection policy must leave machine settings intact."""

from copy import deepcopy
import ctypes
from pathlib import Path
import threading
from unittest.mock import Mock

import pytest
from PIL import Image

from scripts import smoke_windows


POLICY = r"SOFTWARE\Policies\Microsoft\Edge\WebView2"
ARGUMENTS = POLICY + r"\AdditionalBrowserArguments"
PROFILE = POLICY + r"\UserDataFolder"
APPLICATION = "Gel Analyzer.exe"


def test_webview_page_uses_existing_page_without_waiting():
    page = object()
    context = Mock(pages=[page])
    assert smoke_windows.webview_page(Mock(contexts=[context])) is page
    context.wait_for_event.assert_not_called()


def test_webview_page_waits_when_inspection_starts_before_first_page():
    context = Mock(pages=[])
    assert smoke_windows.webview_page(Mock(contexts=[context])) is context.wait_for_event.return_value
    context.wait_for_event.assert_called_once_with("page", timeout=60_000)


class RegistryKey:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def Close(self):
        pass


class FakeRegistry:
    HKEY_LOCAL_MACHINE = object()
    KEY_READ = 0x20019
    KEY_WRITE = 0x20006
    KEY_WOW64_64KEY = 0x100
    REG_SZ = 1
    REG_EXPAND_SZ = 2

    def __init__(self):
        parts = POLICY.split("\\")
        self.keys = {"\\".join(parts[:end]): {} for end in range(1, len(parts) + 1)}
        self.fail_next_set = None

    def OpenKey(self, root, path, reserved=0, access=0):
        assert root is self.HKEY_LOCAL_MACHINE
        assert access & self.KEY_WOW64_64KEY
        if path not in self.keys:
            raise FileNotFoundError(path)
        return RegistryKey(path)

    def CreateKeyEx(self, root, path, reserved=0, access=0):
        assert root is self.HKEY_LOCAL_MACHINE
        assert access & self.KEY_WOW64_64KEY
        self.keys.setdefault(path, {})
        return RegistryKey(path)

    def QueryValueEx(self, key, name):
        try:
            return self.keys[key.path][name]
        except KeyError:
            raise FileNotFoundError(name) from None

    def SetValueEx(self, key, name, reserved, value_type, value):
        if self.fail_next_set == key.path:
            self.fail_next_set = None
            raise PermissionError("Simulated policy write failure")
        self.keys[key.path][name] = (value, value_type)

    def DeleteValue(self, key, name):
        try:
            del self.keys[key.path][name]
        except KeyError:
            raise FileNotFoundError(name) from None

    def QueryInfoKey(self, key):
        prefix = key.path + "\\"
        children = {path[len(prefix):].split("\\")[0] for path in self.keys
                    if path.startswith(prefix)}
        return len(children), len(self.keys[key.path]), 0

    def DeleteKeyEx(self, root, path, access, reserved=0):
        assert root is self.HKEY_LOCAL_MACHINE
        assert access == self.KEY_WOW64_64KEY
        if any(candidate.startswith(path + "\\") for candidate in self.keys):
            raise OSError("Registry key has children")
        del self.keys[path]


def test_temporary_policy_restores_existing_values_and_types():
    registry = FakeRegistry()
    registry.keys[ARGUMENTS] = {
        APPLICATION: ("--existing-argument", registry.REG_EXPAND_SZ),
        "Other App.exe": ("--other-argument", registry.REG_SZ),
    }
    registry.keys[PROFILE] = {APPLICATION: ("%LOCALAPPDATA%\\Existing", registry.REG_EXPAND_SZ)}
    before = deepcopy(registry.keys)
    profile = Path("temporary-profile")

    with smoke_windows.temporary_webview2_policy(registry, APPLICATION, 49152, profile):
        assert registry.keys[ARGUMENTS][APPLICATION] == ("--remote-debugging-port=49152", registry.REG_SZ)
        assert registry.keys[PROFILE][APPLICATION] == (str(profile), registry.REG_SZ)
        assert registry.keys[ARGUMENTS]["Other App.exe"] == before[ARGUMENTS]["Other App.exe"]

    assert registry.keys == before


def test_temporary_policy_rolls_back_when_smoke_body_fails():
    registry = FakeRegistry()
    registry.keys[ARGUMENTS] = {APPLICATION: ("--existing-argument", registry.REG_SZ)}
    before = deepcopy(registry.keys)

    with pytest.raises(RuntimeError, match="Native smoke failed"):
        with smoke_windows.temporary_webview2_policy(registry, APPLICATION, 49152, Path("profile")):
            raise RuntimeError("Native smoke failed")

    assert registry.keys == before


def test_temporary_policy_rolls_back_partial_setup_failure():
    registry = FakeRegistry()
    registry.keys[ARGUMENTS] = {APPLICATION: ("--existing-argument", registry.REG_EXPAND_SZ)}
    registry.fail_next_set = PROFILE
    before = deepcopy(registry.keys)

    with pytest.raises(PermissionError, match="Simulated policy write failure"):
        with smoke_windows.temporary_webview2_policy(registry, APPLICATION, 49152, Path("profile")):
            pytest.fail("A failed policy setup must not launch the smoke test")

    assert registry.keys == before


def test_temporary_policy_removes_created_empty_keys():
    registry = FakeRegistry()
    before = deepcopy(registry.keys)

    with smoke_windows.temporary_webview2_policy(registry, APPLICATION, 49152, Path("profile")):
        assert ARGUMENTS in registry.keys
        assert PROFILE in registry.keys

    assert registry.keys == before


def test_temporary_policy_removes_new_empty_parent_hierarchy():
    registry = FakeRegistry()
    registry.keys = {"SOFTWARE": {}}
    before = deepcopy(registry.keys)

    with smoke_windows.temporary_webview2_policy(registry, APPLICATION, 49152, Path("profile")):
        assert ARGUMENTS in registry.keys
        assert PROFILE in registry.keys

    assert registry.keys == before


def test_temporary_policy_keeps_preexisting_empty_keys():
    registry = FakeRegistry()
    registry.keys[ARGUMENTS] = {}
    registry.keys[PROFILE] = {}
    before = deepcopy(registry.keys)

    with smoke_windows.temporary_webview2_policy(registry, APPLICATION, 49152, Path("profile")):
        pass

    assert registry.keys == before


def test_temporary_policy_preserves_unrelated_values_added_during_smoke():
    registry = FakeRegistry()
    before = deepcopy(registry.keys)

    with smoke_windows.temporary_webview2_policy(registry, APPLICATION, 49152, Path("profile")):
        registry.keys[ARGUMENTS]["Other App.exe"] = ("--other-argument", registry.REG_SZ)

    assert registry.keys == {
        **before,
        ARGUMENTS: {"Other App.exe": ("--other-argument", registry.REG_SZ)},
    }


def test_native_filename_field_ignores_search_and_address_inputs():
    controls = [
        {"handle": 1, "parent": 0, "id": 1001, "class": "Edit", "visible": True},
        {"handle": 2, "parent": 0, "id": 0x47C, "class": "ComboBoxEx32", "visible": True},
        {"handle": 3, "parent": 2, "id": 1001, "class": "ComboBox", "visible": True},
        {"handle": 4, "parent": 3, "id": 1001, "class": "Edit", "visible": True},
    ]
    assert smoke_windows.filename_edit(controls) == 4
    assert smoke_windows.filename_edit(controls[:1]) is None
    controls[3]["visible"] = False
    assert smoke_windows.filename_edit(controls) is None


def test_native_filename_field_supports_classic_dialog_and_broken_parent_cycles():
    controls = [{"handle": 1, "parent": 1, "id": 1001, "class": "Edit", "visible": True}]
    assert smoke_windows.filename_edit(controls) is None
    controls.append({"handle": 2, "parent": 0, "id": 0x480, "class": "Edit", "visible": True})
    assert smoke_windows.filename_edit(controls) == 2


def test_native_filename_field_supports_observed_windows_2025_save_dialog():
    # Shape captured from run 43977095967: modern Save As leaves the filename
    # ComboBox ID at zero, unlike the Open dialog's documented cmb13 ID.
    controls = [
        {"handle": 10, "parent": 0, "id": 0, "class": "DUIViewWndClassName", "visible": True},
        {"handle": 11, "parent": 10, "id": 0, "class": "DirectUIHWND", "visible": True},
        {"handle": 12, "parent": 11, "id": 0, "class": "FloatNotifySink", "visible": True},
        {"handle": 13, "parent": 12, "id": 0, "class": "ComboBox", "visible": True},
        {"handle": 14, "parent": 13, "id": 1001, "class": "Edit", "visible": True},
        {"handle": 20, "parent": 0, "id": 0, "class": "Address Band Root", "visible": True},
        {"handle": 21, "parent": 20, "id": 0, "class": "ComboBox", "visible": True},
        {"handle": 22, "parent": 21, "id": 1001, "class": "Edit", "visible": True},
        {"handle": 30, "parent": 0, "id": 0, "class": "SearchEditBoxWrapperClass", "visible": True},
        {"handle": 31, "parent": 30, "id": 1001, "class": "Edit", "visible": True},
    ]
    assert smoke_windows.filename_edit(controls) == 14
    assert smoke_windows.filename_edit(controls[5:]) is None
    controls.append({"handle": 15, "parent": 13, "id": 1001, "class": "Edit", "visible": True})
    assert smoke_windows.filename_edit(controls) is None, "Ambiguous modern fields must not be guessed"
    controls[-1]["visible"] = False
    assert smoke_windows.filename_edit(controls) == 14


def test_native_dialog_responder_can_unblock_modal_trigger_on_its_own_thread():
    triggered, answered = threading.Event(), threading.Event()
    origin = threading.get_ident()

    def respond(stopped):
        assert threading.get_ident() != origin
        assert triggered.wait(timeout=1)
        answered.set()
        return {"cancelled": stopped.is_set()}

    def trigger():
        assert threading.get_ident() == origin
        triggered.set()
        assert answered.wait(timeout=1), "Responder must run even while the browser call is blocked"

    assert smoke_windows.drive_native_dialog(trigger, respond) == {"cancelled": False}


def test_native_overwrite_confirmation_finds_nested_yes_with_id_zero():
    # Native run 43979267967: Confirm Save As places both ID-zero buttons
    # beneath separate CtrlNotifySink children of DirectUIHWND.
    controls = [
        {"handle": 1, "parent": 0, "id": 0, "class": "DirectUIHWND", "visible": True},
        {"handle": 2, "parent": 1, "id": 0, "class": "CtrlNotifySink", "visible": True},
        {"handle": 3, "parent": 2, "id": 0, "class": "Button", "visible": True, "text": "&No"},
        {"handle": 4, "parent": 1, "id": 0, "class": "CtrlNotifySink", "visible": True},
        {"handle": 5, "parent": 4, "id": 0, "class": "Button", "visible": True, "text": "&Yes"},
        {"handle": 6, "parent": 1, "id": 6, "class": "Button", "visible": False, "text": "Yes"},
    ]
    assert smoke_windows.overwrite_yes_button(controls) == 5
    controls[4]["text"] = "Save"
    assert smoke_windows.overwrite_yes_button(controls) is None
    controls[4]["text"] = "Yes"
    controls[-1]["visible"] = True
    assert smoke_windows.overwrite_yes_button(controls) is None, "Ambiguous Yes buttons must not be guessed"


def test_native_dialog_worker_errors_are_reported_to_the_harness():
    def fail(_):
        raise AssertionError("Native filename field missing")

    with pytest.raises(AssertionError, match="Native filename field missing"):
        smoke_windows.drive_native_dialog(lambda: None, fail)


def test_native_keyboard_structures_match_win32_pointer_alignment():
    assert ctypes.sizeof(smoke_windows.NativeInput) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
    assert ctypes.sizeof(smoke_windows.GUIThreadInfo) == (72 if ctypes.sizeof(ctypes.c_void_p) == 8 else 48)


def test_native_unicode_input_preserves_spaces_greek_and_surrogate_pairs():
    events = smoke_windows.unicode_keys("α 🧬")
    assert [event.value.keyboard.scan for event in events[::2]] == [0x3B1, 0x20, 0xD83E, 0xDDEC]
    assert [event.value.keyboard.flags for event in events] == [0x4, 0x6] * 4
    assert all(event.kind == 1 and event.value.keyboard.vk == 0 for event in events)


@pytest.mark.parametrize(("image_format", "suffix"), [("PNG", ".png"), ("JPEG", ".jpeg"), ("TIFF", ".TIF")])
def test_export_validation_reads_contents_not_extension(tmp_path, image_format, suffix):
    path = tmp_path / ("native α label" + suffix)
    Image.new("RGB", (80, 60), "white").save(path, format=image_format)
    assert smoke_windows.inspect_export(path, image_format)["format"] == image_format
    wrong_format = "JPEG" if image_format == "PNG" else "PNG"
    with pytest.raises(AssertionError):
        smoke_windows.inspect_export(path, wrong_format)


def test_svg_export_requires_label_and_valid_svg_document(tmp_path):
    path = tmp_path / "native α label.svg"
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50">'
                    '<text x="1" y="20">Windows smoke lane</text></svg>', encoding="utf-8")
    assert smoke_windows.inspect_export(path, "SVG")["format"] == "SVG"
    path.write_text(path.read_text().replace("Windows smoke lane", "Different label text"))
    with pytest.raises(AssertionError):
        smoke_windows.inspect_export(path, "SVG")
