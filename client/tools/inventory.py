"""Inventory of the platform surface an archived GameClient source uses (0.0.28, or 0.3.29K: 0.3.x/GameClient/src).

Reads the archived C++ Builder 5 source (read-only) and counts every use of an API the game code does not define
itself: Borland language extensions, VCL classes and their members, the TDx DirectX wrappers, DirectX constants,
Win32/GDI/COM calls, the Borland and C runtime, and the old STL headers. The result is the porting checklist: each
row is something the platform layer must supply with the original interface.

Usage: python -I client/tools/inventory.py <archive GameClient/src> [--out docs/client/INVENTORY.generated.md]
       [--unclassified]

The classification tables below are explicit on purpose: a name the tables do not know is reported as
unclassified, and the check script fails while any remain, so a new use can never slip past the inventory.
"""

from __future__ import annotations

import argparse
import collections
import os
import re
import sys
from dataclasses import dataclass, field

# --------------------------------------------------------------------------------------------------------------
# Classification tables.  Category -> names.  A name may appear in one category only.
# --------------------------------------------------------------------------------------------------------------

BORLAND_EXTENSIONS = {
    "__fastcall", "__property", "__closure", "__published", "__classid", "__finally", "__stdcall", "PACKAGE",
    "WINAPI", "USEUNIT", "USEOBJ", "USERES", "USEFORM", "USELIB", "hdrstop", "smart_init", "package",
    # 0.3.29K: the form's message map (Sysmenu: the system menu's commands)
    "BEGIN_MESSAGE_MAP", "END_MESSAGE_MAP",
}

VCL_TYPES = {
    # forms, application, components
    "TForm", "TMainForm", "TComponent", "TObject", "TApplicationEvents", "TTimer", "TCloseAction", "TCursor",
    "TMsgDlgButtons", "TShiftState", "TMouseButton", "TFontStyles", "TColor", "TRect", "TPoint", "TCanvas",
    "TBitmap", "TStringList", "TList", "TRegIniFile", "TClientSocket", "TCustomWinSocket", "TErrorEvent",
    "TDateTime", "TTimeStamp", "Exception", "String", "AnsiString",
    # namespaces the VCL headers declare
    "System", "Classes", "Controls", "Forms", "Graphics", "Windows", "Sysutils", "SysUtils", "Scktcomp",
    "ScktComp", "Registry", "Clipbrd", "AppEvnts", "ExtCtrls", "DBTables",
    # 0.3.29K
    "TAbstractSocket", "TCustomForm", "TWMSysCommand", "Dialogs",
}

VCL_GLOBALS = {"Application", "Screen", "Mouse", "Clipboard"}

VCL_CONSTANTS = {
    "clBlack", "clWhite", "clGray", "clGreen", "bsClear", "bsSolid", "bsNone", "bsSizeable", "bsSingle",
    "psSolid", "psClear", "fsUnderline", "fsBold", "fsNormal", "poScreenCenter", "crDefault", "ssAlt", "biMaximize",
    "fmOpenRead", "mtError", "mbOK", "mrOk",
    # 0.3.29K
    "mtWarning", "mtInformation", "mbAbort", "mbIgnore", "mrAbort", "mbLeft", "poDesktopCenter", "poDesigned",
    "crNone",
}

FORM_IMPLICIT_MEMBERS = {
    # TForm members used without `this->` inside TMainForm's own methods
    "Height", "Width", "ClientHeight", "ClientWidth", "BorderStyle", "Position", "Handle", "FormStyle",
    "BorderIcons", "BoundsRect", "Left", "Top",
}

SYSUTILS_FUNCTIONS = {
    "UpperCase", "IntToStr", "StrToInt", "LowerCase", "IntToHex", "FileOpen", "FileRead", "FileSeek", "FileClose", "Now", "Date",
    "Time", "DateToStr", "TimeToStr", "DateTimeToTimeStamp", "MessageDlg",
}

