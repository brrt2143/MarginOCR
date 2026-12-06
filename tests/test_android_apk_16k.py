"""Pruebas de la comprobación estática de APK con ZIP y ELF sintéticos."""

import io
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "android" / "verificar-apk-16k.py"

ELF_MAGIC = b"\x7fELF\x02\x01\x01".ljust(16, b"\0")
ELF_HEADER = "<16sHHIQQQIHHHHHH"  # 64 bytes, e_phoff = 64
PROGRAM_HEADER = "<IIQQQQQQ"  # 56 bytes, e_phentsize = 56
ET_DYN = 3
EM_AARCH64 = 183
EM_X86_64 = 62
PT_LOAD = 1
PF_R_X = 5  # PF_R | PF_X
LOAD_SIZE = 120  # ehdr 64 + phdr 56, p_filesz = p_memsz
ALIGN_16K = 16384
ALIGN_4K = 4096


def build_elf(machine, p_align=ALIGN_16K, *, relro_size=0, relro_start=0, adjacent_load=False):
    """ELF64 mínimo con un PT_LOAD y, opcionalmente, un GNU_RELRO."""
    program_count = 1 + bool(relro_size) + adjacent_load
    file_size = LOAD_SIZE + (program_count - 1) * 56
    ehdr = struct.pack(
        ELF_HEADER,
        ELF_MAGIC,  # e_ident
        ET_DYN,  # e_type
        machine,  # e_machine
        1,  # e_version
        0,  # e_entry
        64,  # e_phoff
        0,  # e_shoff
        0,  # e_flags
        64,  # e_ehsize
        56,  # e_phentsize
        program_count,  # e_phnum
        0,  # e_shentsize
        0,  # e_shnum
        0,  # e_shstrndx
    )
    phdr = struct.pack(
        PROGRAM_HEADER,
        PT_LOAD,  # p_type
        6 if relro_size else PF_R_X,  # p_flags
        0,  # p_offset
        0,  # p_vaddr
        0,  # p_paddr
        file_size,  # p_filesz
        file_size,  # p_memsz
        p_align,  # p_align
    )
    if adjacent_load:
        phdr += struct.pack(PROGRAM_HEADER, PT_LOAD, 6, file_size, file_size, 0, 0, 40, p_align)
    if relro_size:
        phdr += struct.pack(
            PROGRAM_HEADER, 0x6474E552, 4, relro_start, relro_start, 0, relro_size, relro_size, 1,
        )
    return ehdr + phdr


def build_zip_bytes(entries):
    """ZIP en memoria con las entradas (nombre, datos)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return buffer.getvalue()


def build_apk(
    path, *, nested_cv2_align=ALIGN_16K, truncate_arm64_so=False,
    arm64_zip=zipfile.ZIP_DEFLATED, relro_size=0, relro_start=0,
    adjacent_load=False, bootstrap_align=ALIGN_16K,
):
    """APK universal sintético: libs directas y .imy de Chaquopy."""
    arm64_so = build_elf(
        EM_AARCH64, relro_size=relro_size, relro_start=relro_start, adjacent_load=adjacent_load,
    )
    if truncate_arm64_so:
        arm64_so = arm64_so[:40]  # truncado dentro de la cabecera ELF
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as apk:
        apk.writestr("lib/arm64-v8a/libdemo.so", arm64_so, compress_type=arm64_zip)
        apk.writestr("lib/x86_64/libdemo.so", build_elf(EM_X86_64))
        apk.writestr(
            "assets/chaquopy/bootstrap-native/arm64-v8a/_bz2.so",
            build_elf(EM_AARCH64, bootstrap_align),
        )
        apk.writestr("assets/chaquopy/bootstrap-native/x86_64/_bz2.so", build_elf(EM_X86_64))
        apk.writestr(
            "assets/chaquopy/requirements-arm64-v8a.imy",
            build_zip_bytes([("cv2/cv2.so", build_elf(EM_AARCH64, nested_cv2_align))]),
        )
        apk.writestr(
            "assets/chaquopy/requirements-x86_64.imy",
            build_zip_bytes([("cv2/cv2.so", build_elf(EM_X86_64, ALIGN_16K))]),
        )
        for name in (
            "stdlib-arm64-v8a.imy",
            "stdlib-x86_64.imy",
            "requirements-common.imy",
            "stdlib-common.imy",
            "app.imy",
            "bootstrap.imy",
        ):
            apk.writestr(f"assets/chaquopy/{name}", build_zip_bytes([]))
    return path


def run_cli(apk):
    return subprocess.run(
        [sys.executable, str(CLI), str(apk)],
        capture_output=True,
        text=True,
    )


def test_exit_0_when_every_native_load_is_16k_aligned(tmp_path):
    apk = build_apk(tmp_path / "universal.apk")
    original = apk.read_bytes()
    result = run_cli(apk)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "6 bibliotecas revisadas · 0 problemas" in result.stdout
    assert apk.read_bytes() == original


def test_exit_1_and_printed_paths_when_nested_cv2_is_4k_aligned(tmp_path):
    apk = build_apk(tmp_path / "universal.apk", nested_cv2_align=ALIGN_4K)
    result = run_cli(apk)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "requirements-arm64-v8a.imy" in output
    assert "cv2.so" in output


def test_exit_2_when_direct_elf_is_truncated(tmp_path):
    apk = build_apk(tmp_path / "universal.apk", truncate_arm64_so=True)
    result = run_cli(apk)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "lib/arm64-v8a/libdemo.so" in result.stderr


def test_exit_1_when_uncompressed_native_member_has_unaligned_zip_offset(tmp_path):
    apk = build_apk(tmp_path / "misaligned.apk", arm64_zip=zipfile.ZIP_STORED)
    result = run_cli(apk)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FALLO lib/arm64-v8a/libdemo.so: offset ZIP" in result.stdout


def test_exit_1_when_unaligned_relro_shares_last_page_with_writable_data(tmp_path):
    apk = build_apk(tmp_path / "relro.apk", relro_size=40)
    result = run_cli(apk)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FALLO lib/arm64-v8a/libdemo.so: GNU_RELRO" in result.stdout


def test_relro_can_end_with_its_load_segment(tmp_path):
    apk = build_apk(tmp_path / "relro-at-end.apk", relro_size=LOAD_SIZE + 56)
    result = run_cli(apk)
    assert result.returncode == 0, result.stdout + result.stderr


def test_exit_1_for_native_bootstrap_asset_with_4k_alignment(tmp_path):
    apk = build_apk(tmp_path / "bootstrap.apk", bootstrap_align=ALIGN_4K)
    result = run_cli(apk)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FALLO assets/chaquopy/bootstrap-native/arm64-v8a/_bz2.so: PT_LOAD" in result.stdout


def test_exit_1_when_relro_page_overlaps_another_writable_segment(tmp_path):
    apk = build_apk(tmp_path / "relro.apk", relro_size=LOAD_SIZE + 112, adjacent_load=True)
    result = run_cli(apk)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FALLO lib/arm64-v8a/libdemo.so: GNU_RELRO" in result.stdout


def test_exit_1_when_writable_bytes_precede_relro_in_its_first_page(tmp_path):
    apk = build_apk(tmp_path / "relro.apk", relro_start=16, relro_size=LOAD_SIZE + 56 - 16)
    result = run_cli(apk)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FALLO lib/arm64-v8a/libdemo.so: GNU_RELRO" in result.stdout
