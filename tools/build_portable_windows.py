#!/usr/bin/env python3
"""Construye el paquete portable para Windows (64-bit) de truco-terminal.

Empaqueta los archivos de producción del repositorio junto con el runtime oficial
"Windows embeddable package (64-bit)" descargado de python.org (binarios firmados
por la Python Software Foundation, compatibles con Windows Smart App Control).

Uso:
    python tools/build_portable_windows.py
    python tools/build_portable_windows.py --output dist/Truco-Terminal-Windows-Portable.zip
    python tools/build_portable_windows.py --python-version 3.14.11

Solo usa biblioteca estándar de Python.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_ROOT = "Truco-Terminal"
DEFAULT_OUTPUT = REPO_ROOT / "dist" / "Truco-Terminal-Windows-Portable.zip"
DEFAULT_CACHE_DIR = REPO_ROOT / ".cache" / "python-embed"

DEFAULT_PYTHON_VERSION = "3.14.11"
DEFAULT_PYTHON_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"

PYTHON_FTP_BASE = "https://www.python.org/ftp/python"

# Exclusiones al copiar assets/
IGNORED_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db"}
IGNORED_SUFFIXES = {".pyc", ".pyo", ".tmp", ".log"}

LAUNCHER_CMD = """@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="

set "BASE_DIR=%~dp0"
if "%BASE_DIR:~-1%"=="\\" set "BASE_DIR=%BASE_DIR:~0,-1%"
set "APP_DIR=%BASE_DIR%\\app"
set "PYTHON_EXE=%BASE_DIR%\\runtime\\python.exe"

if not exist "%PYTHON_EXE%" (
    echo.
    echo [ERROR] No se encontró el entorno de Python en:
    echo   "%PYTHON_EXE%"
    echo.
    echo Recordá extraer TODO el contenido del archivo ZIP en una carpeta
    echo antes de abrir "Jugar Truco.cmd" ^(no lo ejecutes desde adentro del ZIP^).
    echo.
    pause
    exit /b 1
)

if not exist "%APP_DIR%\\truco.py" (
    echo.
    echo [ERROR] No se encontró el juego en:
    echo   "%APP_DIR%\\truco.py"
    echo.
    echo Recordá extraer TODO el contenido del archivo ZIP en una carpeta
    echo antes de abrir "Jugar Truco.cmd" ^(no lo ejecutes desde adentro del ZIP^).
    echo.
    pause
    exit /b 1
)

if not defined TRUCO_LAUNCHED_WT (
    where wt.exe >nul 2>nul
    if not errorlevel 1 (
        wt.exe -w new --size 120,36 new-tab --title "Truco" -d "%APP_DIR%" -- cmd.exe /d /c set TRUCO_LAUNCHED_WT=1^&^& "%~f0" %*
        if not errorlevel 1 exit /b 0
    )
    mode con: cols=120 lines=36 >nul 2>nul
)

title Truco

pushd "%APP_DIR%" >nul
"%PYTHON_EXE%" "%APP_DIR%\\truco.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
popd >nul

if not "%EXIT_CODE%"=="0" (
    echo.
    echo El juego terminó con un error ^(código %EXIT_CODE%^).
    echo Si las cartas no se ven bien en tu terminal, probá ejecutarlo con: --cartas bloques
    echo.
    pause
)

exit /b %EXIT_CODE%
"""

LEEME_TXT = """============================================================
  TRUCO ARGENTINO EN LA TERMINAL — Versión Portable Windows
============================================================

1. IMPORTANTE — EXTRAÉ TODO EL ZIP ANTES DE JUGAR
   No abras el juego desde adentro del archivo ZIP.
   Hacé clic derecho sobre "Truco-Terminal-Windows-Portable.zip",
   elegí "Extraer todo..." y descomprimilo en una carpeta
   (por ejemplo en el Escritorio o en Documentos).

2. CÓMO ABRIRLO
   Entrá a la carpeta "Truco-Terminal" y hacé doble clic en:
     Jugar Truco.cmd

   No necesitás instalar Python ni ningún programa adicional.

