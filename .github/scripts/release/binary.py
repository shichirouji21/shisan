"""Reads what an executable is and what it needs from the system, from its bytes: ELF and Mach-O, 64 bit."""

import collections
import struct

from common import Refused, require

Program = collections.namedtuple("Program", "system cpu needs static minimum search deferred")

MACHO_CPU = {0x0100000C: "arm64", 0x01000007: "x64"}
ELF_CPU = {183: "arm64", 62: "x64"}


def text(data, start, end=None):
    stop = data.index(b"\0", start, end)
    return data[start:stop].decode("utf-8")


def macho(data):
    _magic, cpu, _sub, kind, count, _size, _flags, _ = struct.unpack_from("<8I", data)
    require(cpu in MACHO_CPU, "a Mach-O file for an unknown CPU")
    require(kind == 2, "a Mach-O file that is no executable")
    at, needs, search, minimum, deferred = 32, [], [], None, []
    for _ in range(count):
        command, size = struct.unpack_from("<2I", data, at)
        require(size >= 8, "a broken Mach-O file")
        if command in (0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023):  # LC_LOAD_DYLIB and its weak, re-exported, lazy and upward forms
            needs.append(text(data, at + struct.unpack_from("<I", data, at + 8)[0], at + size))
        elif command == 0x8000001C:  # LC_RPATH
            search.append(text(data, at + struct.unpack_from("<I", data, at + 8)[0], at + size))
        elif command == 0x32:  # LC_BUILD_VERSION
            platform, oldest = struct.unpack_from("<2I", data, at + 8)
            require(platform == 1, "a Mach-O file for another system than macOS")
            minimum = "%d.%d" % (oldest >> 16, oldest >> 8 & 0xFF)
        elif command == 0x2:  # LC_SYMTAB
            symbols, number, strings, _ = struct.unpack_from("<4I", data, at + 8)
            for i in range(number):
                name, kind, _section, about, _value = struct.unpack_from("<IBBHQ", data, symbols + 16 * i)
                # Undefined, and looked for by name in whatever is loaded when it is first used.
                if kind & 0xE0 == 0 and kind & 0x0E == 0 and about >> 8 == 0xFE:
                    deferred.append(text(data, strings + name))
        at += size
    return Program("macos", MACHO_CPU[cpu], tuple(needs), False, minimum, tuple(search), tuple(deferred))


def elf(data):
    require(data[4:7] == b"\2\1\1", "an ELF file that is not 64 bit and little endian")
    kind, machine = struct.unpack_from("<2H", data, 16)
    require(machine in ELF_CPU, "an ELF file for an unknown CPU")
    require(kind in (2, 3), "an ELF file that is no executable")
    start, = struct.unpack_from("<Q", data, 32)
    size, number = struct.unpack_from("<2H", data, 54)
    segments = [struct.unpack_from("<2I6Q", data, start + i * size) for i in range(number)]
    kinds = {s[0] for s in segments}
    require(1 in kinds, "an ELF file that loads nothing")
    # A static program that can be loaded anywhere has a dynamic section too, but no library or search path in it.
    tags = set()
    for kind, _flags, offset, _address, _physical, held, _memory, _align in segments:
        if kind == 2:
            tags |= {struct.unpack_from("<Q", data, offset + at)[0] for at in range(0, held - 15, 16)}
    return Program("linux", ELF_CPU[machine], (), 3 not in kinds and not tags & {1, 15, 29}, None, (), ())


def read_program(path):
    with open(path, "rb") as f:
        data = f.read()
    try:
        if data[:4] == b"\xcf\xfa\xed\xfe":
            return macho(data)
        if data[:4] == b"\x7fELF":
            return elf(data)
    except (struct.error, ValueError, IndexError) as e:
        raise Refused("%s is cut short or broken: %s" % (path, e))
    raise Refused("%s is no executable for macOS or Linux" % path)
