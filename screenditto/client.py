"""
screenditto/client.py — Importable PyQt6 ScreenDitto mirror client.

"""

import socket
import struct
import threading
import time
import os

# Android Keycodes
AKEYCODE_HOME       = 3
AKEYCODE_BACK       = 4
AKEYCODE_DPAD_UP    = 19
AKEYCODE_DPAD_DOWN  = 20
AKEYCODE_DPAD_LEFT  = 21
AKEYCODE_DPAD_RIGHT = 22
AKEYCODE_VOLUME_UP  = 24
AKEYCODE_VOLUME_DOWN = 25
AKEYCODE_POWER      = 26
AKEYCODE_SPACE      = 62
AKEYCODE_ENTER      = 66
AKEYCODE_DEL        = 67
AKEYCODE_TAB        = 61
AKEYCODE_ESCAPE     = 111

WINDOW_TITLE = "Oshaport - ScreenDitto"
LISTEN_HOST  = "0.0.0.0"
master_clock_base = 0.0

# ── Low-level helpers ─────────────────────────────────────────────────────────

class BufferedReader:
    def __init__(self, sock: socket.socket, chunk_size: int = 65536):
        self.sock = sock
        self.chunk_size = chunk_size
        self.buf = bytearray()

    def read_exact(self, n: int) -> bytes:
        while len(self.buf) < n:
            try:
                chunk = self.sock.recv(self.chunk_size)
            except OSError:
                raise EOFError("connection closed")
            if not chunk:
                raise EOFError("connection closed")
            self.buf.extend(chunk)
        data = self.buf[:n]
        del self.buf[:n]
        return bytes(data)


def iter_packets(sock: socket.socket):
    """
    Yield (is_config: bool, pts: int, data: bytes) for every scrcpy v3 packet.
    Each packet has a 12-byte header: 8-byte PTS flags + 4-byte payload size.
    """
    reader = BufferedReader(sock)
    while True:
        hdr = reader.read_exact(12)
        pts_flags, size = struct.unpack(">QI", hdr)
        is_config = (pts_flags & (1 << 63)) != 0
        pts       = pts_flags & 0x3FFF_FFFF_FFFF_FFFF
        data = reader.read_exact(size)
        yield is_config, pts, data


def run_audio(audio_sock: socket.socket):
    """Play raw scrcpy PCM (48 kHz, stereo, int16) via sounddevice."""
    try:
        import sounddevice as sd
        import queue
    except ImportError:
        print("[ScreenDitto] sounddevice not installed — audio disabled.")
        return

    q = queue.Queue(maxsize=50)

    def callback(outdata, frames, time, status):
        bytes_needed = len(outdata)
        bytes_read = 0
        while bytes_needed > 0:
            if not hasattr(callback, 'rem') or not callback.rem:
                try:
                    callback.rem = q.get_nowait()
                except queue.Empty:
                    outdata[bytes_read:] = b'\x00' * bytes_needed
                    break
            
            chunk = callback.rem[:bytes_needed]
            outdata[bytes_read:bytes_read+len(chunk)] = chunk
            callback.rem = callback.rem[len(chunk):]
            bytes_needed -= len(chunk)
            bytes_read += len(chunk)

    callback.rem = b''

    stream = sd.RawOutputStream(samplerate=48000, channels=2, dtype="int16", latency="low", callback=callback)
    stream.start()
    print("[ScreenDitto] Audio stream started.")
    
    global master_clock_base
    master_clock_base = 0.0
    
    try:
        for is_config, pts, data in iter_packets(audio_sock):
            if is_config or not data:
                continue
                
            if master_clock_base == 0.0:
                master_clock_base = time.perf_counter() - (pts / 1000000.0)
                
            try:
                # Drop frames if queue is full to maintain sync
                q.put_nowait(data)
            except queue.Full:
                pass
    except EOFError:
        pass
    except Exception as exc:
        print(f"[ScreenDitto] Audio error: {exc}")
    finally:
        stream.stop()
        stream.close()


# ── Qt Components ─────────────────────────────────────────────────────────────

def _build_qt_components():
    """
    Import and return Qt classes. Called lazily so the import doesn't fail
    at module load time if PyQt6 is somehow missing.
    """
    from PyQt6.QtCore import QThread, pyqtSignal, Qt, QRect
    from PyQt6.QtGui  import QImage, QPainter
    from PyQt6.QtWidgets import QWidget
    try:
        import av
        import numpy as np
    except ImportError as exc:
        raise ImportError(f"Missing dependency for ScreenDitto: {exc}") from exc
    return av, np, QThread, pyqtSignal, Qt, QRect, QImage, QPainter, QWidget


