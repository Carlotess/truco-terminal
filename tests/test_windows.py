"""Tests específicos para la compatibilidad con Windows (sin emitir audio real)."""
import ctypes
import io
import os
import subprocess
import sys
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cartas_imagen as ci  # noqa: E402
import truco  # noqa: E402


class _FakeKernel32Consola:
    """Simula kernel32 para consola Windows (FILE_TYPE_CHAR) en pruebas unitarias."""

    def __init__(self, chunks, modo_inicial=0x0007, vt_in_ok=True, vt_out_ok=True,
                 eventos=None, fallar_read=False):
        self.chunks = list(chunks)
        self.modo = modo_inicial
        self.modo_out = 0x0003
        self.modos_aplicados = []
        self.vt_in_ok = vt_in_ok
        self.vt_out_ok = vt_out_ok
        self.eventos = list(eventos or [])
        self.fallar_read = fallar_read
        self.flushed = False

    def GetFileType(self, handle):
        return ci._WIN_FILE_TYPE_CHAR

    def GetConsoleMode(self, handle, mode_ptr):
        ptr = ctypes.cast(mode_ptr, ctypes.POINTER(ctypes.c_ulong))
        ptr[0] = self.modo if handle == 100 else self.modo_out
        return 1

    def SetConsoleMode(self, handle, mode):
        if handle == 100:
            if (mode & ci._WIN_ENABLE_VIRTUAL_TERMINAL_INPUT) and not self.vt_in_ok:
                return 0
            self.modos_aplicados.append(mode)
            self.modo = mode
            return 1
        if (mode & ci._WIN_ENABLE_VIRTUAL_TERMINAL_PROCESSING) and not self.vt_out_ok:
            return 0
        self.modo_out = mode
        return 1

    def WaitForSingleObject(self, handle, timeout_ms):
        if self.eventos or self.chunks or self.fallar_read:
            return ci._WIN_WAIT_OBJECT_0
        return 0x00000102  # WAIT_TIMEOUT

    def PeekConsoleInputW(self, handle, rec_ptr, length, count_ptr):
        cnt = ctypes.cast(count_ptr, ctypes.POINTER(ctypes.c_ulong))
        if self.eventos:
            ev_type, key_down, ch = self.eventos[0]
            _, rec_cls = ci._structs_windows()
            rec = ctypes.cast(rec_ptr, ctypes.POINTER(rec_cls)).contents
            rec.EventType = ev_type
            rec.KeyEvent.bKeyDown = key_down
            rec.KeyEvent.UnicodeChar = ch
            cnt[0] = 1
            return 1
        if self.chunks or self.fallar_read:
            _, rec_cls = ci._structs_windows()
            rec = ctypes.cast(rec_ptr, ctypes.POINTER(rec_cls)).contents
            rec.EventType = ci._WIN_KEY_EVENT
            rec.KeyEvent.bKeyDown = 1
            rec.KeyEvent.UnicodeChar = "\x1b"
            cnt[0] = 1
            return 1
        cnt[0] = 0
        return 1

    def ReadConsoleInputW(self, handle, rec_ptr, length, count_ptr):
        cnt = ctypes.cast(count_ptr, ctypes.POINTER(ctypes.c_ulong))
        if self.eventos:
            self.eventos.pop(0)
            cnt[0] = 1
        else:
            cnt[0] = 0
        return 1

    def ReadFile(self, handle, buf, size, read_ptr, overlapped):
        if self.fallar_read:
            raise OSError("error simulado en ReadFile")
        cnt = ctypes.cast(read_ptr, ctypes.POINTER(ctypes.c_ulong))
        if not self.chunks:
            cnt[0] = 0
            return 1
        data = self.chunks.pop(0)
        ctypes.memmove(buf, data, len(data))
        cnt[0] = len(data)
        return 1

    def FlushConsoleInputBuffer(self, handle):
        self.flushed = True
        self.chunks.clear()
        return 1


