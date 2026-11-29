import os
import sys
import glob
import json
import logging
import subprocess
from typing import List, Dict, Tuple, Optional

logger = logging.getLogger(__name__)


class MusicDownloader:
    def __init__(self, download_dir: str, cache_dir: str, proxy_manager=None):
        self.download_dir = download_dir
        self.cache_dir = cache_dir
        self.proxy_manager = proxy_manager
        self.cookies_file = os.getenv("NAPSTER_COOKIES_FILE", "").strip()
        os.makedirs(self.download_dir, exist_ok=True)
        os.makedirs(self.cache_dir, exist_ok=True)

    def _base_ytdlp_flags(self) -> List[str]:
        flags = [
            "yt-dlp",
            "--cache-dir", self.cache_dir,
            "--socket-timeout", "15",
            "--retries", "3",
            "--fragment-retries", "3",
            "--force-ipv4",
            "--no-playlist",
        ]
        if self.cookies_file and os.path.exists(self.cookies_file):
            flags.extend(["--cookies", self.cookies_file])
        return flags

    def _candidate_proxies(self) -> List[Optional[str]]:
        if self.proxy_manager:
            cands = self.proxy_manager.get_candidate_proxies()
            return cands if cands else [None]
        return [None]

    def search_tracks(self, query: str, limit: int = 5) -> List[Dict]:
        """
        Searches YouTube for top N tracks and returns metadata without downloading.
        Automatically fails over across configured healthy proxies if one fails.
        """
        last_error = ""
        for proxy_url in self._candidate_proxies():
            cmd = self._base_ytdlp_flags() + [
                "--default-search", f"ytsearch{limit}",
                "--dump-json",
                "--flat-playlist",
                "--ignore-errors",
            ]
            if proxy_url:
                cmd.extend(["--proxy", proxy_url])
            cmd.append(query)

            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=25, encoding="utf-8", errors="replace")
            except subprocess.TimeoutExpired:
                last_error = "yt-dlp search timeout"
                logger.error(last_error)
                if self.proxy_manager and proxy_url:
                    self.proxy_manager.report_failure(proxy_url)
                continue

            results = []
            for line in result.stdout.strip().splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    video_id = data.get("id") or data.get("url")
                    title = data.get("title") or "Bilinmeyen Parça"
                    uploader = data.get("uploader") or data.get("channel") or "Bilinmeyen Sanatçı"
                    duration = data.get("duration") or 0
                    thumbnails = data.get("thumbnails", [])
                    thumb_url = thumbnails[-1]["url"] if thumbnails else None

                    results.append({
                        "id": video_id,
                        "title": title,
                        "uploader": uploader,
                        "duration": int(duration) if duration else 0,
                        "url": f"https://www.youtube.com/watch?v={video_id}" if video_id and not str(video_id).startswith("http") else video_id,
                        "thumbnail": thumb_url,
                    })
                except Exception as e:
                    logger.warning(f"Error parsing json line: {e}")
                    continue

            if results:
                if self.proxy_manager and proxy_url:
                    self.proxy_manager.report_success(proxy_url)
                return results[:limit]

            last_error = (result.stderr or "").strip()[:200]
            if self.proxy_manager and proxy_url:
                self.proxy_manager.report_failure(proxy_url)

        if last_error:
            logger.warning(f"Search returned no results: {last_error}")
        return []

    def download_track(self, video_id_or_url: str, meta: Optional[Dict] = None) -> Tuple[str, str, str, int, Optional[str]]:
        """
        Downloads specific video as high quality MP3 with thumbnail and ID3 metadata.
        Automatically fails over across configured healthy proxies.
        Returns: (filepath, title, uploader, duration, thumbnail_path)
        """
        clean_id = video_id_or_url.replace("https://www.youtube.com/watch?v=", "").split("&")[0].strip()
        url = video_id_or_url
        if not url.startswith("http"):
            url = f"https://www.youtube.com/watch?v={video_id_or_url}"

        output_template = os.path.join(self.download_dir, "%(id)s.%(ext)s")
        last_err = "İndirme başarısız oldu."
        succeeded = False

        for proxy_url in self._candidate_proxies():
            cmd = self._base_ytdlp_flags() + [
                "--extract-audio",
                "--audio-format", "mp3",
                "--audio-quality", "0",
                "--embed-thumbnail",
                "--add-metadata",
                "--max-filesize", "50M",
                "-o", output_template,
            ]
            if proxy_url:
                cmd.extend(["--proxy", proxy_url])
            cmd.append(url)

            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
            except subprocess.TimeoutExpired:
                last_err = "İndirme zaman aşımına uğradı."
                if self.proxy_manager and proxy_url:
                    self.proxy_manager.report_failure(proxy_url)
                continue

            if result.returncode == 0:
                if self.proxy_manager and proxy_url:
                    self.proxy_manager.report_success(proxy_url)
                succeeded = True
                break

            last_err = (result.stderr.strip() or result.stdout.strip())[:300]
            if self.proxy_manager and proxy_url:
                self.proxy_manager.report_failure(proxy_url)

        if not succeeded:
            raise Exception(f"yt-dlp error: {last_err}")

        # Look for the generated mp3 file
        expected_path = os.path.join(self.download_dir, f"{clean_id}.mp3")
        if not os.path.exists(expected_path):
            matches = glob.glob(os.path.join(self.download_dir, f"{clean_id}.*"))
            audio_matches = [m for m in matches if m.endswith(('.mp3', '.m4a', '.opus', '.flac'))]
            if audio_matches:
                expected_path = audio_matches[0]
            else:
                all_mp3s = glob.glob(os.path.join(self.download_dir, "*.mp3"))
                if all_mp3s:
                    all_mp3s.sort(key=os.path.getmtime, reverse=True)
                    expected_path = all_mp3s[0]
                else:
                    raise Exception("İndirilen ses dosyası diskte bulunamadı.")

        title = (meta or {}).get("title") or ""
        uploader = (meta or {}).get("uploader") or ""
        duration = int((meta or {}).get("duration") or 0)

        # Read real duration & ID3 tags from downloaded MP3 via ffprobe
        try:
            probe = subprocess.run(
                ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", expected_path],
                capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace"
            )
            if probe.returncode == 0 and probe.stdout.strip():
                pdata = json.loads(probe.stdout)
                fmt = pdata.get("format", {})
                tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
                if not title and tags.get("title"):
                    title = str(tags["title"]).strip()
                if not uploader and (tags.get("artist") or tags.get("album_artist")):
                    uploader = str(tags.get("artist") or tags.get("album_artist")).strip()
                if not duration and fmt.get("duration"):
                    duration = int(round(float(fmt["duration"])))
        except Exception as e:
            logger.warning(f"ffprobe metadata read skipped: {e}")

        title = title or "Napster Müzik"
        uploader = uploader or "Bilinmeyen Sanatçı"

        thumb_path = None
        for ext in ('.jpg', '.png', '.webp'):
            candidate = os.path.join(self.download_dir, f"{clean_id}{ext}")
            if os.path.exists(candidate):
                thumb_path = candidate
                break

        return expected_path, title, uploader, duration, thumb_path