BORLAND_CRT = {
    # Borland C runtime with Borland-specific behaviour (random/randomize/filelength/access are not ISO C)
    "random", "randomize", "access", "filelength",
}

ISO_CRT = {"fopen", "fprintf", "fclose", "abs", "memset", "wcscpy", "FILE", "MAX_PATH"}

OLD_STL = {
    "list", "stack", "queue", "deque", "vector", "iterator", "reverse_iterator", "std", "string", "fstream",
    "ofstream", "ios", "binary", "stdio", "stdlib", "io", "mem",
}

WIN32_FUNCTIONS = {
    "LoadLibraryA": "kernel32", "FreeLibrary": "kernel32", "Sleep": "kernel32", "CloseHandle": "kernel32",
    "CreateMutexA": "kernel32", "GetLastError": "kernel32", "ReleaseMutex": "kernel32",
    "GetVolumeInformationA": "kernel32", "GetComputerNameA": "kernel32", "GetCurrentDirectoryA": "kernel32",
    "MultiByteToWideChar": "kernel32", "GlobalLock": "kernel32", "GlobalUnlock": "kernel32",
    "SetCursorPos": "user32", "GetAsyncKeyState": "user32", "ShellExecuteA": "shell32",
    "TransparentBlt": "msimg32", "BitBlt": "gdi32", "RGB": "gdi32 macro", "GetRValue": "gdi32 macro",
    "GetGValue": "gdi32 macro", "GetBValue": "gdi32 macro", "SelectObject": "gdi32",
    "CreateCompatibleDC": "gdi32", "DeleteDC": "gdi32", "timeSetEvent": "winmm", "timeKillEvent": "winmm",
    "CoInitialize": "ole32", "CoUninitialize": "ole32", "CoCreateInstance": "ole32",
    # 0.3.29K
    "LoadLibraryExA": "kernel32", "GetSystemMenu": "user32", "CreatePopupMenu": "user32", "InsertMenuA": "user32",
    "CheckMenuItem": "user32", "CheckMenuRadioItem": "user32", "GetDC": "user32", "ReleaseDC": "user32",
    "SetPixel": "gdi32", "SetStretchBltMode": "gdi32", "StretchBlt": "gdi32", "xMonitorFromWindow": "multimon.h",
    "xGetMonitorInfo": "multimon.h",
}

WIN32_TYPES_CONSTANTS = {
    "HDC", "HMODULE", "HINSTANCE", "HANDLE", "HWND", "DWORD", "DWORD_PTR", "WORD", "Word", "BYTE", "UINT", "LPCSTR",
    "LPSTR", "LPVOID", "WCHAR", "GUID", "SRCCOPY", "CP_ACP", "MB_PRECOMPOSED", "HKEY_CURRENT_USER",
    "SW_SHOWMAXIMIZED", "VK_F4", "VK_SNAPSHOT", "TIME_PERIODIC", "CLSCTX_INPROC",
    # 0.3.29K
    "_GUID", "HMENU", "MF_BYPOSITION", "MF_BYCOMMAND", "MF_CHECKED", "MF_UNCHECKED", "MF_SEPARATOR", "MF_POPUP",
    "CF_TEXT", "VK_F10", "COLORONCOLOR", "WM_SYSCOMMAND", "tagMONITORINFO", "MONITOR_DEFAULTTONEAREST",
    "MONITORINFOF_PRIMARY",
}

DIRECTMUSIC = {
    "dmusici", "IDirectMusicPerformance", "IDirectMusicSegment", "IDirectMusicLoader",
    "CLSID_DirectMusicPerformance", "IID_IDirectMusicPerformance", "CLSID_DirectMusicLoader",
    "IID_IDirectMusicLoader", "GUID_Unload", "DMUS_OBJECTDESC", "GUID_DirectMusicAllTypes",
    "CLSID_DirectMusicSegment", "IID_IDirectMusicSegment", "GUID_StandardMIDIFile", "GUID_Download",
    "GUID_PerfMasterVolume",
}

