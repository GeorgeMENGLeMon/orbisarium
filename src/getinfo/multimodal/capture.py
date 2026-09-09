from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse
from urllib.request import urlopen

from getinfo.multimodal.raster import decode_raster_dimensions

if TYPE_CHECKING:
    from getinfo.multimodal.models import (
        ArtifactCandidate,
        ReviewContextBinding,
        ScreenshotRecord,
    )


CAPTURE_TOOL = "chromium-headless"
REPORT_VIEWPORT = (1200, 1600)
MAX_REPORT_SEGMENTS = 8
MAX_REPORT_DOCUMENT_HEIGHT = REPORT_VIEWPORT[1] * MAX_REPORT_SEGMENTS
MIN_GRAPH_VIEWPORT = (640, 360)
MAX_VIEWPORT = 4096
MARKDOWN_CAPTURE_RECIPE = "markdown-live-document-chromium-v6"
HTML_CAPTURE_RECIPE = "html-live-document-chromium-v6"
SVG_CAPTURE_RECIPE = "svg-direct-file-chromium-v2"

_RECIPE_BY_MEDIA_TYPE = {
    "text/markdown": MARKDOWN_CAPTURE_RECIPE,
    "text/html": HTML_CAPTURE_RECIPE,
    "image/svg+xml": SVG_CAPTURE_RECIPE,
}
_SUFFIX_BY_MEDIA_TYPE = {
    "text/markdown": ".md",
    "text/html": ".html",
    "image/svg+xml": ".svg",
}
_CAPTURE_CACHE: dict[tuple[str, str, str, int, int, str], bytes] = {}
_REPORT_CAPTURE_CACHE: dict[
    tuple[str, str, str, int, int, str],
    tuple[tuple[CaptureSegmentOutput, ...], int, int],
] = {}
_VERSION_CACHE: dict[str, str] = {}
_SVG_DYNAMIC_TAGS = {
    "animate",
    "animateMotion",
    "animateTransform",
    "discard",
    "foreignObject",
    "script",
    "set",
}
_SVG_PAINT_EFFECT_TAGS = {"clipPath", "filter", "mask"}
_SVG_PAINT_EFFECT_ATTRIBUTES = {
    "clip-path",
    "filter",
    "mask",
}
_CSS_URL_PATTERN = re.compile(
    r"url\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)]*))\s*\)",
    re.IGNORECASE,
)
_CSS_PAINT_EFFECT_PATTERN = re.compile(
    r"(?:^|[;{])\s*"
    r"(?:-webkit-)?"
    r"(box-shadow|text-shadow|filter|backdrop-filter|mask(?:-image)?|"
    r"clip-path|outline(?:-style)?)"
    r"\s*:\s*([^;}]*)",
    re.IGNORECASE,
)


class CaptureCapabilityUnavailable(ValueError):
    """The governed raster backend cannot reproduce the capture recipe."""


@dataclass(frozen=True)
class CaptureSegmentOutput:
    segment_index: int
    offset_y: int
    png_bytes: bytes
    image_width: int
    image_height: int
    document_width: int
    document_height: int


@dataclass(frozen=True)
class CaptureOutput:
    segments: tuple[CaptureSegmentOutput, ...]
    recipe: str
    tool: str
    tool_version: str
    viewport_width: int
    viewport_height: int
    document_width: int
    document_height: int
    segment_limit: int

    @property
    def png_bytes(self) -> bytes:
        return self.segments[0].png_bytes


class _DevToolsConnection:
    """Minimal RFC 6455 client for one local Chromium DevTools page."""

    _GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

    def __init__(self, websocket_url: str) -> None:
        parsed = urlparse(websocket_url)
        if parsed.scheme != "ws" or parsed.hostname is None or parsed.port is None:
            raise CaptureCapabilityUnavailable(
                "chromium live report capture capability is unavailable"
            )
        self._socket = socket.create_connection(
            (parsed.hostname, parsed.port),
            timeout=10,
        )
        self._socket.settimeout(35)
        self._buffer = bytearray()
        self._next_id = 1
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self._socket.sendall(request)
        response = self._read_headers()
        expected_accept = base64.b64encode(
            hashlib.sha1(f"{key}{self._GUID}".encode("ascii")).digest()
        ).decode("ascii")
        header_lines = response.decode("latin-1").split("\r\n")
        headers = {
            key.strip().lower(): value.strip()
            for line in header_lines[1:]
            if ":" in line
            for key, value in (line.split(":", 1),)
        }
        if (
            not header_lines
            or " 101 " not in header_lines[0]
            or headers.get("sec-websocket-accept") != expected_accept
        ):
            self.close()
            raise CaptureCapabilityUnavailable(
                "chromium live report capture capability is unavailable"
            )

    def _read_headers(self) -> bytes:
        marker = b"\r\n\r\n"
        while marker not in self._buffer:
            chunk = self._socket.recv(4096)
            if not chunk:
                raise CaptureCapabilityUnavailable(
                    "chromium live report capture capability is unavailable"
                )
            self._buffer.extend(chunk)
        index = self._buffer.index(marker) + len(marker)
        headers = bytes(self._buffer[:index])
        del self._buffer[:index]
        return headers

    def _read_exact(self, length: int) -> bytes:
        while len(self._buffer) < length:
            chunk = self._socket.recv(max(4096, length - len(self._buffer)))
            if not chunk:
                raise CaptureCapabilityUnavailable(
                    "chromium live report capture capability is unavailable"
                )
            self._buffer.extend(chunk)
        payload = bytes(self._buffer[:length])
        del self._buffer[:length]
        return payload

    def _send_frame(self, payload: bytes, *, opcode: int = 0x1) -> None:
        mask = os.urandom(4)
        length = len(payload)
        header = bytearray((0x80 | opcode,))
        if length < 126:
            header.append(0x80 | length)
        elif length <= 0xFFFF:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(
            value ^ mask[index % 4]
            for index, value in enumerate(payload)
        )
        self._socket.sendall(bytes(header) + masked)

    def _receive_message(self) -> bytes:
        fragments = bytearray()
        message_opcode: int | None = None
        while True:
            first, second = self._read_exact(2)
            final = bool(first & 0x80)
            opcode = first & 0x0F
            masked = bool(second & 0x80)
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else b""
            payload = self._read_exact(length)
            if masked:
                payload = bytes(
                    value ^ mask[index % 4]
                    for index, value in enumerate(payload)
                )
            if opcode == 0x8:
                raise CaptureCapabilityUnavailable(
                    "chromium live report capture capability is unavailable"
                )
            if opcode == 0x9:
                self._send_frame(payload, opcode=0xA)
                continue
            if opcode == 0xA:
                continue
            if opcode in {0x1, 0x2}:
                message_opcode = opcode
                fragments = bytearray(payload)
            elif opcode == 0x0 and message_opcode is not None:
                fragments.extend(payload)
            else:
                raise CaptureCapabilityUnavailable(
                    "chromium live report capture capability is unavailable"
                )
            if final:
                return bytes(fragments)

    def call(
        self,
        method: str,
        params: dict[str, object] | None = None,
    ) -> dict[str, object]:
        command_id = self._next_id
        self._next_id += 1
        self._send_frame(
            json.dumps(
                {
                    "id": command_id,
                    "method": method,
                    "params": params or {},
                },
                separators=(",", ":"),
            ).encode("utf-8")
        )
        while True:
            try:
                response = json.loads(self._receive_message())
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise CaptureCapabilityUnavailable(
                    "chromium live report capture capability is unavailable"
                ) from exc
            if response.get("id") != command_id:
                continue
            if "error" in response:
                raise CaptureCapabilityUnavailable(
                    "chromium live report capture capability is unavailable"
                )
            result = response.get("result")
            if not isinstance(result, dict):
                raise CaptureCapabilityUnavailable(
                    "chromium live report capture capability is unavailable"
                )
            return result

    def close(self) -> None:
        try:
            self._send_frame(b"", opcode=0x8)
        except OSError:
            pass
        try:
            self._socket.close()
        except OSError:
            pass


