"""Turns a C++Builder 5 .dfm (text, or the binary form the IDE can also save) into the C++ that builds the same form
at run time.

The VCL streamed a form's .dfm resource when the form was created: it made each component (owned by the form),
set its published properties, resolved references between components, and connected the event handlers to the
form's methods. This generator emits that sequence as code, `CreateFormOf(application, &reference)` (declared by
the project file's USEFORM), so the original .dfm stays the single source of the form's design.

Every property in the .dfm must be known to this generator. One it does not know stops the build with its name,
so nothing in the design is dropped without a decision (docs/client/ADAPTATIONS.md lists the design-time-only
properties that are deliberately not emitted).

Usage: python -I dfm2cpp.py <form.dfm> <form header> <output.cpp>
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field

# Properties that only described the designer (icon positions of non-visual components, the designer's font
# metrics and scaling), or that the VCL read once and that have no run-time effect on this form.
DESIGN_ONLY_PROPERTIES = {
    "Left",  # a non-visual component's icon position in the designer; the form's own Left/Top are overridden by
    "Top",  # Position = poScreenCenter before the form is shown
    "OldCreateOrder",  # the order is fixed by Forms::TApplication::CreateForm (docs/client/SEMANTICS.md #20)
    "Scaled",
    "PixelsPerInch",
    "TextHeight",
    "Font.Charset",
    "Font.Height",  # designer font metrics; Font.Name and the default size stand (MS Sans Serif 8 = height -11)
}

# Form properties emitted as assignments, with how their value is written.
FORM_PROPERTIES = {
    "BorderStyle": "enum",
    "Caption": "string",
    "ClientHeight": "int",
    "ClientWidth": "int",
    "Color": "enum",
    "Font.Color": "enum",
    "Font.Name": "string",
    "Font.Style": "set:TFontStyles",
    "FormStyle": "enum",
    # The 0.3 forms (client/game-0.3.29k) keep the window's outer size and its placement instead of the client size.
    "Width": "int",
    "Height": "int",
    "Position": "enum",
}

# Component properties emitted as assignments. A TDx set property (Flags_, Caps_) holds the lower-case names of
# DirectX flag constants, a trailing underscore marking a name that clashed with another; its value is their OR.
COMPONENT_PROPERTIES = {
    "Active": "bool",
    "ClientType": "enum",
    "Enabled": "bool",
    "Interval": "int",
    "Port": "int",
    "Flags_": "flags:Flags",
    "Caps_": "flags:Caps",
    "SCaps": "component",
}


class DfmError(Exception):
    pass


@dataclass
class DfmObject:
    name: str
    class_name: str
    properties: list[tuple[str, str]] = field(default_factory=list)
    children: list["DfmObject"] = field(default_factory=list)


OBJECT_RE = re.compile(r"^object\s+(\w+)\s*:\s*(\w+)$")
PROPERTY_RE = re.compile(r"^([\w.]+)\s*=\s*(.+)$")


def parse(text: str) -> DfmObject:
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    lines = [line for line in lines if line]
    stack: list[DfmObject] = []
    root: DfmObject | None = None
    for number, line in enumerate(lines, 1):
        match = OBJECT_RE.match(line)
        if match:
            obj = DfmObject(match.group(1), match.group(2))
            if stack:
                stack[-1].children.append(obj)
            elif root is None:
                root = obj
            else:
                raise DfmError(f"line {number}: a second top-level object")
            stack.append(obj)
            continue
        if line == "end":
            if not stack:
                raise DfmError(f"line {number}: 'end' without an object")
            stack.pop()
            continue
        match = PROPERTY_RE.match(line)
        if match and stack:
            stack[-1].properties.append((match.group(1), match.group(2)))
            continue
        raise DfmError(f"line {number}: cannot read {line!r}")
    if stack or root is None:
        raise DfmError("unbalanced object/end")
    return root


def cpp_string(value: str) -> str:
    if not (value.startswith("'") and value.endswith("'")):
        raise DfmError(f"not a string: {value}")
    inner = value[1:-1].replace("''", "'")
    if any(ord(c) < 0x20 or ord(c) > 0x7E for c in inner) or "\\" in inner or '"' in inner:
        raise DfmError(f"string needs escaping this generator does not do: {value}")
    return f'"{inner}"'


def set_elements(value: str) -> list[str]:
    if not (value.startswith("[") and value.endswith("]")):
        raise DfmError(f"not a set: {value}")
    inner = value[1:-1].strip()
    return [item.strip() for item in inner.split(",")] if inner else []


def value_code(kind: str, value: str, names: set[str]) -> tuple[str, str | None]:
    """Returns the C++ value and, for a flags property, the member to assign instead of the property name."""
    if kind == "int":
        if not re.fullmatch(r"-?\d+", value):
            raise DfmError(f"not an integer: {value}")
        return value, None
    if kind == "bool":
        if value not in ("True", "False"):
            raise DfmError(f"not a boolean: {value}")
        return value.lower(), None
    if kind == "enum":
        if not re.fullmatch(r"[A-Za-z_]\w*", value):
            raise DfmError(f"not an identifier: {value}")
        return value, None
    if kind == "string":
        return cpp_string(value), None
    if kind.startswith("set:"):
        type_name = kind.split(":", 1)[1]
        code = f"{type_name}()"
        for element in set_elements(value):
            code += f" << {element}"
        return code, None
    if kind.startswith("flags:"):
        member = kind.split(":", 1)[1]
        flags = [element.rstrip("_").upper() for element in set_elements(value)]
        return (" | ".join(flags) if flags else "0"), member
    if kind == "component":
        if value not in names:
            raise DfmError(f"reference to an unknown component: {value}")
        return f"form.{value}", None
    raise DfmError(f"unknown kind {kind}")


def generate(root: DfmObject, header: str) -> str:
    names = {child.name for child in root.children}
    if len(names) != len(root.children):
        raise DfmError("two components with the same name")
    out: list[str] = []
    emit = out.append
    emit(f"// Generated by platform/tools/dfm2cpp.py from {root.class_name[1:]}.dfm. Do not edit.")
    emit(f'#include "{header}"')
    emit("")
    emit("#include <memory>")
    emit("#include <utility>")
    emit("")
    emit("namespace")
    emit("{")
    emit("// Connects an event to a method of the form, as the VCL's streaming system did by method name.")
    emit("template <class Form, class Method> auto Handler(Form &form, Method method)")
    emit("{")
    emit("    return [&form, method](auto &&...arguments) {")
    emit("        (form.*method)(std::forward<decltype(arguments)>(arguments)...);")
    emit("    };")
    emit("}")
    emit("} // namespace")
    emit("")
    emit(f"void CreateFormOf(Forms::TApplication &application, {root.class_name} **reference)")
    emit("{")
    emit("    // TApplication.CreateForm stored the reference before the constructor ran; the global names the form")
    emit("    // from here on, and the constructor body does not use it.")
    emit(f"    {root.class_name} &form = *new {root.class_name}(&application);")
    emit("    *reference = &form;")
    emit("")
    emit("    // The components, in the order of the .dfm, each owned by the form.")
    for child in root.children:
        if child.children:
            raise DfmError(f"{child.name}: nested components are not supported")
        emit(f"    form.{child.name} = form.InsertComponent(std::make_unique<{child.class_name}>(&form));")
    emit("")
    emit("    // The form's own properties.")
    unknown: list[str] = []
    events: list[tuple[str, str, str]] = []
    for prop, value in root.properties:
        if prop.startswith("On"):
            events.append(("", prop, value))
            continue
        if prop in DESIGN_ONLY_PROPERTIES:
            continue
        kind = FORM_PROPERTIES.get(prop)
        if kind is None:
            unknown.append(f"{root.name}.{prop}")
            continue
        code, _ = value_code(kind, value, names)
        target = prop.replace(".", "->")
        emit(f"    form.{target} = {code};")
    emit("")
    emit("    // The components' properties; references between components resolve here, after all exist.")
    for child in root.children:
        for prop, value in child.properties:
            if prop.startswith("On"):
                events.append((child.name, prop, value))
                continue
            if prop in DESIGN_ONLY_PROPERTIES:
                continue
            kind = COMPONENT_PROPERTIES.get(prop)
            if kind is None:
                unknown.append(f"{child.name}.{prop}")
                continue
            code, member = value_code(kind, value, names)
            emit(f"    form.{child.name}->{member or prop} = {code};")
    if unknown:
        raise DfmError("properties this generator does not know: " + ", ".join(unknown))
    emit("")
    emit("    // The events, connected to the form's methods.")
    for owner, prop, method in events:
        if not re.fullmatch(r"[A-Za-z_]\w*", method):
            raise DfmError(f"not a method name: {method}")
        receiver = f"form.{owner}->" if owner else "form."
        emit(f"    {receiver}{prop} = Handler(form, &{root.class_name}::{method});")
    emit("")
    emit("    application.FormLoaded(&form);")
    emit("}")
    emit("")
    return "\n".join(out)


# The binary .dfm's value types (Classes.TValueType).
VA_NULL, VA_LIST, VA_INT8, VA_INT16, VA_INT32, VA_EXTENDED, VA_STRING, VA_IDENT, VA_FALSE, VA_TRUE, VA_BINARY, \
    VA_SET, VA_LSTRING, VA_NIL, VA_COLLECTION, VA_SINGLE, VA_CURRENCY, VA_DATE, VA_WSTRING, VA_INT64, \
    VA_UTF8STRING = range(21)


def text_string(value: str) -> str:
    """A string as the text .dfm writes it: printable runs quoted (a quote doubled), other characters as #N."""
    out = []
    quoted = False
    for char in value:
        if 32 <= ord(char) < 127:
            if not quoted:
                out.append("'")
                quoted = True
            out.append("''" if char == "'" else char)
        else:
            if quoted:
                out.append("'")
                quoted = False
            out.append(f"#{ord(char)}")
    if quoted:
        out.append("'")
    return "".join(out) or "''"