class VideoDecoderThread:
    """
    Wraps a QThread that decodes H.264 packets from video_sock and emits YUV planes.
    Call .start() once, .stop() to shut down.
    """

    def __init__(self, video_sock: socket.socket, on_frame, on_finished):
        """
        Args:
            video_sock:   Connected socket delivering scrcpy video stream.
            on_frame:     Callable(y, u, v, w, h, strides) — called from the decoder thread.
            on_finished:  Callable() — called when stream ends.
        """
        self._sock       = video_sock
        self._on_frame   = on_frame
        self._on_finished = on_finished
        self._thread: threading.Thread | None = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        try:
            self._sock.close()
        except Exception:
            pass

    def _run(self):
        try:
            import av
            import numpy as np
        except ImportError as exc:
            print(f"[ScreenDitto] Missing dep: {exc}")
            self._on_finished()
            return

        using_hw = False
        try:
            _probe = av.CodecContext.create("h264_qsv", "r")
            _probe.open()
            del _probe
            using_hw = True
            print("[ScreenDitto] Using Hardware Decoding (h264_qsv / Intel Quick Sync)")
        except Exception as e:
            print(f"[ScreenDitto] h264_qsv unavailable ({e}), falling back to software h264")

        def _make_sw_codec(extradata: bytes | None = None):
            c = av.CodecContext.create("h264", "r")
            c.options = {"flags": "low_delay"}
            if extradata:
                c.extradata = extradata
            print("[ScreenDitto] Using Software Decoding (h264) + Zero-Copy OpenGL")
            return c

        def _make_hw_codec():
            c = av.CodecContext.create("h264_qsv", "r")
            # NOTE: do NOT set low_delay or extradata — QSV ignores extradata and
            # low_delay causes silent frame drops on Intel QSV
            c.open()
            print("[ScreenDitto] QSV codec opened OK")
            return c

        # ── Inside VideoDecoderThread._run() ─────────────────────────────────────────

        codec = None
        extradata_buf: bytes | None = None
        first_idr_done = False
        last_idr_raw: bytes | None = None

        try:
            for is_config, pts, data in iter_packets(self._sock):
                # ── Config packet: store SPS/PPS, (re)init codec ──────────────
                if is_config:
                    extradata_buf = data
                    print(f"[ScreenDitto] Config packet stored ({len(data)} bytes)")
                    try:
                        codec = _make_hw_codec() if using_hw else _make_sw_codec(extradata_buf)
                    except Exception as exc:
                        print(f"[ScreenDitto] Codec init failed ({exc}), falling back to software")
                        using_hw = False
                        codec = _make_sw_codec(extradata_buf)
                    first_idr_done = False
                    continue

                # ── No config seen yet: create codec now and try anyway ───────
                # Some encoders (especially QSV) inline SPS/PPS in the first IDR.
                if codec is None:
                    print("[ScreenDitto] No config packet seen — creating codec on first data packet")
                    try:
                        codec = _make_hw_codec() if using_hw else _make_sw_codec(None)
                    except Exception as exc:
                        print(f"[ScreenDitto] Codec init failed ({exc}), falling back to software")
                        using_hw = False
                        codec = _make_sw_codec(None)

                # ── For QSV, prepend stored SPS/PPS to first IDR if we have it ─
                raw = data
                if using_hw and not first_idr_done and extradata_buf:
                    raw = extradata_buf + data
                    first_idr_done = True
                    last_idr_raw = raw
                    print(f"[ScreenDitto] Prepended SPS/PPS to first IDR "
                        f"({len(extradata_buf)}+{len(data)} bytes)")

                # ... rest of decode loop unchanged ...

                pkt = av.Packet(raw)
                pkt.pts = pts

                try:
                    frames = codec.decode(pkt)
                except Exception as exc:
                    if using_hw:
                        print(f"[ScreenDitto] QSV decode error ({exc}), "
                              f"switching to software h264")
                        using_hw = False
                        codec = _make_sw_codec(extradata_buf)
                        first_idr_done = False
                        # ── Replay saved IDR into new codec ──────────────────
                        if last_idr_raw:
                            try:
                                replay_pkt = av.Packet(last_idr_raw)
                                replay_pkt.pts = pts
                                codec.decode(replay_pkt)   # warm up; frames discarded
                            except Exception as replay_exc:
                                print(f"[ScreenDitto] IDR replay failed: {replay_exc}")
                    else:
                        print(f"[ScreenDitto] Packet decode failed: {exc}")
                    continue

                for frame in frames:
                    # ... (unchanged) ...

                    if frame.format.name not in ("yuv420p", "nv12"):
                        try:
                            frame = frame.reformat(format="yuv420p")
                        except Exception as reformat_exc:
                            print(f"[ScreenDitto] reformat failed: {reformat_exc} "
                                f"(format was '{frame.format.name}')")
                            if using_hw:
                                print("[ScreenDitto] Switching to software after reformat failure")
                                using_hw = False
                                codec = _make_sw_codec(extradata_buf)
                                first_idr_done = False
                                if last_idr_raw:
                                    try:
                                        replay_pkt = av.Packet(last_idr_raw)
                                        replay_pkt.pts = pts
                                        codec.decode(replay_pkt)
                                    except Exception as replay_exc:
                                        print(f"[ScreenDitto] IDR replay failed: {replay_exc}")
                            continue

                    self._on_frame(frame)

        except EOFError:
            pass
        except Exception as exc:
            if isinstance(exc, RuntimeError) and "has been deleted" in str(exc):
                pass
            else:
                print(f"[ScreenDitto] Decoder error: {exc}")
        finally:
            self._on_finished()