3. CONTROLES BÁSICOS
   En el menú inicial:
     Flechas ↑ / ↓ y Enter (o teclas 1-4) : Elegir modo
       1 - Jugar contra la CPU
       2 - Hostear una sala (red local / Wi-Fi)
       3 - Unirse a una sala (red local / Wi-Fi)
       4 - Buscar un servidor dedicado (salas con código)
     N                                    : Cambiar tu nombre
     Q o Esc                              : Salir

   Durante la partida (sin apretar Enter):
     1 / 2 / 3  : Jugar esa carta
     E          : Envido (también "el envido está primero")
     R          : Real envido
     F          : Falta envido
     T          : Truco / Retruco / Vale cuatro
     S / N      : Quiero / No quiero
     M          : Irse al mazo
     V          : Sonido (todo -> solo efectos -> silencio)
     Q          : Volver al menú principal
     Ctrl+C     : Salir del juego

4. CONSEJOS ÚTILES
   - Windows 10 viejo: si las cartas se ven con caracteres o colores
     limitados, se recomienda instalar "Windows Terminal" gratis desde
     Microsoft Store. El lanzador lo detecta automáticamente.
   - Si en tu terminal las cartas no se ven bien, podés abrir una
     consola en esta carpeta y ejecutar:
       "Jugar Truco.cmd" --cartas bloques
       (otras opciones: --cartas ascii, --sin-voz, --sin-efectos, --a 15)
   - Al hostear una sala en red local por primera vez, Windows Firewall
     puede pedir permiso para la red privada: aceptalo para que otro
     jugador en tu Wi-Fi pueda conectarse.