@unittest.skipUnless(os.name == "nt", "tests específicos de Windows")
class TestSondaVTWindows(unittest.TestCase):
    def test_pipe_vacio_y_cerrado_no_bloquean(self):
        r, w = os.pipe()
        try:
            os.close(w)
            w = None
            t0 = time.monotonic()
            self.assertEqual(ci._leer_respuesta_windows(r, espera=0.3), b"")
            self.assertLess(time.monotonic() - t0, 0.2)
        finally:
            os.close(r)
            if w is not None:
                os.close(w)

    def test_fd_invalido_devuelve_vacio(self):
        self.assertEqual(ci._leer_respuesta_windows(-1, espera=0.05), b"")

    def test_consola_simulada_lee_da1_drena_y_restaura_modo(self):
        # Incluye un evento FOCUS_EVENT previo (sin caracteres), DA1 y un byte rezagado
        fake = _FakeKernel32Consola(
            chunks=[b"\033[?62;4;22c", b"rezagado"],
            modo_inicial=0x0007,
            eventos=[(0x0010, 0, "\x00")],
        )
        with mock.patch("msvcrt.get_osfhandle", return_value=100), \
             mock.patch.object(ci, "_kernel32_windows", return_value=fake):
            resp = ci._leer_respuesta_windows(0, espera=0.2)
        self.assertEqual(resp, b"\033[?62;4;22c")
        self.assertEqual(fake.modo, 0x0007)                 # restaurado en finally
        self.assertTrue(fake.flushed)                       # drenado
        self.assertEqual(fake.chunks, [])                   # no quedaron bytes rezagados
        # El primer cambio de modo desactivó LINE_INPUT y ECHO_INPUT y activó VT_INPUT
        esperado = (0x0007 & ~(ci._WIN_ENABLE_LINE_INPUT | ci._WIN_ENABLE_ECHO_INPUT)) \
            | ci._WIN_ENABLE_VIRTUAL_TERMINAL_INPUT
        self.assertEqual(fake.modos_aplicados[0], esperado)

    def test_consola_restaura_modo_incluso_ante_oserror(self):
        fake = _FakeKernel32Consola(chunks=[], modo_inicial=0x0007, fallar_read=True)
        with mock.patch("msvcrt.get_osfhandle", return_value=100), \
             mock.patch.object(ci, "_kernel32_windows", return_value=fake):
            resp = ci._leer_respuesta_windows(0, espera=0.1)
        self.assertEqual(resp, b"")
        self.assertEqual(fake.modo, 0x0007)

    def test_detectar_sin_soporte_vt_usa_sixel_sin_imprimir_sonda(self):
        fake = _FakeKernel32Consola(chunks=[], vt_in_ok=False)
        salida = io.StringIO()
        with mock.patch("msvcrt.get_osfhandle", return_value=100), \
             mock.patch.object(ci, "_kernel32_windows", return_value=fake):
            modo, _ = ci.detectar(0, salida, {"TERM": "xterm-256color"})
        self.assertEqual(modo, "sixel")
        self.assertEqual(salida.getvalue(), "")             # no escribió basura VT

    def test_consultar_tamano_celda_csi16t(self):
        r, w = os.pipe()
        try:
            os.write(w, b"\033[6;24;12t")
            salida = io.StringIO()
            celda = ci.consultar_tamano_celda(r, salida, espera=0.2)
            self.assertEqual(celda, (12, 24))
            self.assertEqual(salida.getvalue(), "\033[16t")
        finally:
            os.close(r)
            os.close(w)

    def test_tamano_celda_get_current_console_font_ex(self):
        class FakeK32Font:
            def GetCurrentConsoleFontEx(self, handle, maximum, info_ptr):
                font_cls, _ = ci._structs_windows()
                info = ctypes.cast(info_ptr, ctypes.POINTER(font_cls)).contents
                info.dwFontSize.X = 10
                info.dwFontSize.Y = 20
                return 1

        with mock.patch("msvcrt.get_osfhandle", return_value=200), \
             mock.patch.object(ci, "_kernel32_windows", return_value=FakeK32Font()):
            self.assertEqual(ci.tamano_celda(1), (10, 20))


