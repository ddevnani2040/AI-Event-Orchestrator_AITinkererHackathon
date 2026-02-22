"""Webcam capture using ffmpeg (avfoundation on macOS).

When BOUNCER_MOCK_MODE=1, the camera is skipped entirely. The reaction
analyzer handles generating a random vibe score in that case.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# Configurable via environment
DEFAULT_REACTION_DELAY_MS = 2500
DEFAULT_CAMERA_DEVICE = "0"
DEFAULT_CAPTURE_TOOL = "auto"
CAPTURE_OUTPUT_PATH = "/tmp/bouncer_capture.jpg"


class WebcamCapture:
    """Captures a single frame from the webcam for reaction analysis.

    Supports ffmpeg with avfoundation on macOS. When mock_mode is True,
    no camera hardware is accessed -- capture() returns None immediately.

    Configuration via environment variables:
        BOUNCER_MOCK_MODE          -- 1 to skip camera
        BOUNCER_REACTION_DELAY_MS  -- milliseconds to wait before capture (default 2500)
        BOUNCER_CAMERA_DEVICE      -- camera device index (default "0")
        BOUNCER_CAPTURE_TOOL       -- "ffmpeg", "imagesnap", or "auto"
    """

    def __init__(self, mock_mode: bool = False) -> None:
        self.mock_mode = mock_mode or os.getenv("BOUNCER_MOCK_MODE") == "1"
        self.reaction_delay_ms = int(
            os.getenv("BOUNCER_REACTION_DELAY_MS", str(DEFAULT_REACTION_DELAY_MS))
        )
        self.camera_device = os.getenv("BOUNCER_CAMERA_DEVICE", DEFAULT_CAMERA_DEVICE)
        self.capture_tool = os.getenv("BOUNCER_CAPTURE_TOOL", DEFAULT_CAPTURE_TOOL)

    async def capture(self, delay_seconds: float | None = None) -> bytes | None:
        """Wait for delay, then capture a single frame from the webcam.

        Args:
            delay_seconds: Override for how long to wait before capture.
                If None, uses BOUNCER_REACTION_DELAY_MS from env.

        Returns:
            JPEG image bytes, or None if mock mode / capture failed.
        """
        if self.mock_mode:
            logger.debug("Mock mode -- skipping camera capture")
            return None

        if delay_seconds is None:
            delay_seconds = self.reaction_delay_ms / 1000.0

        await asyncio.sleep(delay_seconds)

        # Try the configured capture tool
        if self.capture_tool == "imagesnap":
            return await self._capture_imagesnap()
        elif self.capture_tool == "ffmpeg":
            return await self._capture_ffmpeg()
        else:
            # Auto-detect: try imagesnap first (better on macOS), fallback to ffmpeg
            result = await self._capture_imagesnap()
            if result is not None:
                return result
            return await self._capture_ffmpeg()

    async def _capture_imagesnap(self) -> bytes | None:
        """Capture using imagesnap (macOS primary tool)."""
        output_path = Path(CAPTURE_OUTPUT_PATH)
        try:
            proc = await asyncio.create_subprocess_exec(
                "imagesnap",
                "-w", "0.5",
                str(output_path),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=10.0)
            if proc.returncode == 0 and output_path.exists():
                data = output_path.read_bytes()
                logger.info(
                    "Captured webcam frame via imagesnap (%d bytes)", len(data)
                )
                return data
        except FileNotFoundError:
            logger.debug("imagesnap not found -- will try ffmpeg")
        except asyncio.TimeoutError:
            logger.warning("imagesnap capture timed out")
        except Exception:
            logger.exception("imagesnap capture failed")
        return None

    async def _capture_ffmpeg(self) -> bytes | None:
        """Capture using ffmpeg with avfoundation (macOS/Linux fallback)."""
        output_path = Path(CAPTURE_OUTPUT_PATH)
        try:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-y",
                "-f", "avfoundation",
                "-framerate", "30",
                "-i", self.camera_device,
                "-frames:v", "1",
                str(output_path),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=10.0)
            if proc.returncode == 0 and output_path.exists():
                data = output_path.read_bytes()
                logger.info(
                    "Captured webcam frame via ffmpeg (%d bytes)", len(data)
                )
                return data
        except FileNotFoundError:
            logger.warning("ffmpeg not found -- camera capture unavailable")
        except asyncio.TimeoutError:
            logger.warning("ffmpeg capture timed out")
        except Exception:
            logger.exception("ffmpeg capture failed")
        return None