TDX_TYPES = {
    "TDx_Draw", "TDx_DrawClipper", "TDx_DrawSurface", "TDDSurfaceDesc", "TDDSCaps", "TDDPixelFormat",
    "TDDColorKey", "TDDBltFX", "TDx_Sound", "TDx_SoundBuffer", "TDSBufferDesc", "TDx_Input", "TDx_InputDevice",
    "TDIDevCaps", "TDIKeyboardState", "TDx_Draw_Library_Install", "TDx_Input_Library_Install",
    "TDx_Sound_Library_Install", "TDx_Input_Library_Defns", "TDx_Draw_Library_Icons", "TDx_Sound_Library_Icons",
    "TDx_Input_Library_Icons", "TDx_SoundBuffer", "TDx_Sound", "TDSBufferDesc", "TDx_InputDevice", "TDx_Input",
    "TDIData",
}

DX_CONSTANT_PREFIXES = ("DDBLTFAST_", "DDBLT_", "DDCKEY_", "DDSD_", "DDSCAPS_", "DDERR_", "DDLOCK_", "DDFLIP_",
                        "DDSCL_", "DDWAITVB_", "DIK_", "DISCL_", "DSSCL_", "DSBPLAY_", "GUID_SysKeyboard")

CATEGORY_ORDER = [
    "Borland language extensions", "VCL types and namespaces", "VCL globals", "VCL constants", "TForm members (implicit this)",
    "SysUtils functions", "Borland C runtime", "ISO C runtime", "Old STL and stream headers", "Win32/GDI/COM calls",
    "Win32 types and constants", "DirectMusic (COM)", "TDx component types", "DirectX constants",
]


def classify(name: str) -> str | None:
    """Return the category of an external name, or None when no table knows it."""
    if name in BORLAND_EXTENSIONS:
        return "Borland language extensions"
    if name in VCL_TYPES:
        return "VCL types and namespaces"
    if name in VCL_GLOBALS:
        return "VCL globals"
    if name in VCL_CONSTANTS:
        return "VCL constants"
    if name in FORM_IMPLICIT_MEMBERS:
        return "TForm members (implicit this)"
    if name in SYSUTILS_FUNCTIONS:
        return "SysUtils functions"
    if name in BORLAND_CRT:
        return "Borland C runtime"
    if name in ISO_CRT:
        return "ISO C runtime"
    if name in OLD_STL:
        return "Old STL and stream headers"
    if name in WIN32_FUNCTIONS:
        return "Win32/GDI/COM calls"
    if name in WIN32_TYPES_CONSTANTS:
        return "Win32 types and constants"
    if name in DIRECTMUSIC:
        return "DirectMusic (COM)"
    if name in TDX_TYPES:
        return "TDx component types"
    if name.startswith(DX_CONSTANT_PREFIXES):
        return "DirectX constants"
    return None


# Members the platform types expose, by type.  Used to attribute `x->Member` / `x.Member` to the type that must
# provide it.  Chained member types (TCanvas::Font is a TFont) let `canvas->Font->Name` resolve.
MEMBER_TYPES = {
    ("TCanvas", "Font"): "TFont", ("TCanvas", "Brush"): "TBrush", ("TCanvas", "Pen"): "TPen",
    ("TBitmap", "Canvas"): "TCanvas", ("TMainForm", "Canvas"): "TCanvas", ("TDDSurfaceDesc", "SCaps"): "TDDSCaps",
    ("TDDSurfaceDesc", "PixelFormat"): "TDDPixelFormat", ("TClientSocket", "Socket"): "TCustomWinSocket",
    ("TDIKeyboardState", "Keys"): "TDIKeyboardState", ("TFont", "Style"): "TFontStyles",
    ("TDDSurfaceDesc", "Internal_DDSURFACEDESC2_Ptr"): "DDSURFACEDESC2",
    ("DDSURFACEDESC2", "ddpfPixelFormat"): "DDPIXELFORMAT", ("TStringList", "Strings"): "String",
}

