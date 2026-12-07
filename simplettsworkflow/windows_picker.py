"""Windows Common Item Dialog (shobjidl_core.h). Imported only on Windows."""

from ctypes import (POINTER, Structure, byref, c_uint, c_void_p, c_wchar_p,
                    windll, wstring_at)
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from comtypes import (COMError, COMMETHOD, GUID, HRESULT, IUnknown,
                      CoCreateInstance, CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED)


class FilterSpec(Structure):
    _fields_ = [("name", c_wchar_p), ("pattern", c_wchar_p)]


class IShellItem(IUnknown):
    _iid_ = GUID("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")
    _methods_ = [
        COMMETHOD([], HRESULT, "BindToHandler", ([], c_void_p, "context"), ([], POINTER(GUID), "handler"),
                  ([], POINTER(GUID), "iid"), ([], POINTER(c_void_p), "result")),
        COMMETHOD([], HRESULT, "GetParent", ([], POINTER(c_void_p), "parent")),
        COMMETHOD([], HRESULT, "GetDisplayName", ([], c_uint, "kind"), ([], POINTER(c_void_p), "name")),
    ]


class IFileDialog(IUnknown):
    _iid_ = GUID("{42F85136-DB7E-439C-85F1-E4075D135FC8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Show", ([], c_void_p, "owner")),
        COMMETHOD([], HRESULT, "SetFileTypes", ([], c_uint, "count"), ([], POINTER(FilterSpec), "filters")),
        COMMETHOD([], HRESULT, "SetFileTypeIndex", ([], c_uint, "index")),
        COMMETHOD([], HRESULT, "GetFileTypeIndex", ([], POINTER(c_uint), "index")),
        COMMETHOD([], HRESULT, "Advise", ([], c_void_p, "events"), ([], POINTER(c_uint), "cookie")),
        COMMETHOD([], HRESULT, "Unadvise", ([], c_uint, "cookie")),
        COMMETHOD([], HRESULT, "SetOptions", ([], c_uint, "options")),
        COMMETHOD([], HRESULT, "GetOptions", ([], POINTER(c_uint), "options")),
        COMMETHOD([], HRESULT, "SetDefaultFolder", ([], POINTER(IShellItem), "folder")),
        COMMETHOD([], HRESULT, "SetFolder", ([], POINTER(IShellItem), "folder")),
        COMMETHOD([], HRESULT, "GetFolder", ([], POINTER(POINTER(IShellItem)), "folder")),
        COMMETHOD([], HRESULT, "GetCurrentSelection", ([], POINTER(POINTER(IShellItem)), "item")),
        COMMETHOD([], HRESULT, "SetFileName", ([], c_wchar_p, "name")),
        COMMETHOD([], HRESULT, "GetFileName", ([], POINTER(c_void_p), "name")),
        COMMETHOD([], HRESULT, "SetTitle", ([], c_wchar_p, "title")),
        COMMETHOD([], HRESULT, "SetOkButtonLabel", ([], c_wchar_p, "label")),
        COMMETHOD([], HRESULT, "SetFileNameLabel", ([], c_wchar_p, "label")),
        COMMETHOD([], HRESULT, "GetResult", ([], POINTER(POINTER(IShellItem)), "item")),
        COMMETHOD([], HRESULT, "AddPlace", ([], POINTER(IShellItem), "folder"), ([], c_uint, "position")),
        COMMETHOD([], HRESULT, "SetDefaultExtension", ([], c_wchar_p, "ext")),
        COMMETHOD([], HRESULT, "Close", ([], HRESULT, "result")),
        COMMETHOD([], HRESULT, "SetClientGuid", ([], POINTER(GUID), "guid")),
    ]


def choose(title: str, extensions: tuple[str, ...], key: str) -> Path | None:
    CoInitializeEx(COINIT_APARTMENTTHREADED)
    try:
        return _show(title, extensions, key)
    finally:
        CoUninitialize()


def _show(title: str, extensions: tuple[str, ...], key: str) -> Path | None:
    dialog = CoCreateInstance(GUID("{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}"), interface=IFileDialog)
    dialog.SetClientGuid(byref(GUID("{" + str(uuid5(NAMESPACE_URL, "simplettsworkflow/picker/" + key)) + "}")))
    dialog.SetTitle(title)
    flags = c_uint()
    dialog.GetOptions(byref(flags))
    # FOS_FORCEFILESYSTEM | FOS_NOCHANGEDIR, then FILEMUSTEXIST or PICKFOLDERS.
    dialog.SetOptions(flags.value | 0x40 | 0x08 | (0x1000 if extensions else 0x20))
    if extensions:
        filters = FilterSpec(title, ";".join("*" + ext for ext in extensions))
        dialog.SetFileTypes(1, byref(filters))
    try:
        dialog.Show(None)
    except COMError as exc:
        if exc.hresult == -2147023673:  # HRESULT_FROM_WIN32(ERROR_CANCELLED)
            return None
        raise
    item = POINTER(IShellItem)()
    dialog.GetResult(byref(item))
    name = c_void_p()
    item.GetDisplayName(0x80058000, byref(name))  # SIGDN_FILESYSPATH
    try:
        return Path(wstring_at(name))
    finally:
        windll.ole32.CoTaskMemFree(name)