def canonical_report_offsets(
    document_height: int,
    viewport_height: int,
) -> tuple[int, ...]:
    if document_height <= 0 or viewport_height <= 0:
        raise ValueError("report capture dimensions must be positive")
    segment_count = max(1, math.ceil(document_height / viewport_height))
    maximum_offset = max(0, document_height - viewport_height)
    return tuple(
        min(index * viewport_height, maximum_offset)
        for index in range(segment_count)
    )


def png_dimensions(content: bytes) -> tuple[int, int]:
    try:
        return decode_raster_dimensions(content, "image/png")
    except Exception as exc:
        raise ValueError("capture PNG dimensions are unreadable") from exc


def _candidate_bytes(candidate: ArtifactCandidate) -> bytes:
    if candidate.content_encoding == "utf-8":
        return candidate.content.encode("utf-8")
    try:
        return base64.b64decode(candidate.content.encode("ascii"), validate=True)
    except (UnicodeEncodeError, ValueError) as exc:
        raise ValueError("candidate content is not canonical base64") from exc


def _xml_local_name(value: object) -> str:
    text = str(value)
    if text.startswith("{") and "}" in text:
        return text.split("}", 1)[1]
    return text.split(":", 1)[-1]


def _css_url_values(value: str) -> tuple[str, ...]:
    return tuple(
        (match.group(1) or match.group(2) or match.group(3) or "").strip()
        for match in _CSS_URL_PATTERN.finditer(value)
    )


def _has_unbounded_css_paint_effect(value: str) -> bool:
    for match in _CSS_PAINT_EFFECT_PATTERN.finditer(value):
        property_name = match.group(1).lower()
        property_value = match.group(2).strip().lower()
        if property_name.startswith("outline"):
            if property_value not in {
                "",
                "0",
                "0px",
                "hidden",
                "initial",
                "none",
                "unset",
            }:
                return True
        elif property_value not in {"", "initial", "none", "unset"}:
            return True
    return False


def _is_non_embedded_resource(value: str) -> bool:
    candidate = value.strip()
    if not candidate or candidate.startswith("#"):
        return False
    return not candidate.lower().startswith(("data:", "about:"))