STRING_MEMBERS = {"SubString", "Length", "Delete", "Insert", "c_str", "SetLength", "Pos", "Trim", "IsEmpty",
                  "ToInt", "UpperCase", "LowerCase"}

C_STRUCT_TYPES = {"TRect", "TPoint", "DDSURFACEDESC2", "DDPIXELFORMAT"}

GLOBAL_TYPES = {"Application": "TApplication", "Screen": "TScreen", "Mouse": "TMouse", "Clipboard": "TClipboard"}

EXTERNAL_TYPE_RE = re.compile(r"^(T[A-Z]\w*|String|AnsiString|HDC|RECT|DDSURFACEDESC2|DDPIXELFORMAT|FILE)$")


@dataclass
class Unit:
    name: str
    text: str
    code: str
    strings: list[str] = field(default_factory=list)


def strip_comments_and_literals(text: str) -> tuple[str, list[str]]:
    """Blank out comments and string/char literals; return the code and the literals."""
    out: list[str] = []
    literals: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif text[i] in "\"'":
            quote = text[i]
            j = i + 1
            while j < n and text[j] != quote:
                j += 2 if text[j] == "\\" else 1
            literals.append(text[i + 1:j])
            out.append(' "" ' if quote == '"' else " '' ")
            i = j + 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out), literals


KEYWORDS = set("""if else for while do switch case default break continue return goto sizeof new delete this true
false int char short long float double void bool unsigned signed const static extern struct class enum union typedef
public private protected virtual operator try catch throw namespace using template typename inline friend volatile
register auto NULL include define pragma ifndef ifdef endif undef elif link resource vcl""".split())


def project_names(units: list[Unit]) -> set[str]:
    """Names the game source declares itself (types, enumerators, macros, members, functions, parameters, locals)."""
    names: set[str] = set()
    for unit in units:
        code = unit.code
        # #define bodies are code, not declarations: only the macro name counts.
        no_macro_bodies = re.sub(r"#define\s+(\w+)(?:\([^)]*\))?(?:[^\n]*\\\n)*[^\n]*", r"#define \1", code)
        names.update(re.findall(r"#define\s+(\w+)", code))
        for params in re.findall(r"#define\s+\w+\(([^)]*)\)", code):
            names.update(p.strip() for p in params.split(","))
        names.update(re.findall(r"\b(?:class|struct|enum|union)\s+(?:PACKAGE\s+)?(\w+)", no_macro_bodies))
        for body in re.findall(r"\benum\s*\w*\s*\{([^}]*)\}", no_macro_bodies):
            names.update(re.findall(r"(\w+)\s*(?:=[^,]*)?(?:,|$)", body.strip()))
        for cls, member in re.findall(r"(\w+)::(~?\w+)\s*\(", no_macro_bodies):
            names.add(cls)
            names.add(member.lstrip("~"))
        # declarations: <type> [*&] name followed by ; , = ) [ (
        for m in re.finditer(r"\b(\w+)\s*[\*&]?\s*(?:const\s+)?[\*&]?\s*(\w+)\s*(?=[;,=)\[(:])", no_macro_bodies):
            typ, name = m.group(1), m.group(2)
            if typ in KEYWORDS - {"int", "char", "short", "long", "float", "double", "void", "bool", "unsigned",
                                  "signed", "const", "static", "struct", "class", "enum", "virtual", "inline"}:
                continue
            if name in KEYWORDS:
                continue
            names.add(name)
        if unit.name.endswith(".h"):
            # member function declarations inside class bodies
            names.update(re.findall(r"\b(\w+)\s*\([^;{}]*\)\s*(?:const\s*)?;", no_macro_bodies))
        # free function definitions
        names.update(re.findall(r"^[\w\s\*&<>:]+?\b(\w+)\s*\([^;{]*\)\s*\{", no_macro_bodies, re.M))
    return names