class TestCrearMotorYUTF8(unittest.TestCase):
    def test_crear_motor_fallback_a_sixel_si_detectar_falla(self):
        class TermConFallo(truco.Terminal):
            def __init__(self):
                super().__init__(io.StringIO(), io.StringIO())
                self.interactiva = True

            def celda(self):
                return (8, 17)

        t = TermConFallo()
        with mock.patch.object(ci, "detectar", side_effect=OSError("WinError 10038")):
            m = truco.crear_motor(t, "auto")
        self.assertIsNotNone(m)
        self.assertEqual(m.modo, "sixel")

    @unittest.skipUnless(os.name == "nt", "ruta Sixel de Windows")
    def test_crear_motor_sixel_usa_consultar_tamano_celda(self):
        class TermFake(truco.Terminal):
            def __init__(self):
                super().__init__(io.StringIO(), io.StringIO())
                self.interactiva = True
                self.entrada.fileno = lambda: 0

            def celda(self):
                return (9, 18)

        t = TermFake()
        with mock.patch.object(ci, "detectar", return_value=("sixel", "test")), \
             mock.patch.object(ci, "consultar_tamano_celda", return_value=(12, 24)):
            m = truco.crear_motor(t, "auto")
        self.assertEqual(m.modo, "sixel")
        self.assertEqual(m.celda, (12, 24))

    def test_configurar_utf8_reconfigura_flujos(self):
        llamadas = []

        class Flujo:
            def __init__(self, nombre, fallar=False):
                self.nombre = nombre
                self.fallar = fallar

            def reconfigure(self, **kw):
                if self.fallar:
                    raise OSError("no soportado")
                llamadas.append((self.nombre, kw))

        with mock.patch.object(sys, "stdin", Flujo("in")), \
             mock.patch.object(sys, "stdout", Flujo("out")), \
             mock.patch.object(sys, "stderr", Flujo("err", fallar=True)):
            truco._configurar_utf8()
        self.assertEqual(llamadas, [
            ("in", {"encoding": "utf-8", "errors": "replace"}),
            ("out", {"encoding": "utf-8", "errors": "replace"}),
        ])