class _ReportSvgResourceValidator(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._svg_depth = 0
        self._style_depth = 0
        self.has_external_resource = False

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        tag_name = tag.rsplit(":", 1)[-1].lower()
        if tag_name == "svg":
            self._svg_depth += 1
        if self._svg_depth == 0:
            return
        if tag_name == "style":
            self._style_depth += 1
        for raw_name, raw_value in attrs:
            if raw_value is None:
                continue
            attribute_name = raw_name.rsplit(":", 1)[-1].lower()
            if (
                attribute_name == "href"
                and tag_name != "a"
                and _is_non_embedded_resource(raw_value)
            ):
                self.has_external_resource = True
            if any(
                _is_non_embedded_resource(resource)
                for resource in _css_url_values(raw_value)
            ):
                self.has_external_resource = True

    def handle_endtag(self, tag: str) -> None:
        tag_name = tag.rsplit(":", 1)[-1].lower()
        if self._svg_depth and tag_name == "style":
            self._style_depth = max(0, self._style_depth - 1)
        if tag_name == "svg":
            self._svg_depth = max(0, self._svg_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._svg_depth and self._style_depth and any(
            _is_non_embedded_resource(resource)
            for resource in _css_url_values(data)
        ):
            self.has_external_resource = True


def _validate_report_svg_resources(content: bytes) -> None:
    validator = _ReportSvgResourceValidator()
    validator.feed(content.decode("utf-8", errors="replace"))
    validator.close()
    if validator.has_external_resource:
        raise ValueError(
            "SVG external resource is not embedded in candidate bytes"
        )


def _validate_svg_capture_content(content: bytes) -> None:
    if b"<!DOCTYPE" in content.upper():
        raise ValueError("SVG external resource declarations are not canonical")
    try:
        parsed = ET.iterparse(
            io.BytesIO(content),
            events=("start", "pi"),
        )
        elements: list[ET.Element] = []
        for event, element in parsed:
            if event == "pi":
                raise ValueError(
                    "SVG external stylesheet resources are not canonical"
                )
            elements.append(element)
    except ET.ParseError as exc:
        raise ValueError("SVG capture content is not well-formed XML") from exc
    if not elements or _xml_local_name(elements[0].tag) != "svg":
        raise ValueError("SVG capture content requires an SVG root")

    for element in elements:
        tag_name = _xml_local_name(element.tag)
        if tag_name in _SVG_DYNAMIC_TAGS:
            raise ValueError(
                "SVG dynamic content is outside canonical capture coverage"
            )
        for raw_name, raw_value in element.attrib.items():
            attribute_name = _xml_local_name(raw_name)
            value = str(raw_value).strip()
            if (
                attribute_name == "href"
                and tag_name != "a"
                and not value.startswith("#")
            ):
                raise ValueError(
                    "SVG external resource is not embedded in candidate bytes"
                )
            if any(
                resource and not resource.startswith("#")
                for resource in _css_url_values(value)
            ):
                raise ValueError(
                    "SVG external resource is not embedded in candidate bytes"
                )
        css_text = " ".join(
            (
                str(element.attrib.get("style", "")),
                element.text or "" if tag_name == "style" else "",
            )
        )
        if re.search(r"@(?:font-face|import)\b", css_text, re.IGNORECASE):
            raise ValueError(
                "SVG external stylesheet resources are not canonical"
            )
        if any(
            resource and not resource.startswith("#")
            for resource in _css_url_values(css_text)
        ):
            raise ValueError(
                "SVG external resource is not embedded in candidate bytes"
            )

    for element in elements:
        tag_name = _xml_local_name(element.tag)
        if tag_name in _SVG_PAINT_EFFECT_TAGS:
            raise ValueError(
                "SVG paint effect is outside canonical capture coverage"
            )
        for raw_name, raw_value in element.attrib.items():
            attribute_name = _xml_local_name(raw_name)
            value = str(raw_value).strip().lower()
            if (
                attribute_name in _SVG_PAINT_EFFECT_ATTRIBUTES
                and value not in {"", "none"}
            ):
                raise ValueError(
                    "SVG paint effect is outside canonical capture coverage"
                )
        css_text = " ".join(
            (
                str(element.attrib.get("style", "")),
                element.text or "" if tag_name == "style" else "",
            )
        )
        if _has_unbounded_css_paint_effect(css_text):
            raise ValueError(
                "SVG paint effect is outside canonical capture coverage"
            )


def validate_capture_viewport(
    *,
    candidate_media_type: str,
    width: int,
    height: int,
) -> None:
    if width > MAX_VIEWPORT or height > MAX_VIEWPORT:
        raise ValueError("capture viewport exceeds the trusted maximum")
    if candidate_media_type in {"text/markdown", "text/html"}:
        if (width, height) != REPORT_VIEWPORT:
            raise ValueError("report capture viewport is not canonical")
        return
    if candidate_media_type == "image/svg+xml":
        minimum_width, minimum_height = MIN_GRAPH_VIEWPORT
        if width < minimum_width or height < minimum_height:
            raise ValueError("graph capture viewport is below the trusted minimum")
        return
    raise ValueError("candidate media type has no trusted capture viewport")


def canonical_capture_viewport(
    candidate: ArtifactCandidate,
) -> tuple[int, int]:
    if (
        candidate.artifact_type == "report"
        and candidate.media_type in {"text/markdown", "text/html"}
    ):
        return REPORT_VIEWPORT
    if (
        candidate.artifact_type == "graph"
        and candidate.media_type == "image/svg+xml"
        and candidate.graph_manifest is not None
    ):
        width = candidate.graph_manifest.source_spec.width
        height = candidate.graph_manifest.source_spec.height
        validate_capture_viewport(
            candidate_media_type=candidate.media_type,
            width=width,
            height=height,
        )
        return width, height
    raise ValueError("candidate has no governed capture recipe")


def _find_chromium() -> str | None:
    candidates = (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


class ChromiumCaptureBackend:
    """Allow-listed browser backend that rasterizes exact artifact files."""

    tool = CAPTURE_TOOL

    def __init__(self, executable: str | None = None) -> None:
        self.executable = executable or _find_chromium()

    def supports(self, media_type: str) -> bool:
        return media_type in _RECIPE_BY_MEDIA_TYPE

    def version(self, *, refresh: bool = False) -> str:
        executable = self._available_executable()
        cached = _VERSION_CACHE.get(executable)
        if cached is not None and not refresh:
            return cached
        try:
            completed = subprocess.run(
                [executable, "--version"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise CaptureCapabilityUnavailable(
                "chromium capture capability is unavailable"
            ) from exc
        version = completed.stdout.strip()
        if completed.returncode != 0 or not version:
            raise CaptureCapabilityUnavailable(
                "chromium capture capability is unavailable"
            )
        _VERSION_CACHE[executable] = version
        return version

    def capture_exact(
        self,
        *,
        content: bytes,
        media_type: str,
        width: int,
        height: int,
        use_cache: bool = True,
    ) -> bytes:
        executable = self._available_executable()
        if not self.supports(media_type):
            raise ValueError("chromium backend does not support candidate media type")
        validate_capture_viewport(
            candidate_media_type=media_type,
            width=width,
            height=height,
        )
        if media_type == "image/svg+xml":
            _validate_svg_capture_content(content)
        version = self.version()
        recipe = _RECIPE_BY_MEDIA_TYPE[media_type]
        cache_key = (
            self.tool,
            version,
            recipe,
            width,
            height,
            hashlib.sha256(content).hexdigest(),
        )
        if use_cache:
            cached = _CAPTURE_CACHE.get(cache_key)
            if cached is not None:
                return cached

        suffix = _SUFFIX_BY_MEDIA_TYPE[media_type]
        with tempfile.TemporaryDirectory(prefix="getinfo-trusted-capture-") as raw_dir:
            directory = Path(raw_dir)
            artifact_path = directory / f"artifact{suffix}"
            output_path = directory / "capture.png"
            profile_path = directory / "profile"
            artifact_path.write_bytes(content)
            png_bytes = self._capture_uri(
                executable=executable,
                uri=artifact_path.as_uri(),
                output_path=output_path,
                profile_path=profile_path,
                width=width,
                height=height,
            )
        _CAPTURE_CACHE[cache_key] = png_bytes
        return png_bytes

    def inspect_svg_text_bounds(
        self,
        *,
        content: bytes,
        width: int,
        height: int,
    ) -> tuple[dict[str, object], ...]:
        """Measure rendered SVG labels in a fresh governed Chromium process."""

        executable = self._available_executable()
        validate_capture_viewport(
            candidate_media_type="image/svg+xml",
            width=width,
            height=height,
        )
        _validate_svg_capture_content(content)
        with tempfile.TemporaryDirectory(
            prefix="getinfo-svg-layout-inspection-"
        ) as raw_dir:
            directory = Path(raw_dir)
            artifact_path = directory / "artifact.svg"
            profile_path = directory / "profile"
            artifact_path.write_bytes(content)
            command = [
                executable,
                *self._base_flags(),
                "--allow-file-access-from-files",
                "--remote-debugging-port=0",
                f"--user-data-dir={profile_path}",
                f"--window-size={width},{height}",
                "about:blank",
            ]
            process: subprocess.Popen[bytes] | None = None
            connection: _DevToolsConnection | None = None
            try:
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                websocket_url = self._page_websocket_url(
                    process=process,
                    profile_path=profile_path,
                )
                connection = _DevToolsConnection(websocket_url)
                connection.call("Page.enable")
                connection.call("Runtime.enable")
                connection.call(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": width,
                        "height": height,
                        "deviceScaleFactor": 1,
                        "mobile": False,
                        "screenWidth": width,
                        "screenHeight": height,
                    },
                )
                connection.call(
                    "Page.navigate",
                    {"url": artifact_path.as_uri()},
                )
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if self._evaluate_value(
                        connection,
                        "document.readyState",
                    ) == "complete":
                        break
                    time.sleep(0.05)
                else:
                    raise CaptureCapabilityUnavailable(
                        "chromium SVG layout inspection is unavailable"
                    )
                value = self._evaluate_value(
                    connection,
                    """
                    (() => Array.from(
                      document.querySelectorAll('.node-label,.edge-label')
                    ).map(element => {
                      const box = element.getBBox();
                      const owner = element.closest(
                        '[data-node-id],[data-edge-id]'
                      );
                      return {
                        kind: element.classList.contains('node-label')
                          ? 'node' : 'edge',
                        owner_id: owner
                          ? (owner.getAttribute('data-node-id')
                            || owner.getAttribute('data-edge-id'))
                          : '',
                        x: box.x,
                        y: box.y,
                        width: box.width,
                        height: box.height
                      };
                    }))()
                    """,
                )
                if not isinstance(value, list):
                    raise CaptureCapabilityUnavailable(
                        "chromium SVG layout inspection is unavailable"
                    )
                records: list[dict[str, object]] = []
                for item in value:
                    if not isinstance(item, dict):
                        raise CaptureCapabilityUnavailable(
                            "chromium SVG layout inspection is unavailable"
                        )
                    records.append(dict(item))
                return tuple(records)
            except (OSError, socket.timeout) as exc:
                raise CaptureCapabilityUnavailable(
                    "chromium SVG layout inspection is unavailable"
                ) from exc
            finally:
                if connection is not None:
                    connection.close()
                if process is not None and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)

    def capture_report_segments(
        self,
        *,
        content: bytes,
        media_type: str,
        width: int,
        height: int,
        use_cache: bool = True,
    ) -> tuple[tuple[CaptureSegmentOutput, ...], int, int]:
        if media_type not in {"text/markdown", "text/html"}:
            raise ValueError("report capture requires Markdown or HTML")
        validate_capture_viewport(
            candidate_media_type=media_type,
            width=width,
            height=height,
        )
        _validate_report_svg_resources(content)
        executable = self._available_executable()
        version = self.version()
        recipe = _RECIPE_BY_MEDIA_TYPE[media_type]
        cache_key = (
            self.tool,
            version,
            recipe,
            width,
            height,
            hashlib.sha256(content).hexdigest(),
        )
        if use_cache:
            cached = _REPORT_CAPTURE_CACHE.get(cache_key)
            if cached is not None:
                return cached

        suffix = _SUFFIX_BY_MEDIA_TYPE[media_type]
        with tempfile.TemporaryDirectory(
            prefix="getinfo-trusted-report-capture-"
        ) as raw_dir:
            directory = Path(raw_dir)
            artifact_path = directory / f"artifact{suffix}"
            artifact_path.write_bytes(content)
            artifact_uri = html.escape(artifact_path.as_uri(), quote=True)
            wrapper_path = directory / "live-report.html"
            wrapper_path.write_text(
                self._report_segment_wrapper(
                    artifact_uri=artifact_uri,
                    width=width,
                    height=height,
                ),
                encoding="utf-8",
            )
            segments, document_width, document_height = (
                self._capture_live_report_segments(
                    executable=executable,
                    wrapper_path=wrapper_path,
                    directory=directory,
                    width=width,
                    height=height,
                )
            )

        result = (segments, document_width, document_height)
        _REPORT_CAPTURE_CACHE[cache_key] = result
        return result

    def _capture_live_report_segments(
        self,
        *,
        executable: str,
        wrapper_path: Path,
        directory: Path,
        width: int,
        height: int,
    ) -> tuple[tuple[CaptureSegmentOutput, ...], int, int]:
        profile_path = directory / "profile-live-report"
        command = [
            executable,
            *self._base_flags(),
            "--allow-file-access-from-files",
            "--disable-web-security",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile_path}",
            f"--window-size={width},{height}",
            "about:blank",
        ]
        process: subprocess.Popen[bytes] | None = None
        connection: _DevToolsConnection | None = None
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            websocket_url = self._page_websocket_url(
                process=process,
                profile_path=profile_path,
            )
            connection = _DevToolsConnection(websocket_url)
            connection.call("Page.enable")
            connection.call("Runtime.enable")
            connection.call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": width,
                    "height": height,
                    "deviceScaleFactor": 1,
                    "mobile": False,
                    "screenWidth": width,
                    "screenHeight": height,
                },
            )
            connection.call(
                "Page.navigate",
                {"url": wrapper_path.as_uri()},
            )
            self._wait_for_report_ready(connection)
            initial = self._evaluate_report_state(
                connection,
                "window.__captureInitialState",
            )
            self._raise_report_blockers(initial)
            document_width = self._state_int(initial, "documentWidth")
            document_height = self._state_int(initial, "documentHeight")
            if document_width <= 0 or document_height <= 0:
                raise ValueError("report capture document dimensions are invalid")
            if document_width > width:
                raise ValueError(
                    "report capture has horizontal overflow beyond explicit policy"
                )
            if document_height > MAX_REPORT_DOCUMENT_HEIGHT:
                raise ValueError(
                    "report capture exceeds the bounded segment policy"
                )
            offsets = canonical_report_offsets(document_height, height)
            if len(offsets) > MAX_REPORT_SEGMENTS:
                raise ValueError(
                    "report capture exceeds the bounded segment policy"
                )

            segments: list[CaptureSegmentOutput] = []
            for segment_index, offset_y in enumerate(offsets):
                before = self._evaluate_report_state(
                    connection,
                    f"(async()=>window.__captureAt({offset_y}))()",
                    await_promise=True,
                )
                self._validate_live_report_state(
                    before,
                    document_width=document_width,
                    document_height=document_height,
                    offset_y=offset_y,
                )
                screenshot_result = connection.call(
                    "Page.captureScreenshot",
                    {
                        "format": "png",
                        "fromSurface": True,
                        "captureBeyondViewport": False,
                    },
                )
                encoded = screenshot_result.get("data")
                if not isinstance(encoded, str):
                    raise CaptureCapabilityUnavailable(
                        "chromium live report capture capability is unavailable"
                    )
                try:
                    png_bytes = base64.b64decode(
                        encoded.encode("ascii"),
                        validate=True,
                    )
                except (UnicodeEncodeError, ValueError) as exc:
                    raise CaptureCapabilityUnavailable(
                        "chromium live report capture capability is unavailable"
                    ) from exc
                if png_dimensions(png_bytes) != (width, height):
                    raise ValueError(
                        "chromium capture dimensions differ from canonical viewport"
                    )
                after = self._evaluate_report_state(
                    connection,
                    "window.__captureState()",
                )
                self._validate_live_report_state(
                    after,
                    document_width=document_width,
                    document_height=document_height,
                    offset_y=offset_y,
                )
                if before != after:
                    raise ValueError(
                        "report layout mutation occurred during canonical capture"
                    )
                segments.append(
                    CaptureSegmentOutput(
                        segment_index=segment_index,
                        offset_y=offset_y,
                        png_bytes=png_bytes,
                        image_width=width,
                        image_height=height,
                        document_width=document_width,
                        document_height=document_height,
                    )
                )
            return tuple(segments), document_width, document_height
        except (OSError, socket.timeout) as exc:
            raise CaptureCapabilityUnavailable(
                "chromium live report capture capability is unavailable"
            ) from exc
        finally:
            if connection is not None:
                connection.close()
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)

    @staticmethod
    def _page_websocket_url(
        *,
        process: subprocess.Popen[bytes],
        profile_path: Path,
    ) -> str:
        active_port_path = profile_path / "DevToolsActivePort"
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            if active_port_path.is_file():
                lines = active_port_path.read_text(
                    encoding="utf-8"
                ).splitlines()
                if lines and lines[0].isdigit():
                    port = int(lines[0])
                    try:
                        with urlopen(
                            f"http://127.0.0.1:{port}/json/list",
                            timeout=2,
                        ) as response:
                            targets = json.load(response)
                    except (OSError, ValueError):
                        time.sleep(0.05)
                        continue
                    if isinstance(targets, list):
                        for target in targets:
                            if (
                                isinstance(target, dict)
                                and target.get("type") == "page"
                                and isinstance(
                                    target.get("webSocketDebuggerUrl"),
                                    str,
                                )
                            ):
                                return str(target["webSocketDebuggerUrl"])
            time.sleep(0.05)
        raise CaptureCapabilityUnavailable(
            "chromium live report capture capability is unavailable"
        )

    @classmethod
    def _wait_for_report_ready(
        cls,
        connection: _DevToolsConnection,
    ) -> None:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            ready = cls._evaluate_value(
                connection,
                "window.__captureReady === true",
            )
            if ready is True:
                return
            time.sleep(0.05)
        raise CaptureCapabilityUnavailable(
            "chromium live report capture capability is unavailable"
        )

    @classmethod
    def _evaluate_report_state(
        cls,
        connection: _DevToolsConnection,
        expression: str,
        *,
        await_promise: bool = False,
    ) -> dict[str, object]:
        value = cls._evaluate_value(
            connection,
            expression,
            await_promise=await_promise,
        )
        if not isinstance(value, dict):
            raise CaptureCapabilityUnavailable(
                "chromium live report capture capability is unavailable"
            )
        return value

    @staticmethod
    def _evaluate_value(
        connection: _DevToolsConnection,
        expression: str,
        *,
        await_promise: bool = False,
    ) -> object:
        result = connection.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "awaitPromise": await_promise,
                "returnByValue": True,
            },
        )
        if "exceptionDetails" in result:
            raise CaptureCapabilityUnavailable(
                "chromium live report capture capability is unavailable"
            )
        remote = result.get("result")
        if not isinstance(remote, dict) or "value" not in remote:
            raise CaptureCapabilityUnavailable(
                "chromium live report capture capability is unavailable"
            )
        return remote["value"]

    @staticmethod
    def _state_int(state: dict[str, object], field: str) -> int:
        value = state.get(field)
        if not isinstance(value, int) or isinstance(value, bool):
            raise CaptureCapabilityUnavailable(
                "chromium live report capture capability is unavailable"
            )
        return value

    @staticmethod
    def _raise_report_blockers(state: dict[str, object]) -> None:
        blockers = state.get("blockers")
        if not isinstance(blockers, list) or not all(
            isinstance(item, str) for item in blockers
        ):
            raise CaptureCapabilityUnavailable(
                "chromium live report capture capability is unavailable"
            )
        if blockers:
            raise ValueError("; ".join(blockers))

    @classmethod
    def _validate_live_report_state(
        cls,
        state: dict[str, object],
        *,
        document_width: int,
        document_height: int,
        offset_y: int,
    ) -> None:
        cls._raise_report_blockers(state)
        if (
            cls._state_int(state, "documentWidth") != document_width
            or cls._state_int(state, "documentHeight") != document_height
        ):
            raise ValueError(
                "report layout mutation changed canonical document metrics"
            )
        if (
            cls._state_int(state, "offsetX") != 0
            or cls._state_int(state, "offsetY") != offset_y
        ):
            raise ValueError(
                "report capture did not reach its canonical scroll offset"
            )

    @staticmethod
    def _report_segment_wrapper(
        *,
        artifact_uri: str,
        width: int,
        height: int,
    ) -> str:
        template = r"""<!doctype html>
<html style="margin:0;overflow:hidden;background:white">
<head><meta charset="utf-8"></head>
<body style="margin:0;overflow:hidden;background:white">
<iframe
  id="artifact"
  sandbox="allow-same-origin"
  referrerpolicy="no-referrer"
  src="__ARTIFACT_URI__"
  style="display:block;border:0;width:__WIDTH__px;height:__HEIGHT__px;visibility:hidden"
></iframe>
<script>
(() => {
  const frame = document.getElementById("artifact");
  const viewportWidth = __WIDTH__;
  const viewportHeight = __HEIGHT__;
  const nextFrame = () => new Promise(resolve => requestAnimationFrame(resolve));
  let mutationCount = 0;

  const dimensions = doc => {
    const root = doc.documentElement;
    const body = doc.body;
    return {
      width: Math.max(root.scrollWidth, body ? body.scrollWidth : 0),
      height: Math.max(root.scrollHeight, body ? body.scrollHeight : 0),
    };
  };

  const nonEmbeddedUrl = (doc, value) => {
    const candidate = (value || "").trim();
    if (!candidate || candidate.startsWith("#")) return false;
    if (/^(data:|about:)/i.test(candidate)) return false;
    try {
      const url = new URL(candidate, doc.baseURI);
      return !["data:", "about:"].includes(url.protocol);
    } catch (_) {
      return true;
    }
  };

  const cssUrls = value => {
    const urls = [];
    const pattern = /url\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*))\s*\)/gi;
    for (const match of String(value || "").matchAll(pattern)) {
      urls.push((match[1] || match[2] || match[3] || "").trim());
    }
    return urls;
  };

  const cssUrlSources = (doc, win) => {
    const sources = [];
    const addValue = value => {
      sources.push(...cssUrls(value));
    };
    const addStyle = style => {
      if (!style) return;
      addValue(style.cssText || "");
      for (let index = 0; index < style.length; index += 1) {
        addValue(style.getPropertyValue(style.item(index)));
      }
    };
    const addRules = rules => {
      for (const rule of Array.from(rules || [])) {
        addValue(rule.cssText || "");
        if (typeof rule.href === "string") {
          sources.push(rule.href);
        }
        if (rule.cssRules) addRules(rule.cssRules);
      }
    };
    for (const element of doc.querySelectorAll("*")) {
      addValue(element.getAttribute("style") || "");
      addStyle(win.getComputedStyle(element));
      addStyle(win.getComputedStyle(element, "::before"));
      addStyle(win.getComputedStyle(element, "::after"));
    }
    for (const sheet of Array.from(doc.styleSheets)) {
      try {
        addRules(sheet.cssRules);
      } catch (_) {
        sources.push("__INACCESSIBLE_STYLESHEET__");
      }
    }
    return sources;
  };

  const svgResourceSources = doc => {
    const sources = [];
    for (const element of doc.querySelectorAll("svg *")) {
      if (element.localName.toLowerCase() === "a") continue;
      for (const attribute of Array.from(element.attributes)) {
        if (attribute.localName.toLowerCase() === "href") {
          sources.push(attribute.value);
        }
      }
    }
    return sources;
  };

  const hasExternalResource = (doc, win) => {
    const checks = [
      ["img", ["src", "srcset"]],
      ["source", ["src", "srcset"]],
      ["link", ["href"]],
      ["video", ["src", "poster"]],
      ["audio", ["src"]],
      ["object", ["data"]],
      ["embed", ["src"]],
      ["iframe", ["src"]],
      ["script", ["src"]],
      ["input[type=image]", ["src"]],
    ];
    for (const [selector, attributes] of checks) {
      for (const element of doc.querySelectorAll(selector)) {
        for (const attribute of attributes) {
          const value = element.getAttribute(attribute);
          if (!value) continue;
          if (attribute === "srcset") {
            if (
              /(?:^|[\s,])(?:https?|file|ftp|blob):/i.test(value) ||
              (!/^\s*data:/i.test(value) &&
                value.split(",").some(item =>
                  nonEmbeddedUrl(doc, item.trim().split(/\s+/)[0])
                ))
            ) {
              return true;
            }
          } else if (nonEmbeddedUrl(doc, value)) {
            return true;
          }
        }
      }
    }
    return [...cssUrlSources(doc, win), ...svgResourceSources(doc)].some(value =>
      value === "__INACCESSIBLE_STYLESHEET__" ||
      nonEmbeddedUrl(doc, value)
    );
  };

  const hasMaterialPseudoContent = (doc, win) => {
    for (const element of doc.querySelectorAll("*")) {
      for (const pseudo of ["::before", "::after"]) {
        const style = win.getComputedStyle(element, pseudo);
        const content = (style.content || "").trim().toLowerCase();
        if (
          content &&
          !["none", "normal"].includes(content) &&
          style.display !== "none" &&
          style.visibility !== "hidden" &&
          Number(style.opacity) !== 0
        ) {
          return true;
        }
      }
    }
    return false;
  };

  const dataUrlBytes = value => {
    const match = String(value || "").match(/^data:([^,]*),(.*)$/is);
    if (!match) return null;
    const metadata = match[1].toLowerCase();
    let binary;
    try {
      binary = metadata.includes(";base64")
        ? atob(match[2].replace(/\s+/g, ""))
        : decodeURIComponent(match[2]);
    } catch (_) {
      return {metadata, bytes: null};
    }
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index) & 0xff;
    }
    return {metadata, bytes};
  };

  const animatedDataImage = value => {
    const decoded = dataUrlBytes(value);
    if (!decoded || !decoded.metadata.startsWith("image/")) return false;
    if (decoded.metadata.startsWith("image/svg+xml")) return true;
    if (!decoded.bytes) return true;
    let signature = "";
    for (let index = 0; index < decoded.bytes.length; index += 1) {
      signature += String.fromCharCode(decoded.bytes[index]);
    }
    if (decoded.metadata.startsWith("image/gif")) {
      const frameCount = decoded.bytes.reduce(
        (count, value) => count + (value === 0x2c ? 1 : 0),
        0,
      );
      return signature.includes("NETSCAPE2.0") || frameCount > 1;
    }
    if (decoded.metadata.startsWith("image/png")) {
      return signature.includes("acTL");
    }
    if (decoded.metadata.startsWith("image/webp")) {
      return signature.includes("ANIM") || signature.includes("ANMF");
    }
    return false;
  };

  const hasPixelChangingEmbeddedMedia = (doc, win) => {
    if (
      doc.querySelector(
        "video,audio,canvas,marquee,blink,svg animate,svg animateMotion," +
        "svg animateTransform,svg set"
      )
    ) {
      return true;
    }
    for (const element of doc.querySelectorAll("img,source,input[type=image]")) {
      const values = [
        element.getAttribute("src"),
        element.currentSrc,
      ];
      if (values.some(animatedDataImage)) return true;
    }
    return [...cssUrlSources(doc, win), ...svgResourceSources(doc)].some(
      animatedDataImage
    );
  };

  const activeContent = doc => {
    if (doc.querySelector("script,iframe,frame,object,embed,meta[http-equiv=refresh]")) {
      return true;
    }
    return Array.from(doc.querySelectorAll("*")).some(element =>
      Array.from(element.attributes).some(attribute =>
        attribute.name.toLowerCase().startsWith("on")
      )
    );
  };

  const renderedBoxes = (doc, win) => {
    const values = [];
    for (const element of doc.querySelectorAll("*")) {
      const style = win.getComputedStyle(element);
      if (
        style.display === "none" ||
        style.visibility === "hidden" ||
        Number(style.opacity) === 0
      ) {
        continue;
      }
      const rect = element.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;
      values.push([
        element.tagName,
        style.position,
        style.transform,
        Math.round(rect.left * 1000),
        Math.round(rect.top * 1000),
        Math.round(rect.right * 1000),
        Math.round(rect.bottom * 1000),
      ]);
    }
    return values;
  };

  const visualOverflow = (doc, win, metrics) => {
    const epsilon = 0.5;
    for (const element of doc.querySelectorAll("*")) {
      const style = win.getComputedStyle(element);
      if (
        style.display === "none" ||
        style.visibility === "hidden" ||
        Number(style.opacity) === 0
      ) {
        continue;
      }
      for (const rect of element.getClientRects()) {
        if (rect.width <= 0 || rect.height <= 0) continue;
        if (style.position === "fixed") {
          if (
            rect.left < -epsilon ||
            rect.top < -epsilon ||
            rect.right > viewportWidth + epsilon ||
            rect.bottom > viewportHeight + epsilon
          ) {
            return true;
          }
          continue;
        }
        const left = rect.left + win.scrollX;
        const top = rect.top + win.scrollY;
        const right = rect.right + win.scrollX;
        const bottom = rect.bottom + win.scrollY;
        if (
          left < -epsilon ||
          top < -epsilon ||
          right > metrics.width + epsilon ||
          bottom > metrics.height + epsilon
        ) {
          return true;
        }
      }
    }
    return false;
  };

  const hasUnboundedPaintEffect = (doc, win) => {
    const active = value => {
      const normalized = String(value || "").trim().toLowerCase();
      return !["", "initial", "none", "unset"].includes(normalized);
    };
    for (const element of doc.querySelectorAll("*")) {
      const style = win.getComputedStyle(element);
      if (
        style.display === "none" ||
        style.visibility === "hidden" ||
        Number(style.opacity) === 0
      ) {
        continue;
      }
      if (
        active(style.boxShadow) ||
        active(style.textShadow) ||
        active(style.filter) ||
        active(style.backdropFilter) ||
        active(style.webkitBackdropFilter) ||
        active(style.mask) ||
        active(style.maskImage) ||
        active(style.webkitMask) ||
        active(style.webkitMaskImage) ||
        active(style.clipPath) ||
        active(style.webkitClipPath)
      ) {
        return true;
      }
      const outlineWidth = Number.parseFloat(style.outlineWidth || "0");
      if (
        Number.isFinite(outlineWidth) &&
        outlineWidth > 0 &&
        !["", "hidden", "none"].includes(
          String(style.outlineStyle || "").trim().toLowerCase()
        )
      ) {
        return true;
      }
    }
    return false;
  };

  const blockers = (doc, win, metrics) => {
    const values = [];
    if (activeContent(doc)) {
      values.push("active content can cause a post-load layout mutation");
    }
    if (hasExternalResource(doc, win)) {
      values.push("external resource can cause a post-load layout mutation");
    }
    if (hasMaterialPseudoContent(doc, win)) {
      values.push(
        "materially rendered pseudo-element is outside canonical capture coverage"
      );
    }
    if (hasPixelChangingEmbeddedMedia(doc, win)) {
      values.push(
        "animated or pixel-changing embedded media is not canonical"
      );
    }
    if (hasUnboundedPaintEffect(doc, win)) {
      values.push(
        "unbounded paint effect is outside canonical capture coverage"
      );
    }
    if (visualOverflow(doc, win, metrics)) {
      values.push("report visual overflow is outside capture coverage");
    }
    return values;
  };

  const state = () => {
    const win = frame.contentWindow;
    const doc = frame.contentDocument;
    const metrics = dimensions(doc);
    const currentBlockers = blockers(doc, win, metrics);
    const signature = JSON.stringify({
      html: doc.documentElement.outerHTML,
      boxes: renderedBoxes(doc, win),
      width: metrics.width,
      height: metrics.height,
      offsetX: Math.round(win.scrollX),
      offsetY: Math.round(win.scrollY),
      mutationCount,
    });
    return {
      documentWidth: metrics.width,
      documentHeight: metrics.height,
      offsetX: Math.round(win.scrollX),
      offsetY: Math.round(win.scrollY),
      mutationCount,
      signature,
      blockers: currentBlockers,
    };
  };

  frame.addEventListener("load", async () => {
    const win = frame.contentWindow;
    const doc = frame.contentDocument;
    const freeze = doc.createElement("style");
    freeze.setAttribute("data-getinfo-capture-freeze", "1");
    freeze.textContent = "*{animation:none!important;transition:none!important;caret-color:transparent!important}";
    (doc.head || doc.documentElement).appendChild(freeze);
    if (doc.fonts && doc.fonts.ready) {
      try { await doc.fonts.ready; } catch (_) {}
    }
    await nextFrame();
    await nextFrame();
    const observer = new MutationObserver(records => {
      mutationCount += records.length;
    });
    observer.observe(doc.documentElement, {
      attributes: true,
      childList: true,
      characterData: true,
      subtree: true,
    });
    const first = state();
    await nextFrame();
    await nextFrame();
    const second = state();
    if (first.signature !== second.signature) {
      second.blockers.push("report layout mutation detected after stability gate");
    }
    window.__captureState = state;
    window.__captureAt = async offset => {
      win.scrollTo(0, offset);
      await nextFrame();
      await nextFrame();
      return state();
    };
    window.__captureInitialState = second;
    frame.style.visibility = "visible";
    window.__captureReady = true;
  }, {once: true});
})();
</script>
</body>
</html>
"""
        return (
            template.replace("__ARTIFACT_URI__", artifact_uri)
            .replace("__WIDTH__", str(width))
            .replace("__HEIGHT__", str(height))
        )

    def _capture_uri(
        self,
        *,
        executable: str,
        uri: str,
        output_path: Path,
        profile_path: Path,
        width: int,
        height: int,
        virtual_time_budget_ms: int | None = None,
    ) -> bytes:
        command = [
            executable,
            *self._base_flags(),
            f"--user-data-dir={profile_path}",
            f"--window-size={width},{height}",
        ]
        if virtual_time_budget_ms is not None:
            command.extend(
                (
                    "--allow-file-access-from-files",
                    "--disable-web-security",
                    f"--virtual-time-budget={virtual_time_budget_ms}",
                )
            )
        command.extend((f"--screenshot={output_path}", uri))
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise CaptureCapabilityUnavailable(
                "chromium capture capability is unavailable"
            ) from exc
        deadline = time.monotonic() + 35
        png_bytes: bytes | None = None
        try:
            while time.monotonic() < deadline:
                if output_path.is_file() and output_path.stat().st_size > 0:
                    candidate_png = output_path.read_bytes()
                    try:
                        dimensions = png_dimensions(candidate_png)
                    except ValueError:
                        dimensions = (0, 0)
                    if dimensions == (width, height):
                        png_bytes = candidate_png
                        break
                if process.poll() is not None:
                    break
                time.sleep(0.05)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        if png_bytes is None:
            raise CaptureCapabilityUnavailable(
                "chromium capture capability is unavailable"
            )
        if png_dimensions(png_bytes) != (width, height):
            raise ValueError(
                "chromium capture dimensions differ from canonical viewport"
            )
        return png_bytes

    @staticmethod
    def _base_flags() -> tuple[str, ...]:
        return (
            "--headless=new",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-extensions",
            "--disable-gpu",
            "--disable-sync",
            "--force-device-scale-factor=1",
            "--hide-scrollbars",
            "--metrics-recording-only",
            "--no-default-browser-check",
            "--no-first-run",
            "--run-all-compositor-stages-before-draw",
        )

    def _available_executable(self) -> str:
        if self.executable is None or not Path(self.executable).is_file():
            raise CaptureCapabilityUnavailable(
                "chromium capture capability is unavailable"
            )
        return self.executable