def binary_to_text(data: bytes) -> str:
    """The text .dfm of a binary one (TPF0, with or without its 16-bit resource header), as the IDE's "View as Text"
    shows it; only the value types a C++Builder 5 form uses."""
    at = 0
    if data[:3] == b"\xff\x0a\x00":
        at = data.index(b"\0", 3) + 1 + 2 + 4  # the resource name, its memory flags and its size
    if data[at:at + 4] != b"TPF0":
        raise DfmError("not a binary .dfm (no TPF0 signature)")
    at += 4

    def byte():
        nonlocal at
        at += 1
        return data[at - 1]

    def short_string():
        nonlocal at
        length = byte()
        at += length
        return data[at - length:at].decode("latin-1")

    def number(size, signed=True):
        nonlocal at
        at += size
        return int.from_bytes(data[at - size:at], "little", signed=signed)

    def value(indent):
        kind = byte()
        if kind in (VA_INT8, VA_INT16, VA_INT32, VA_INT64):
            return str(number({VA_INT8: 1, VA_INT16: 2, VA_INT32: 4, VA_INT64: 8}[kind]))
        if kind == VA_STRING:
            return text_string(short_string())
        if kind == VA_LSTRING:
            length = number(4, False)
            return text_string(data[at:at + length].decode("latin-1")) if not advance(length) else ""
        if kind == VA_IDENT:
            return short_string()
        if kind in (VA_FALSE, VA_TRUE):
            return "True" if kind == VA_TRUE else "False"
        if kind == VA_NIL:
            return "nil"
        if kind == VA_SET:
            names = []
            while True:
                name = short_string()
                if not name:
                    break
                names.append(name)
            return f"[{', '.join(names)}]"
        if kind == VA_BINARY:
            length = number(4, False)
            blob = data[at:at + length]
            advance(length)
            return "{" + blob.hex().upper() + "}"
        if kind == VA_LIST:
            items = []
            while data[at] != VA_NULL:
                items.append(value(indent))
            advance(1)
            return "(" + " ".join(items) + ")"
        raise DfmError(f"value type {kind} at byte {at - 1} is not supported")

    def advance(count):
        nonlocal at
        at += count
        return False

    lines = []

    def read_object(indent):
        nonlocal at
        if data[at] & 0xF0 == 0xF0:
            flags = byte()
            if flags & 2:  # ffChildPos
                value(indent)
            if flags != 0xF0:
                raise DfmError(f"object flags {flags:#x} (inherited or inline) are not supported")
        class_name = short_string()
        name = short_string()
        pad = "  " * indent
        lines.append(f"{pad}object {name}: {class_name}")
        while True:
            prop = short_string()
            if not prop:
                break
            lines.append(f"{pad}  {prop} = {value(indent + 1)}")
        while data[at] != 0:
            read_object(indent + 1)
        advance(1)
        lines.append(f"{pad}end")

    read_object(0)
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    dfm_path, header, output = argv
    with open(dfm_path, "rb") as handle:
        raw = handle.read()
    try:
        is_binary = raw[:3] == b"\xff\x0a\x00" or raw[:4] == b"TPF0"
        text = binary_to_text(raw) if is_binary else raw.decode("latin-1")
        code = generate(parse(text), header)
    except DfmError as error:
        print(f"{dfm_path}: {error}", file=sys.stderr)
        return 1
    with open(output, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(code)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