class MirrorWindow:
    """
    A PyQt6 QOpenGLWidget that displays the scrcpy video stream and sends
    touch/keyboard events back via control_sock.

    Must be created and shown on the Qt main thread.
    """

    def __init__(self, control_sock: socket.socket, on_closed):
        """
        Args:
            control_sock: Connected socket for scrcpy control messages.
            on_closed:    Callable() invoked when the window is closed.
        """
        from PyQt6.QtCore import Qt, QRect
        from PyQt6.QtGui  import QImage, QPainter, QIcon
        from PyQt6.QtWidgets import QWidget
        from PyQt6.QtOpenGLWidgets import QOpenGLWidget
        from PyQt6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture, QOpenGLPixelTransferOptions

        self._ctrl   = control_sock
        self._closed_cb = on_closed

        class _Window(QOpenGLWidget):
            def __init__(inner, parent=None):
                super().__init__(parent)
                inner.setWindowTitle(WINDOW_TITLE)
                
                # Set Window Icon
                icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "logo.png")
                if os.path.exists(icon_path):
                    inner.setWindowIcon(QIcon(icon_path))
                
                inner.setMinimumSize(270, 480)
                inner.resize(405, 720)
                inner.is_mouse_down = False
                inner.setMouseTracking(True)
                inner.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                inner.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

                inner._frame = None
                inner._w = 0
                inner._h = 0
                inner._strides = (0, 0, 0)
                inner._sizes = ((0, 0), (0, 0), (0, 0))
                
                inner._program = None
                inner._tex_y = None
                inner._tex_u = None
                inner._tex_v = None
                inner._is_nv12 = False
                inner._tex_uv  = None
                inner._needs_reinit = False

                inner.KEYMAP = {
                    Qt.Key.Key_Backspace: AKEYCODE_DEL,
                    Qt.Key.Key_Return:    AKEYCODE_ENTER,
                    Qt.Key.Key_Enter:     AKEYCODE_ENTER,
                    Qt.Key.Key_Space:     AKEYCODE_SPACE,
                    Qt.Key.Key_Escape:    AKEYCODE_ESCAPE,
                    Qt.Key.Key_Tab:       AKEYCODE_TAB,
                    Qt.Key.Key_Up:        AKEYCODE_DPAD_UP,
                    Qt.Key.Key_Down:      AKEYCODE_DPAD_DOWN,
                    Qt.Key.Key_Left:      AKEYCODE_DPAD_LEFT,
                    Qt.Key.Key_Right:     AKEYCODE_DPAD_RIGHT,
                    Qt.Key.Key_Home:      AKEYCODE_HOME,
                    Qt.Key.Key_PageUp:    AKEYCODE_VOLUME_UP,
                    Qt.Key.Key_PageDown:  AKEYCODE_VOLUME_DOWN,
                }
                for i in range(26):
                    k = getattr(Qt.Key, f"Key_{chr(65+i)}", None)
                    if k:
                        inner.KEYMAP[k] = 29 + i
                for i in range(10):
                    k = getattr(Qt.Key, f"Key_{i}", None)
                    if k:
                        inner.KEYMAP[k] = 7 + i

            def initializeGL(inner):
                vsrc = """
                attribute vec4 vertexIn;
                attribute vec2 textureIn;
                varying vec2 textureOut;
                void main() {
                    gl_Position = vertexIn;
                    textureOut = textureIn;
                }
                """
                fsrc = """
                varying vec2 textureOut;
                uniform sampler2D tex_y;
                uniform sampler2D tex_uv;   /* nv12: interleaved UV */
                uniform sampler2D tex_u;    /* yuv420p: separate U  */
                uniform sampler2D tex_v;    /* yuv420p: separate V  */
                uniform int is_nv12;

                void main() {
                    float y = texture2D(tex_y, textureOut).r - 0.062745;
                    float u, v;
                    if (is_nv12 != 0) {
                        vec2 uv = texture2D(tex_uv, textureOut).rg;
                        u = uv.r - 0.5;
                        v = uv.g - 0.5;
                    } else {
                        u = texture2D(tex_u, textureOut).r - 0.5;
                        v = texture2D(tex_v, textureOut).r - 0.5;
                    }
                    vec3 rgb;
                    rgb.r = 1.16438 * y + 1.79274 * v;
                    rgb.g = 1.16438 * y - 0.21325 * u - 0.53291 * v;
                    rgb.b = 1.16438 * y + 2.11240 * u;
                    gl_FragColor = vec4(rgb, 1.0);
                }
                """
                inner._program = QOpenGLShaderProgram()
                inner._program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vsrc)
                inner._program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fsrc)
                inner._program.link()

            def _init_textures(inner):
                if inner._tex_y is not None:
                    inner._tex_y.destroy()
                    if inner._tex_uv is not None:
                        inner._tex_uv.destroy()
                        inner._tex_uv = None
                    else:
                        inner._tex_u.destroy()
                        inner._tex_v.destroy()

                def make_tex(w, h, fmt):
                    t = QOpenGLTexture(QOpenGLTexture.Target.Target2D)
                    t.create()
                    t.setSize(w, h)
                    t.setFormat(fmt)
                    t.setMinMagFilters(QOpenGLTexture.Filter.Linear, QOpenGLTexture.Filter.Linear)
                    t.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
                    t.allocateStorage()
                    return t

                inner._tex_y = make_tex(inner._sizes[0][0], inner._sizes[0][1],
                                        QOpenGLTexture.TextureFormat.R8_UNorm)
                if inner._is_nv12:
                    inner._tex_uv = make_tex(inner._sizes[1][0], inner._sizes[1][1],
                                            QOpenGLTexture.TextureFormat.RG8_UNorm)
                    inner._tex_u = None
                    inner._tex_v = None
                else:
                    inner._tex_uv = None
                    inner._tex_u = make_tex(inner._sizes[1][0], inner._sizes[1][1],
                                            QOpenGLTexture.TextureFormat.R8_UNorm)
                    inner._tex_v = make_tex(inner._sizes[2][0], inner._sizes[2][1],
                                            QOpenGLTexture.TextureFormat.R8_UNorm)

            def paintGL(inner):
                try:
                    if not inner._w or not inner._program or inner._frame is None:
                        return

                    if inner._tex_y is None or inner._needs_reinit:
                        if inner._tex_y is None:
                            win_h = min(800, inner._h)
                            win_w = int(inner._w * (win_h / inner._h))
                            inner.resize(win_w, win_h)
                        inner._init_textures()
                        inner._needs_reinit = False

                    import OpenGL.GL as gl
                    gl.glClearColor(0, 0, 0, 1)
                    gl.glClear(gl.GL_COLOR_BUFFER_BIT)

                    win_w = int(inner.width()  * inner.devicePixelRatioF())
                    win_h = int(inner.height() * inner.devicePixelRatioF())
                    scale  = min(win_w / inner._w, win_h / inner._h)
                    draw_w = int(inner._w * scale)
                    draw_h = int(inner._h * scale)
                    gl.glViewport((win_w - draw_w) // 2, (win_h - draw_h) // 2, draw_w, draw_h)

                    from PyQt6.QtOpenGL import QOpenGLTexture

                    def upload(tex, plane_idx, pix_fmt, unit):
                        tex.bind(unit)
                        row_len = inner._frame.planes[plane_idx].line_size
                        # NV12 UV plane: line_size is in bytes (interleaved U+V),
                        # but GL_UNPACK_ROW_LENGTH counts RG *texels* — each is 2 bytes.
                        if inner._is_nv12 and plane_idx == 1:
                            row_len //= 2
                        gl.glPixelStorei(gl.GL_UNPACK_ROW_LENGTH, row_len)
                        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)
                        tex.setData(pix_fmt, QOpenGLTexture.PixelType.UInt8,
                                    memoryview(inner._frame.planes[plane_idx]))

                    upload(inner._tex_y, 0, QOpenGLTexture.PixelFormat.Red, 0)

                    inner._program.bind()
                    inner._program.setUniformValue("tex_y", 0)
                    inner._program.setUniformValue("is_nv12", 1 if inner._is_nv12 else 0)

                    if inner._is_nv12:
                        upload(inner._tex_uv, 1, QOpenGLTexture.PixelFormat.RG, 1)
                        inner._program.setUniformValue("tex_uv", 1)
                    else:
                        upload(inner._tex_u, 1, QOpenGLTexture.PixelFormat.Red, 1)
                        upload(inner._tex_v, 2, QOpenGLTexture.PixelFormat.Red, 2)
                        inner._program.setUniformValue("tex_u", 1)
                        inner._program.setUniformValue("tex_v", 2)

                    vertices  = ((-1,-1),(1,-1),(-1,1),(1,1))
                    texCoords = ((0,1),(1,1),(0,0),(1,0))
                    inner._program.enableAttributeArray("vertexIn")
                    inner._program.enableAttributeArray("textureIn")
                    inner._program.setAttributeArray("vertexIn",  vertices)
                    inner._program.setAttributeArray("textureIn", texCoords)
                    gl.glDrawArrays(gl.GL_TRIANGLE_STRIP, 0, 4)
                    inner._program.disableAttributeArray("vertexIn")
                    inner._program.disableAttributeArray("textureIn")

                except Exception as exc:
                    print(f"[ScreenDitto] paintGL error: {exc}")
                finally:
                    inner._program.release()

            def _send_touch(inner, action: int, pos):
                ctrl = control_sock
                if not ctrl or not inner._w:
                    return
                win_w = inner.width()
                win_h = inner.height()
                scale = min(win_w / inner._w, win_h / inner._h)
                draw_w = inner._w * scale
                draw_h = inner._h * scale
                ox = (win_w - draw_w) / 2
                oy = (win_h - draw_h) / 2
                
                mx = (pos.x() - ox) / max(1, draw_w) * inner._w
                my = (pos.y() - oy) / max(1, draw_h) * inner._h
                
                x = int(max(0, min(mx, inner._w - 1)))
                y = int(max(0, min(my, inner._h - 1)))
                pressure = 0xFFFF if action != 1 else 0
                buttons  = 1     if action != 1 else 0
                pkt = struct.pack(">BBQIIHHHIi", 2, action,
                                  0xFFFFFFFFFFFFFFFF,
                                  x, y, inner._w, inner._h,
                                  pressure, 1, buttons)
                try:
                    ctrl.sendall(pkt)
                except Exception:
                    pass

            def _get_meta(inner, event):
                from PyQt6.QtCore import Qt
                meta = 0
                mods = event.modifiers()
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    meta |= 1
                if mods & Qt.KeyboardModifier.AltModifier:
                    meta |= 2
                if mods & Qt.KeyboardModifier.ControlModifier:
                    meta |= 4096
                return meta

            def _send_key(inner, keycode: int, action: int, meta: int = 0):
                ctrl = control_sock
                if not ctrl:
                    return
                pkt = struct.pack(">BBIII", 0, action, keycode, 0, meta)
                try:
                    ctrl.sendall(pkt)
                except Exception:
                    pass

            def mousePressEvent(inner, event):
                from PyQt6.QtCore import Qt
                if event.button() == Qt.MouseButton.LeftButton:
                    inner.is_mouse_down = True
                    inner._send_touch(0, event.position())
                elif event.button() == Qt.MouseButton.RightButton:
                    inner._send_key(AKEYCODE_BACK, 0)
                    inner._send_key(AKEYCODE_BACK, 1)
                elif event.button() == Qt.MouseButton.MiddleButton:
                    inner._send_key(AKEYCODE_HOME, 0)
                    inner._send_key(AKEYCODE_HOME, 1)

            def mouseReleaseEvent(inner, event):
                from PyQt6.QtCore import Qt
                if event.button() == Qt.MouseButton.LeftButton:
                    inner.is_mouse_down = False
                    inner._send_touch(1, event.position())

            def mouseMoveEvent(inner, event):
                if inner.is_mouse_down:
                    inner._send_touch(2, event.position())

            def wheelEvent(inner, event):
                ctrl = control_sock
                if not ctrl or not inner._w:
                    return
                
                pos = event.position()
                win_w = inner.width()
                win_h = inner.height()
                scale = min(win_w / inner._w, win_h / inner._h)
                draw_w = inner._w * scale
                draw_h = inner._h * scale
                ox = (win_w - draw_w) / 2
                oy = (win_h - draw_h) / 2

                mx = (pos.x() - ox) / max(1, draw_w) * inner._w
                my = (pos.y() - oy) / max(1, draw_h) * inner._h
                x = int(max(0, min(mx, inner._w - 1)))
                y = int(max(0, min(my, inner._h - 1)))
                
                h_scroll = event.angleDelta().x() / 120.0
                v_scroll = event.angleDelta().y() / 120.0
                if h_scroll == 0.0 and v_scroll == 0.0:
                    return
                
                h_fixed = int(max(-1.0, min(1.0, h_scroll / 16.0)) * 0x7FFF)
                v_fixed = int(max(-1.0, min(1.0, v_scroll / 16.0)) * 0x7FFF)

                pkt = struct.pack(">BIIHHhhI", 3, x, y, inner._w, inner._h, h_fixed, v_fixed, 0)
                try:
                    ctrl.sendall(pkt)
                except Exception:
                    pass

            def keyPressEvent(inner, event):
                from PyQt6.QtCore import Qt
                if event.key() == Qt.Key.Key_Q:
                    inner.close()
                elif event.key() in inner.KEYMAP:
                    inner._send_key(inner.KEYMAP[event.key()], 0, inner._get_meta(event))

            def keyReleaseEvent(inner, event):
                if event.key() in inner.KEYMAP:
                    inner._send_key(inner.KEYMAP[event.key()], 1, inner._get_meta(event))

            def closeEvent(inner, event):
                on_closed()
                event.accept()

        self._widget = _Window()

    @property
    def widget(self):
        return self._widget

    def show(self):
        self._widget.show()
        self._widget.raise_()
        self._widget.activateWindow()

    def update_frame(self, frame):
        from PyQt6.QtCore import QMetaObject, Qt

        self._widget._frame   = frame
        w, h = frame.width, frame.height
        is_nv12 = frame.format.name == "nv12"

        sizes = ((frame.planes[0].width, frame.planes[0].height),
                (frame.planes[1].width, frame.planes[1].height),
                (frame.planes[2].width, frame.planes[2].height) if not is_nv12 else (0, 0))

        if (self._widget._w != w or self._widget._h != h
                or self._widget._is_nv12 != is_nv12
                or getattr(self._widget, '_sizes', None) != sizes):
            self._widget._w      = w
            self._widget._h      = h
            self._widget._sizes  = sizes
            self._widget._is_nv12 = is_nv12
            self._widget._needs_reinit = True

        QMetaObject.invokeMethod(self._widget, "update",
                                Qt.ConnectionType.QueuedConnection)