def declared_types(code: str) -> dict[str, str]:
    """Map variable/member/parameter names to an external type name, from declarations in this code."""
    types: dict[str, str] = {}
    decl = re.compile(r"\b(?:Graphics::|Classes::|Scktcomp::|Windows::|Sysutils::|System::)?"
                      r"(T[A-Z]\w*|String|AnsiString|HDC|RECT|FILE)\s*(\*?)\s*(\w+)\s*(?=[;,=)\[])")
    for m in decl.finditer(code):
        typ, name = m.group(1), m.group(3)
        if name not in KEYWORDS:
            types[name] = typ
    return types


def scan(src: str) -> dict:
    files = sorted(f for f in os.listdir(src) if f.endswith((".cpp", ".h")))
    units = []
    for f in files:
        with open(os.path.join(src, f), encoding="latin-1") as handle:
            text = handle.read()
        code, literals = strip_comments_and_literals(text)
        units.append(Unit(f, text, code, literals))
    own = project_names(units)
    # A few project fields shadow nothing external but would be misread as external members; they are the game's.
    header_types: dict[str, str] = {}
    for unit in units:
        if unit.name.endswith(".h"):
            header_types.update(declared_types(unit.code))

    ident_counts: collections.Counter = collections.Counter()
    ident_files: dict[str, set] = collections.defaultdict(set)
    unclassified: collections.Counter = collections.Counter()
    member_counts: collections.Counter = collections.Counter()
    member_files: dict[tuple, set] = collections.defaultdict(set)
    unresolved_members: collections.Counter = collections.Counter()
    for unit in units:
        local_types = dict(header_types)
        local_types.update(declared_types(unit.code))
        for m in re.finditer(r"\b[A-Za-z_]\w*\b", unit.code):
            name = m.group(0)
            prev = unit.code[max(0, m.start() - 2):m.start()]
            if prev.endswith(("->", ".")) or name in KEYWORDS:
                continue
            category = classify(name)
            if category is None:
                if name in own or name.islower() or "_" in name and name.lower() == name:
                    continue
                if re.fullmatch(r"[A-Z0-9_]+", name) and name in own:
                    continue
                unclassified[name] += 1
                continue
            ident_counts[(category, name)] += 1
            ident_files[(category, name)].add(unit.name)
        # member accesses: walk receiver chains
        for m in re.finditer(r"((?:\w+\s*(?:\[[^\]]*\])?\s*(?:->|\.)\s*)+)(\w+)", unit.code):
            chain = re.findall(r"(\w+)\s*(?:\[[^\]]*\])?\s*(?:->|\.)", m.group(1)) + [m.group(2)]
            typ = local_types.get(chain[0]) or GLOBAL_TYPES.get(chain[0])
            if chain[0] in ("MainForm", "this"):
                typ = "TMainForm"
            for member in chain[1:]:
                if typ is None:
                    break
                # A game field that shares a name with a String/VCL variable elsewhere is the game's, not the
                # platform's: platform members are CamelCase, except the plain C struct fields.
                if typ == "String" and member not in STRING_MEMBERS:
                    break
                if typ not in C_STRUCT_TYPES | {"TMainForm"} and not member[0].isupper() and member != "c_str":
                    break
                if EXTERNAL_TYPE_RE.match(typ) and typ != "TMainForm" or (typ == "TMainForm" and member not in own
                                                                         and member[0].isupper()):
                    member_counts[(typ, member)] += 1
                    member_files[(typ, member)].add(unit.name)
                    typ = MEMBER_TYPES.get((typ, member))
                elif typ == "TMainForm":
                    typ = header_types.get(member)
                else:
                    break
    return {
        "units": units, "ident_counts": ident_counts, "ident_files": ident_files, "unclassified": unclassified,
        "member_counts": member_counts, "member_files": member_files,
    }