class TrustedCaptureBackendRegistry:
    """Immutable registry restricted to audited capture backend classes."""

    def __init__(self, backends: tuple[ChromiumCaptureBackend, ...]) -> None:
        if not backends:
            raise ValueError("trusted capture registry requires a backend")
        if any(type(backend) is not ChromiumCaptureBackend for backend in backends):
            raise TypeError("trusted capture registry rejected an unapproved backend")
        tools = tuple(backend.tool for backend in backends)
        if len(set(tools)) != len(tools):
            raise ValueError("trusted capture backend tools must be unique")
        self._backends = backends

    def resolve(
        self,
        *,
        media_type: str,
        tool: str | None = None,
        tool_version: str | None = None,
        refresh_version: bool = False,
    ) -> ChromiumCaptureBackend:
        candidates = tuple(
            backend
            for backend in self._backends
            if backend.supports(media_type)
            and (tool is None or backend.tool == tool)
        )
        if len(candidates) != 1:
            raise CaptureCapabilityUnavailable(
                "trusted capture backend is unavailable"
            )
        backend = candidates[0]
        executable = backend._available_executable()
        cached_version = _VERSION_CACHE.get(executable)
        version = backend.version(refresh=refresh_version)
        if tool_version is not None and version != tool_version:
            if refresh_version:
                if cached_version is None:
                    _VERSION_CACHE.pop(executable, None)
                else:
                    _VERSION_CACHE[executable] = cached_version
            raise CaptureCapabilityUnavailable(
                "trusted capture backend version is unavailable"
            )
        return backend