@unittest.skipUnless(os.name == "nt", "tests específicos de Terminal Windows")
class TestTerminalWindows(unittest.TestCase):
    def test_enter_habilita_vt_y_restaurar_devuelve_modo_previo(self):
        class FakeK32Out:
            def __init__(self):
                self.modo = 0x0003
                self.secuencia = []

            def GetStdHandle(self, which):
                return 555

            def GetConsoleMode(self, handle, mode_ptr):
                ptr = ctypes.cast(mode_ptr, ctypes.POINTER(ctypes.c_ulong))
                ptr[0] = self.modo
                return 1

            def SetConsoleMode(self, handle, mode):
                self.secuencia.append(mode)
                self.modo = mode
                return 1

        fake = FakeK32Out()
        salida = io.StringIO()
        t = truco.Terminal(io.StringIO(), salida)
        t.interactiva = True
        with mock.patch.object(truco, "_kernel32_terminal_windows", return_value=fake):
            with t:
                self.assertTrue(t._vt_ok)
                self.assertEqual(fake.modo, 0x0003 | truco._WIN_ENABLE_VIRTUAL_TERMINAL_PROCESSING)
            # Al salir, el modo volvió al original y restaurar() es idempotente
            self.assertEqual(fake.modo, 0x0003)
            self.assertFalse(t._vt_ok)
            t.restaurar()
        self.assertEqual(fake.secuencia, [0x0007, 0x0003])
        self.assertIn("\033[?1049l", salida.getvalue())

    def test_despertar_desde_hilo_devuelve_redibujar(self):
        t = truco.Terminal(io.StringIO(), io.StringIO())
        t.interactiva = True
        t.tamano = lambda: (84, 45)
        fake_msvcrt = types.SimpleNamespace(kbhit=lambda: False, getwch=lambda: "")
        with mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}):
            hilo = threading.Thread(target=lambda: (time.sleep(0.03), t.despertar()))
            hilo.start()
            t0 = time.monotonic()
            tecla = t.leer_tecla()
            hilo.join()
        self.assertEqual(tecla, truco.REDIBUJAR)
        self.assertLess(time.monotonic() - t0, 0.5)

    def test_resize_en_vivo_devuelve_redibujar(self):
        tamanos = iter([(84, 45), (84, 45), (100, 50)])
        t = truco.Terminal(io.StringIO(), io.StringIO())
        t.interactiva = True
        t.tamano = lambda: next(tamanos, (100, 50))
        fake_msvcrt = types.SimpleNamespace(kbhit=lambda: False, getwch=lambda: "")
        with mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}):
            tecla = t.leer_tecla()
        self.assertEqual(tecla, truco.REDIBUJAR)
        self.assertEqual(t._ultimo_tamano, (100, 50))

    def test_esc_drena_secuencia_y_devuelve_vacio(self):
        cola = ["\x1b", "[", "A"]
        fake_msvcrt = types.SimpleNamespace(
            kbhit=lambda: bool(cola),
            getwch=lambda: cola.pop(0),
        )
        t = truco.Terminal(io.StringIO(), io.StringIO())
        t.interactiva = True
        t.tamano = lambda: (84, 45)
        with mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}):
            self.assertEqual(t.leer_tecla(), "")
            self.assertEqual(cola, [])                      # drenó '[' y 'A'

            # Tecla especial (\xe0 + código)
            cola[:] = ["\xe0", "H"]
            self.assertEqual(t.leer_tecla(), "")
            self.assertEqual(cola, [])

            # Enter y letra minúscula
            cola[:] = ["\r"]
            self.assertEqual(t.leer_tecla(), "\n")
            cola[:] = ["v"]
            self.assertEqual(t.leer_tecla(), "V")

            # Ctrl-C
            cola[:] = ["\x03"]
            with self.assertRaises(KeyboardInterrupt):
                t.leer_tecla()

    def test_flechas_extendidas_ucrt_con_kbhit_falso_tras_prefijo(self):
        """Reproduce el bug real de UCRT en Windows: kbhit() devuelve False justo después
        de leer '\\xe0'/'\\x00', pero getwch() entrega el segundo código ('H'/'P'/'K'/'M')."""
        pendientes = []

        def fake_kbhit():
            return bool(pendientes) and pendientes[0][0]

        def fake_getwch():
            return pendientes.pop(0)[1]

        fake_msvcrt = types.SimpleNamespace(kbhit=fake_kbhit, getwch=fake_getwch)
        t = truco.Terminal(io.StringIO(), io.StringIO())
        t.interactiva = True
        t.tamano = lambda: (84, 45)
        esperadas = {
            "H": truco.ARRIBA,
            "P": truco.ABAJO,
            "K": truco.IZQUIERDA,
            "M": truco.DERECHA,
        }
        with mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}):
            for prefijo in ("\xe0", "\x00"):
                for codigo, esperado in esperadas.items():
                    pendientes[:] = [(True, prefijo), (False, codigo)]
                    self.assertEqual(t.leer_tecla(flechas=True), esperado, (prefijo, codigo))
                    self.assertEqual(pendientes, [])
            # Con flechas=False también consume el segundo código (no filtra 'M' como Mazo)
            pendientes[:] = [(True, "\xe0"), (False, "M")]
            self.assertEqual(t.leer_tecla(flechas=False), "")
            self.assertEqual(pendientes, [])

    def test_secuencias_vt_cuatro_flechas_y_esc_solo(self):
        cola = []
        fake_msvcrt = types.SimpleNamespace(
            kbhit=lambda: bool(cola),
            getwch=lambda: cola.pop(0),
        )
        t = truco.Terminal(io.StringIO(), io.StringIO())
        t.interactiva = True
        t.tamano = lambda: (84, 45)
        with mock.patch.dict(sys.modules, {"msvcrt": fake_msvcrt}):
            for seq, esperado in (
                (["\x1b", "[", "A"], truco.ARRIBA),
                (["\x1b", "[", "B"], truco.ABAJO),
                (["\x1b", "[", "C"], truco.DERECHA),
                (["\x1b", "[", "D"], truco.IZQUIERDA),
                (["\x1b", "O", "C"], truco.DERECHA),
                (["\x1b", "O", "D"], truco.IZQUIERDA),
                (["\x1b"], truco.ESC),
            ):
                cola[:] = seq
                self.assertEqual(t.leer_tecla(flechas=True), esperado, seq)
                self.assertEqual(cola, [])