# ── Connection acceptor ───────────────────────────────────────────────────────

def accept_connections(
    port: int,
    use_audio: bool = True,
    timeout: int = 30,
) -> tuple[socket.socket, socket.socket, socket.socket | None]:
    """
    Listen on port and sequentially accept the video, audio (optional),
    and control sockets. Returns (video_sock, control_sock, audio_sock|None).
    """
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((LISTEN_HOST, port))
    srv.listen(5)
    srv.settimeout(timeout)
    print(f"[ScreenDitto] Waiting for device on :{port} (timeout={timeout}s)…")

    video_conn, _ = srv.accept()
    video_conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    print("[ScreenDitto] Video connected.")

    if use_audio:
        audio_conn, _ = srv.accept()
        audio_conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        print("[ScreenDitto] Audio connected.")
    else:
        audio_conn = None

    ctrl_conn, _ = srv.accept()
    ctrl_conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    print("[ScreenDitto] Control connected.")

    # Drain any extra connections (e.g. unexpected streams)
    def _drain():
        srv.settimeout(2)
        try:
            while True:
                extra, _ = srv.accept()
                extra.close()
        except Exception:
            pass
        srv.close()

    threading.Thread(target=_drain, daemon=True).start()
    return video_conn, ctrl_conn, audio_conn