class TrustedCaptureService:
    """Govern candidate capture and replay from the accepted artifact record."""

    _default: TrustedCaptureService | None = None

    def __init__(self, registry: TrustedCaptureBackendRegistry) -> None:
        if type(registry) is not TrustedCaptureBackendRegistry:
            raise TypeError("capture service requires the trusted backend registry")
        self._registry = registry

    @classmethod
    def default(cls) -> TrustedCaptureService:
        if cls._default is None:
            cls._default = cls(
                TrustedCaptureBackendRegistry((ChromiumCaptureBackend(),))
            )
        return cls._default

    def capture(
        self,
        *,
        screenshot_id: str,
        candidate: ArtifactCandidate,
        context: ReviewContextBinding,
    ) -> ScreenshotRecord:
        from getinfo.multimodal.models import (
            ScreenshotRecord,
            ScreenshotSegment,
        )

        if candidate.screenshot is not None:
            raise ValueError("governed capture requires an uncaptured candidate")
        self._validate_binding(candidate, context)
        output = self._render(candidate)
        segments = tuple(
            ScreenshotSegment(
                segment_index=item.segment_index,
                offset_y=item.offset_y,
                image_base64=base64.b64encode(item.png_bytes).decode("ascii"),
                content_sha256=hashlib.sha256(item.png_bytes).hexdigest(),
                image_width=item.image_width,
                image_height=item.image_height,
                document_width=item.document_width,
                document_height=item.document_height,
            )
            for item in output.segments
        )
        first = segments[0]
        return ScreenshotRecord(
            screenshot_id=screenshot_id,
            image_base64=first.image_base64,
            content_sha256=first.content_sha256,
            candidate_media_type=candidate.media_type,
            candidate_content_sha256=candidate.content_sha256,
            graph_manifest_sha256=(
                candidate.graph_manifest.manifest_sha256
                if candidate.graph_manifest is not None
                else None
            ),
            snapshot_sha256=context.snapshot_sha256,
            evidence_sha256=context.evidence_sha256,
            capture_recipe=output.recipe,
            capture_tool=output.tool,
            capture_tool_version=output.tool_version,
            viewport_width=output.viewport_width,
            viewport_height=output.viewport_height,
            image_width=output.viewport_width,
            image_height=output.viewport_height,
            document_width=output.document_width,
            document_height=output.document_height,
            segment_count=len(segments),
            segment_limit=output.segment_limit,
            segments=segments,
        )

    def replay(
        self,
        candidate: ArtifactCandidate,
        *,
        force: bool = False,
    ) -> bytes:
        return self.replay_segments(candidate, force=force)[0]

    def replay_segments(
        self,
        candidate: ArtifactCandidate,
        *,
        force: bool = False,
    ) -> tuple[bytes, ...]:
        screenshot = candidate.screenshot
        if screenshot is None:
            raise ValueError("candidate has no screenshot to replay")
        output = self._render(
            candidate,
            tool=screenshot.capture_tool,
            tool_version=screenshot.capture_tool_version,
            force=force,
        )
        if screenshot.capture_recipe != output.recipe:
            raise ValueError("screenshot capture recipe is not canonical")
        if (
            screenshot.viewport_width,
            screenshot.viewport_height,
        ) != (
            output.viewport_width,
            output.viewport_height,
        ):
            raise ValueError("screenshot viewport is not canonical")
        if (
            screenshot.document_width,
            screenshot.document_height,
            screenshot.segment_count,
            screenshot.segment_limit,
        ) != (
            output.document_width,
            output.document_height,
            len(output.segments),
            output.segment_limit,
        ):
            raise ValueError("screenshot complete-document capture is stale")
        persisted_segment_recipe = tuple(
            (
                item.segment_index,
                item.offset_y,
                item.image_width,
                item.image_height,
                item.document_width,
                item.document_height,
            )
            for item in screenshot.segments
        )
        replayed_segment_recipe = tuple(
            (
                item.segment_index,
                item.offset_y,
                item.image_width,
                item.image_height,
                item.document_width,
                item.document_height,
            )
            for item in output.segments
        )
        if persisted_segment_recipe != replayed_segment_recipe:
            raise ValueError("screenshot segment layout metrics are stale")
        return tuple(item.png_bytes for item in output.segments)

    def _render(
        self,
        candidate: ArtifactCandidate,
        *,
        tool: str | None = None,
        tool_version: str | None = None,
        force: bool = False,
    ) -> CaptureOutput:
        width, height = canonical_capture_viewport(candidate)
        recipe = _RECIPE_BY_MEDIA_TYPE[candidate.media_type]
        backend = self._registry.resolve(
            media_type=candidate.media_type,
            tool=tool,
            tool_version=tool_version,
            refresh_version=force,
        )
        content = _candidate_bytes(candidate)
        if (
            candidate.graph_manifest is not None
            and content != candidate.graph_manifest.rendered_atlas.svg_bytes
        ):
            raise ValueError("graph capture bytes differ from final rendered SVG")
        if candidate.media_type in {"text/markdown", "text/html"}:
            segments, document_width, document_height = (
                backend.capture_report_segments(
                    content=content,
                    media_type=candidate.media_type,
                    width=width,
                    height=height,
                    use_cache=not force,
                )
            )
            segment_limit = MAX_REPORT_SEGMENTS
        else:
            document_width = width
            document_height = height
            segments = (
                CaptureSegmentOutput(
                    segment_index=0,
                    offset_y=0,
                    png_bytes=backend.capture_exact(
                        content=content,
                        media_type=candidate.media_type,
                        width=width,
                        height=height,
                        use_cache=not force,
                    ),
                    image_width=width,
                    image_height=height,
                    document_width=document_width,
                    document_height=document_height,
                ),
            )
            segment_limit = 1
        return CaptureOutput(
            segments=segments,
            recipe=recipe,
            tool=backend.tool,
            tool_version=backend.version(),
            viewport_width=width,
            viewport_height=height,
            document_width=document_width,
            document_height=document_height,
            segment_limit=segment_limit,
        )

    @staticmethod
    def _validate_binding(
        candidate: ArtifactCandidate,
        context: ReviewContextBinding,
    ) -> None:
        from getinfo.multimodal.models import (
            ArtifactCandidate as ArtifactCandidateModel,
            ReviewContextBinding as ReviewContextBindingModel,
        )

        try:
            strict_candidate = ArtifactCandidateModel.model_validate(
                candidate.model_dump(mode="python")
            )
            strict_context = ReviewContextBindingModel.model_validate(
                context.model_dump(mode="python")
            )
        except Exception as exc:
            raise ValueError(
                "capture candidate failed strict graph and context validation"
            ) from exc
        if strict_candidate != candidate or strict_context != context:
            raise ValueError(
                "capture candidate differs from its strict validated form"
            )
        candidate.verify_integrity()
        context.verify_integrity()
        if candidate.artifact_id != context.artifact_id:
            raise ValueError("capture candidate belongs to another artifact")
        if candidate.context_binding_sha256 != context.binding_sha256:
            raise ValueError("capture candidate uses another review context")
        if not set(candidate.evidence_ids).issubset(context.evidence_ids):
            raise ValueError("capture candidate cites evidence outside context")