@unittest.skipUnless(os.name == "nt", "tests específicos de audio Windows")
class TestAudioWindows(unittest.TestCase):
    def test_voces_modos_de_reproductor_y_cola_defecto(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TRUCO_VOZ_COLA", None)
            v_auto = truco.Voces(reproductor="auto", log=None)
            self.assertTrue(v_auto._windows)
            self.assertTrue(v_auto.disponible)
            self.assertEqual(v_auto.nombre_reproductor, "winsound")
            self.assertEqual(v_auto.cola_silencio, 0.05)

            v_win = truco.Voces(reproductor="winsound", log=None)
            self.assertTrue(v_win._windows)
            self.assertTrue(v_win.disponible)

            v_none = truco.Voces(reproductor=None, log=None)
            self.assertFalse(v_none._windows)
            self.assertFalse(v_none.disponible)
            self.assertEqual(v_none.nombre_reproductor, "(ninguno)")

        with mock.patch("shutil.which", return_value="C:\\bin\\ffplay.exe"):
            v_ff = truco.Voces(reproductor="ffplay", log=None)
        self.assertFalse(v_ff._windows)
        self.assertTrue(v_ff.disponible)
        self.assertEqual(v_ff.reproductor[0], "ffplay")

    def test_voces_y_efectos_con_mock_de_winsound(self):
        llamadas = []

        def fake_play(ruta, flags):
            llamadas.append((ruta, flags))

        fake_winsound = types.SimpleNamespace(
            PlaySound=fake_play,
            SND_FILENAME=0x20000,
            SND_NODEFAULT=0x2,
        )
        with mock.patch.dict(sys.modules, {"winsound": fake_winsound}):
            v = truco.Voces(reproductor="winsound", log=None)
            rc, err, util, total = v.reproducir([v.ruta("J", "truco")])
            self.assertEqual((rc, err), (0, ""))
            self.assertGreater(util, 0.1)
            self.assertGreaterEqual(total, util)
            self.assertEqual(len(llamadas), 1)
            self.assertEqual(llamadas[0][1], fake_winsound.SND_FILENAME | fake_winsound.SND_NODEFAULT)

            v.callar()
            self.assertEqual(llamadas[-1], (None, 0))

            # Efectos: devuelve duración real y respeta v.ocupado y el lock
            e = truco.Efectos(v)
            rc, err, dur_u, dur_t = e.reproducir("desliz_real3_1")
            self.assertEqual((rc, err), (0, ""))
            self.assertGreater(dur_u, 0.1)
            self.assertAlmostEqual(dur_u, dur_t, delta=0.001)

            llamadas.clear()
            v._ocupado.set()
            self.assertEqual(e.reproducir("desliz_real3_1"), (0, "", 0.0, 0.0))
            self.assertEqual(llamadas, [])
            v._ocupado.clear()

            with truco._WINSOUND_LOCK:
                self.assertEqual(e.reproducir("desliz_real3_1"), (0, "", 0.0, 0.0))
            self.assertEqual(llamadas, [])

            e.callar()
            self.assertEqual(llamadas[-1], (None, 0))

    def test_callar_protegido_contra_runtime_error_de_winsound(self):
        fake_winsound = types.SimpleNamespace(
            PlaySound=mock.Mock(side_effect=RuntimeError("sin dispositivo")),
            SND_FILENAME=0x20000,
            SND_NODEFAULT=0x2,
        )
        with mock.patch.dict(sys.modules, {"winsound": fake_winsound}):
            v = truco.Voces(reproductor="winsound", log=None)
            e = truco.Efectos(v)
            v.callar()
            e.callar()
            self.assertEqual(fake_winsound.PlaySound.call_count, 2)

    def test_reproductor_externo_en_windows_usa_create_new_process_group(self):
        kwargs = truco._popen_audio_kwargs()
        self.assertEqual(kwargs, {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP})

    def test_probar_voces_oculta_vars_linux_en_windows(self):
        buf = io.StringIO()
        v = truco.Voces(reproductor=None, log=None)
        rc = truco.probar_voces(v, salida=buf)
        salida = buf.getvalue()
        self.assertEqual(rc, 1)
        for var in ("XDG_RUNTIME_DIR", "PIPEWIRE_RUNTIME_DIR", "PULSE_SERVER"):
            self.assertNotIn(var, salida)


if __name__ == "__main__":
    unittest.main()
