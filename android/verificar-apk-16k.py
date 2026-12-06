#!/usr/bin/env python3
"""Comprueba la alineación estática de la APK universal de MarginOCR."""

import argparse
import re
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path
from zipfile import BadZipFile, ZIP_STORED, ZipFile

PAGE = 16 * 1024
MACHINES = {"arm64-v8a": 183, "x86_64": 62}
CHAQUOPY = "assets/chaquopy/"
ELF_HEADER = struct.Struct("<16sHHIQQQIHHHHHH")
PROGRAM_HEADER = struct.Struct("<IIQQQQQQ")
ZIP_LOCAL_HEADER = struct.Struct("<4s22xHH")
NATIVE_NAME = re.compile(r"\.so(?:\.[^/]+)?$")
PT_LOAD = 1
PT_GNU_RELRO = 0x6474E552
PF_W = 2


def elf_issues(stream, size, machine):
    header = ELF_HEADER.unpack(stream.read(ELF_HEADER.size))
    ident, kind, actual_machine, version = header[:4]
    phoff = header[5]
    ehsize, entry_size, entry_count = header[8:11]
    if (not ident.startswith(b"\x7fELF\x02\x01\x01") or kind != 3 or version != 1
            or actual_machine not in MACHINES.values()
            or (machine is not None and actual_machine != machine)):
        raise ValueError("biblioteca ELF64 little-endian o ABI incorrecta")
    if (ehsize != ELF_HEADER.size or entry_size != PROGRAM_HEADER.size
            or phoff < ehsize or phoff + entry_size * entry_count > size):
        raise ValueError("tabla de segmentos ELF inválida")

    stream.seek(phoff)
    have_load = False
    writable = []
    relros = []
    issues = []
    for index in range(entry_count):
        kind, flags, offset, address, _, file_size, memory_size, alignment = PROGRAM_HEADER.unpack(
            stream.read(entry_size)
        )
        end = address + memory_size
        if kind == PT_LOAD:
            if file_size > memory_size or file_size + offset > size:
                raise ValueError("segmento PT_LOAD fuera de la biblioteca")
            have_load = True
            if flags & PF_W and memory_size:
                writable.append((address, end))
            if alignment < PAGE or alignment & (alignment - 1):
                issues.append(f"PT_LOAD #{index}: alineación {alignment} bytes")
            elif (offset - address) % alignment:
                issues.append(f"PT_LOAD #{index}: offset y dirección virtual incongruentes")
        elif kind == PT_GNU_RELRO and memory_size:
            relros.append((index, address, end))

    if not have_load:
        raise ValueError("biblioteca sin segmentos PT_LOAD")
    for index, address, end in relros:
        page_start = address // PAGE * PAGE
        page_end = (end + PAGE - 1) // PAGE * PAGE
        if page_start < address and any(start < address and page_start < limit for start, limit in writable):
            issues.append(f"GNU_RELRO #{index}: el inicio comparte página con datos escribibles")
        if end < page_end and any(start < page_end and end < limit for start, limit in writable):
            issues.append(f"GNU_RELRO #{index}: el final comparte página con datos escribibles")
    return issues


def inspect_archive(archive, members, label, machine, *, raw_apk=None):
    issues = []
    for member in members:
        name = f"{label}!{member.filename}" if label else member.filename
        try:
            if raw_apk is not None and member.compress_type == ZIP_STORED:
                raw_apk.seek(member.header_offset)
                magic, filename_size, extra_size = ZIP_LOCAL_HEADER.unpack(
                    raw_apk.read(ZIP_LOCAL_HEADER.size)
                )
                if magic != b"PK\x03\x04":
                    raise ValueError("cabecera local ZIP inválida")
                member_offset = member.header_offset + ZIP_LOCAL_HEADER.size + filename_size + extra_size
                if member_offset % PAGE:
                    issues.append((name, f"offset ZIP {member_offset} sin alinear a 16384 bytes"))
            with archive.open(member) as stream:
                issues.extend((name, problem) for problem in elf_issues(stream, member.file_size, machine))
        except (BadZipFile, EOFError, RuntimeError, ValueError, struct.error, zlib.error) as failure:
            raise ValueError(f"{name}: {failure}") from failure
    return issues


def inspect_apk(path):
    groups = {}
    issues = []
    with path.open("rb") as raw_apk, ZipFile(raw_apk) as apk:
        all_members = apk.infolist()
        names = [member.filename for member in all_members]
        if len(names) != len(set(names)):
            raise ValueError("la APK contiene nombres ZIP duplicados")
        for abi, machine in MACHINES.items():
            label = f"lib/{abi}/"
            members = [entry for entry in all_members
                       if entry.filename.startswith(label) and NATIVE_NAME.search(entry.filename)]
            if not members:
                raise ValueError(f"faltan bibliotecas directas en {label}")
            groups[label] = len(members)
            issues.extend(inspect_archive(apk, members, "", machine, raw_apk=raw_apk))

            bootstrap = f"{CHAQUOPY}bootstrap-native/{abi}/"
            members = [entry for entry in all_members
                       if entry.filename.startswith(bootstrap) and NATIVE_NAME.search(entry.filename)]
            if not members:
                raise ValueError(f"faltan bibliotecas de inicio en {bootstrap}")
            groups[bootstrap] = len(members)
            issues.extend(inspect_archive(apk, members, "", machine))
            for kind in ("requirements", "stdlib"):
                expected = f"{CHAQUOPY}{kind}-{abi}.imy"
                if expected not in names:
                    raise ValueError(f"falta el archivo {expected}")

        for entry in all_members:
            label = entry.filename
            if not (label.startswith(CHAQUOPY) and label.endswith(".imy")):
                continue
            machine = next((value for abi, value in MACHINES.items() if label.endswith(f"-{abi}.imy")), None)
            try:
                with apk.open(entry) as stream, tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as nested:
                    shutil.copyfileobj(stream, nested)
                    nested.seek(0)
                    with ZipFile(nested) as bundle:
                        members = [item for item in bundle.infolist() if NATIVE_NAME.search(item.filename)]
                        groups[label] = len(members)
                        issues.extend(inspect_archive(bundle, members, label, machine))
            except (BadZipFile, EOFError, RuntimeError, zlib.error) as failure:
                raise ValueError(f"{label}: el ZIP interno es inválido") from failure
    return groups, issues


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Estados de salida: 0 alineación estática correcta, 1 problemas de alineación, 2 APK inválida o ilegible.",
    )
    parser.add_argument("apk", type=Path, help="APK universal, arm64-v8a y x86_64")
    args = parser.parse_args()
    try:
        groups, issues = inspect_apk(args.apk)
    except (BadZipFile, OSError, ValueError) as failure:
        print(f"APK inválida o no legible: {failure}", file=sys.stderr)
        return 2

    print(f"MarginOCR · alineación de 16 KiB · {args.apk.name}")
    for group, count in sorted(groups.items()):
        if count:
            print(f"{count:>3} bibliotecas   {group}")
    for resource, problem in issues:
        print(f"FALLO {resource}: {problem}")
    print(f"{sum(groups.values())} bibliotecas revisadas · {len(issues)} problemas")
    if not issues:
        print("Alineación estática correcta. Falta probar el arranque y el OCR en Android de 16 KiB.")
    return int(bool(issues))


if __name__ == "__main__":
    sys.exit(main())