def render(result: dict, src: str) -> str:
    units = result["units"]
    lines = ["<!-- generated by client/tools/inventory.py; do not edit by hand -->", ""]
    cpp = [u for u in units if u.name.endswith(".cpp")]
    hdr = [u for u in units if u.name.endswith(".h")]
    total_lines = sum(u.text.count("\n") for u in cpp)
    lines.append(f"Source: `{src}` — {len(cpp)} .cpp ({total_lines} lines), {len(hdr)} .h.")
    lines.append("")
    by_cat: dict[str, list] = collections.defaultdict(list)
    for (cat, name), count in result["ident_counts"].items():
        by_cat[cat].append((name, count, len(result["ident_files"][(cat, name)])))
    lines.append("## Summary by category")
    lines.append("")
    lines.append("| category | distinct names | uses |")
    lines.append("|---|---:|---:|")
    for cat in CATEGORY_ORDER:
        rows = by_cat.get(cat, [])
        lines.append(f"| {cat} | {len(rows)} | {sum(r[1] for r in rows)} |")
    by_type: dict[str, list] = collections.defaultdict(list)
    for (typ, member), count in result["member_counts"].items():
        by_type[typ].append((member, count, len(result["member_files"][(typ, member)])))
    lines.append(f"| members of platform types (below) | {sum(len(v) for v in by_type.values())} | "
                 f"{sum(c for v in by_type.values() for _, c, _ in v)} |")
    lines.append(f"| unclassified | {len(result['unclassified'])} | {sum(result['unclassified'].values())} |")
    lines.append("")
    for cat in CATEGORY_ORDER:
        rows = sorted(by_cat.get(cat, []), key=lambda r: (-r[1], r[0]))
        if not rows:
            continue
        lines.append(f"## {cat}")
        lines.append("")
        lines.append("| name | uses | files |" + (" library |" if cat == "Win32/GDI/COM calls" else ""))
        lines.append("|---|---:|---:|" + ("---|" if cat == "Win32/GDI/COM calls" else ""))
        for name, count, nfiles in rows:
            extra = f" {WIN32_FUNCTIONS[name]} |" if cat == "Win32/GDI/COM calls" else ""
            lines.append(f"| `{name}` | {count} | {nfiles} |{extra}")
        lines.append("")
    lines.append("## Members used on platform types")
    lines.append("")
    lines.append("Each row is a property or method the stand-in class must provide with the original meaning. "
                 "`TMainForm` rows are inherited `TForm` members.")
    lines.append("")
    for typ in sorted(by_type, key=lambda t: -sum(c for _, c, _ in by_type[t])):
        rows = sorted(by_type[typ], key=lambda r: (-r[1], r[0]))
        lines.append(f"### {typ} — {len(rows)} members, {sum(r[1] for r in rows)} uses")
        lines.append("")
        lines.append(", ".join(f"`{m}` {c}" for m, c, _ in rows))
        lines.append("")
    if result["unclassified"]:
        lines.append("## Unclassified")
        lines.append("")
        lines.append(", ".join(f"`{n}` {c}" for n, c in result["unclassified"].most_common()))
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("src")
    parser.add_argument("--out")
    parser.add_argument("--unclassified", action="store_true", help="print unclassified names and exit")
    args = parser.parse_args(argv)
    result = scan(args.src)
    if args.unclassified:
        for name, count in result["unclassified"].most_common():
            print(name, count)
        return 1 if result["unclassified"] else 0
    # The archive's own path for the source line: 0.0.x/0.0.28/GameClient/src or 0.3.x/GameClient/src.
    parts = os.path.normpath(os.path.abspath(args.src)).replace(os.sep, "/").split("/")
    line = "0.3.x" if "0.3.x" in parts else "0.0.x/0.0.28"
    text = render(result, f"endless-online-archive/{line}/GameClient/src")
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text + "\n")
    else:
        sys.stdout.write(text + "\n")
    return 1 if result["unclassified"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