"""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_official_sha256(version: str, filename: str) -> str:
    spdx_url = f"{PYTHON_FTP_BASE}/{version}/{filename}.spdx.json"
    print(f"Consultando SHA256 oficial en {spdx_url} ...")
    with urllib.request.urlopen(spdx_url, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    for pkg in data.get("packages", []):
        if pkg.get("packageFileName") == filename:
            for cs in pkg.get("checksums", []):
                if cs.get("algorithm", "").upper() == "SHA256":
                    return cs["checksumValue"].lower()
    raise RuntimeError(f"No se encontró checksum SHA256 para {filename} en {spdx_url}")


def download_embeddable_python(
    version: str,
    cache_dir: Path,
    expected_sha256: str | None = None,
    use_cache: bool = True,
) -> tuple[Path, str]:
    filename = f"python-{version}-embed-amd64.zip"
    url = f"{PYTHON_FTP_BASE}/{version}/{filename}"

    if expected_sha256 is None:
        if version == DEFAULT_PYTHON_VERSION:
            expected_sha256 = DEFAULT_PYTHON_SHA256
        else:
            expected_sha256 = fetch_official_sha256(version, filename)
    expected_sha256 = expected_sha256.lower()

    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / filename

    if use_cache and target.is_file():
        actual = sha256_file(target)
        if actual == expected_sha256:
            print(f"Usando Python Embeddable en caché: {target} (SHA256 verificado)")
            return target, actual
        print(f"Caché con SHA256 distinto ({actual}), descargando nuevamente...")

    print(f"Descargando {url} ...")
    tmp_path = target.with_suffix(".zip.part")
    try:
        with urllib.request.urlopen(url, timeout=120) as resp, tmp_path.open("wb") as out:
            shutil.copyfileobj(resp, out)
        actual = sha256_file(tmp_path)
        if actual != expected_sha256:
            raise RuntimeError(
                f"SHA256 inválido para {filename}: esperado {expected_sha256}, obtenido {actual}"
            )
        tmp_path.replace(target)
        print(f"Descargado y verificado: {filename} (SHA256={actual})")
        return target, actual
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def verify_authenticode_signatures(runtime_dir: Path) -> list[dict[str, str]]:
    if os.name != "nt":
        print("Aviso: verificación Authenticode omitida (sistema no Windows).")
        return []

    targets = [runtime_dir / "python.exe"]
    targets.extend(sorted(runtime_dir.glob("python3*.dll")))
    # Incluir python3.dll y python3XX.dll, evitando duplicados
    seen: set[Path] = set()
    unique_targets: list[Path] = []
    for p in targets:
        if p.is_file() and p not in seen:
            seen.add(p)
            unique_targets.append(p)

    if len(unique_targets) < 2:
        raise RuntimeError(
            f"No se encontraron python.exe y DLLs principales en {runtime_dir}"
        )

    ps_script = (
        "$ErrorActionPreference = 'Stop'; "
        "$paths = [Console]::In.ReadToEnd() | ConvertFrom-Json; "
        "$res = foreach ($p in $paths) { "
        "  $s = Get-AuthenticodeSignature -FilePath $p; "
        "  [PSCustomObject]@{ "
        "    File = [System.IO.Path]::GetFileName($p); "
        "    Status = $s.Status.ToString(); "
        "    Subject = if ($s.SignerCertificate) { $s.SignerCertificate.Subject } else { '' } "
        "  } "
        "}; "
        "@($res) | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        input=json.dumps([str(p) for p in unique_targets]),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    raw = proc.stdout.strip()
    parsed = json.loads(raw)
    items = [parsed] if isinstance(parsed, dict) else parsed

    for item in items:
        status = item.get("Status", "")
        subject = item.get("Subject", "")
        print(f"Firma Authenticode [{item['File']}]: Status={status} | Subject={subject}")
        if status != "Valid" or "Python Software Foundation" not in subject:
            raise RuntimeError(
                f"Firma Authenticode inválida para {item['File']}: "
                f"Status={status!r}, Subject={subject!r}"
            )
    return items


def configure_pth(runtime_dir: Path) -> Path:
    pth_files = sorted(runtime_dir.glob("python*._pth"))
    if len(pth_files) != 1:
        raise RuntimeError(
            f"Se esperaba exactamente un archivo python*._pth en {runtime_dir}, "
            f"se encontraron: {[p.name for p in pth_files]}"
        )
    pth_path = pth_files[0]
    lines = pth_path.read_text(encoding="utf-8").splitlines()
    if "..\\app" not in lines:
        # Insertar ..\app después de "." (antes de #import site) para mantener el orden limpio
        insert_idx = len(lines)
        for idx, line in enumerate(lines):
            if line.strip() == ".":
                insert_idx = idx + 1
                break
        lines.insert(insert_idx, "..\\app")
    pth_path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    print(f"Actualizado {pth_path.name} para incluir ..\\app")
    return pth_path


def collect_app_files(repo_root: Path) -> list[tuple[Path, Path]]:
    """Devuelve pares (origen_absoluto, ruta_relativa_dentro_de_app)."""
    files: list[tuple[Path, Path]] = []

    py_files = sorted(
        p for p in repo_root.iterdir() if p.is_file() and p.suffix == ".py"
    )
    if not any(p.name == "truco.py" for p in py_files):
        raise RuntimeError(f"No se encontró truco.py en {repo_root}")
    for py_file in py_files:
        files.append((py_file, Path(py_file.name)))

    assets_dir = repo_root / "assets"
    if not assets_dir.is_dir():
        raise RuntimeError(f"No se encontró carpeta assets/ en {repo_root}")

    for root, dirs, filenames in os.walk(assets_dir):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_NAMES)
        for name in sorted(filenames):
            if name in IGNORED_NAMES or Path(name).suffix.lower() in IGNORED_SUFFIXES:
                continue
            src = Path(root) / name
            rel = src.relative_to(repo_root)
            files.append((src, rel))

    return files


def write_crlf_file(path: Path, content: str, encoding: str) -> None:
    normalized = content.replace("\r\n", "\n").replace("\n", "\r\n")
    path.write_bytes(normalized.encode(encoding))


def build_zip_from_dir(staging_root: Path, output_zip: Path) -> int:
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    tmp_zip = output_zip.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(
            tmp_zip,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as zf:
            all_files = sorted(
                p for p in staging_root.rglob("*") if p.is_file()
            )
            for file_path in all_files:
                arcname = file_path.relative_to(staging_root).as_posix()
                zf.write(file_path, arcname=arcname)
                count += 1
        tmp_zip.replace(output_zip)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink(missing_ok=True)
    return count


def current_git_commit(repo_root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        )
        return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "desconocido"


def build_portable(
    output_zip: Path,
    python_version: str = DEFAULT_PYTHON_VERSION,
    python_sha256: str | None = None,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    use_cache: bool = True,
    verify_signatures: bool = True,
    repo_root: Path = REPO_ROOT,
) -> dict[str, object]:
    embed_zip, actual_sha256 = download_embeddable_python(
        version=python_version,
        cache_dir=cache_dir,
        expected_sha256=python_sha256,
        use_cache=use_cache,
    )

    with tempfile.TemporaryDirectory(prefix="truco-portable-build-") as tmp_dir:
        staging_root = Path(tmp_dir)
        pkg_dir = staging_root / PACKAGE_ROOT
        runtime_dir = pkg_dir / "runtime"
        app_dir = pkg_dir / "app"
        runtime_dir.mkdir(parents=True, exist_ok=True)
        app_dir.mkdir(parents=True, exist_ok=True)

        # 1. Extraer Python Embeddable oficial 64-bit
        with zipfile.ZipFile(embed_zip, "r") as zf:
            zf.extractall(runtime_dir)

        # 2. Verificar firma Authenticode (Windows)
        signatures: list[dict[str, str]] = []
        if verify_signatures:
            signatures = verify_authenticode_signatures(runtime_dir)

        # 3. Configurar python3XX._pth para importar ..\app
        pth_path = configure_pth(runtime_dir)

        # 4. Copiar únicamente archivos de producción de app/
        app_files = collect_app_files(repo_root)
        for src, rel in app_files:
            dst = app_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

        # 5. Generar lanzador doble clic y LEEME.txt
        write_crlf_file(pkg_dir / "Jugar Truco.cmd", LAUNCHER_CMD, encoding="utf-8")
        write_crlf_file(pkg_dir / "LEEME.txt", LEEME_TXT, encoding="utf-8-sig")

        # 6. Empaquetar ZIP final
        total_files = build_zip_from_dir(staging_root, output_zip)

    size_bytes = output_zip.stat().st_size
    return {
        "output_zip": str(output_zip),
        "size_bytes": size_bytes,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "total_files": total_files,
        "app_files": len(app_files),
        "python_version": python_version,
        "python_sha256": actual_sha256,
        "pth_file": pth_path.name,
        "signatures": signatures,
        "git_commit": current_git_commit(repo_root),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Genera el paquete portable para Windows 64-bit de truco-terminal."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Ruta del archivo ZIP a generar (por defecto: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--python-version",
        default=DEFAULT_PYTHON_VERSION,
        help=f"Versión oficial de Python Embeddable 64-bit (por defecto: {DEFAULT_PYTHON_VERSION})",
    )
    parser.add_argument(
        "--python-sha256",
        default=None,
        help="SHA256 esperado del ZIP embeddable (si se omite, usa el fijado o consulta .spdx.json)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=f"Carpeta de caché para el ZIP de Python Embeddable (por defecto: {DEFAULT_CACHE_DIR})",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Forzar descarga nueva del paquete Python Embeddable",
    )
    parser.add_argument(
        "--skip-signature-check",
        action="store_true",
        help="Omitir verificación de firma Authenticode (no recomendado)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    result = build_portable(
        output_zip=args.output.resolve(),
        python_version=args.python_version,
        python_sha256=args.python_sha256,
        cache_dir=args.cache_dir.resolve(),
        use_cache=not args.no_cache,
        verify_signatures=not args.skip_signature_check,
    )
    print("\nPaquete portable generado correctamente:")
    print(f"  Archivo   : {result['output_zip']}")
    print(f"  Tamaño    : {result['size_mb']} MB ({result['size_bytes']} bytes)")
    print(f"  Archivos  : {result['total_files']} totales ({result['app_files']} en app/)")
    print(f"  Python    : {result['python_version']} Embeddable 64-bit ({result['pth_file']})")
    print(f"  Commit    : {result['git_commit']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