def assert_trusted_screenshot_derivation(
    candidate: ArtifactCandidate,
    *,
    force: bool = False,
) -> None:
    screenshot = candidate.screenshot
    if screenshot is None:
        raise ValueError("candidate has no screenshot to verify")
    if screenshot.candidate_media_type != candidate.media_type:
        raise ValueError("screenshot capture recipe targets another media type")
    expected = TrustedCaptureService.default().replay_segments(
        candidate,
        force=force,
    )
    actual = tuple(
        base64.b64decode(
            segment.image_base64.encode("ascii"),
            validate=True,
        )
        for segment in screenshot.segments
    )
    if actual != expected:
        raise ValueError(
            "screenshot segments differ from trusted recipe replay"
        )
    for png_bytes, segment in zip(actual, screenshot.segments, strict=True):
        if hashlib.sha256(png_bytes).hexdigest() != segment.content_sha256:
            raise ValueError(
                "screenshot segment hash differs from trusted recipe replay"
            )


__all__ = [
    "CAPTURE_TOOL",
    "CaptureCapabilityUnavailable",
    "CaptureOutput",
    "CaptureSegmentOutput",
    "ChromiumCaptureBackend",
    "HTML_CAPTURE_RECIPE",
    "MARKDOWN_CAPTURE_RECIPE",
    "MAX_REPORT_DOCUMENT_HEIGHT",
    "MAX_REPORT_SEGMENTS",
    "MAX_VIEWPORT",
    "MIN_GRAPH_VIEWPORT",
    "REPORT_VIEWPORT",
    "SVG_CAPTURE_RECIPE",
    "TrustedCaptureBackendRegistry",
    "TrustedCaptureService",
    "assert_trusted_screenshot_derivation",
    "canonical_capture_viewport",
    "canonical_report_offsets",
    "png_dimensions",
    "validate_capture_viewport",
]
