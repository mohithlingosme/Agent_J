"""Media production services: speech, asset provenance, render jobs, export profiles and probing.

Phase 5 of the Studio builds on the engines that already exist in the repository
(:mod:`lexbrief.creative`, :mod:`lexbrief.video`, :mod:`lexbrief.jobs`):

* :mod:`lexbrief.media.tts` — a provider abstraction for voice-over with honest states. No provider
  configured means ``unconfigured``; nothing here ever writes a silent or placeholder audio file.
* :mod:`lexbrief.media.assets` — provenance completion (source, licence basis, restrictions,
  acquisition date, permitted uses), the new voice-over / captions / video-export asset roles,
  campaign association, search, filter and preview on top of :mod:`lexbrief.creative.library`.
* :mod:`lexbrief.media.profiles` — validated 16:9 and 9:16 export profiles and thumbnail rendering
  through the existing local graphics renderer.
* :mod:`lexbrief.media.worker` — leased render jobs on the ``jobs`` table, a stored quality-control
  report, and the FFmpeg integration check plus header-based file probe.
* :mod:`lexbrief.media.remotion` — the documented Remotion decision; no binary is installed here.
"""

from lexbrief.media import assets, profiles, remotion, tts, worker

__all__ = ["assets", "profiles", "remotion", "tts", "worker"]
