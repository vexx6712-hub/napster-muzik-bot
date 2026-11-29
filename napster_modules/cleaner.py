import os
import sys
import glob
import time
import logging
import subprocess

logger = logging.getLogger(__name__)

class CleanerService:
    """
    Integrates with /root/berlin_otomatik_temizlik.sh or provides standalone
    cache and download pruning for temporary MP3s older than max_age_seconds.
    """
    def __init__(self, download_dir: str, cache_dir: str, max_age_seconds: int = 7200):
        self.download_dir = download_dir
        self.cache_dir = cache_dir
        self.max_age_seconds = max_age_seconds

    def run_cleaning(self) -> int:
        """
        Cleans downloads and cache files older than max_age_seconds.
        Also triggers /root/berlin_otomatik_temizlik.sh if running on server.
        Returns number of deleted files.
        """
        deleted_count = 0
        now = time.time()

        for folder in (self.download_dir, self.cache_dir):
            if not os.path.exists(folder):
                continue
            for entry in os.scandir(folder):
                if entry.is_file():
                    try:
                        file_age = now - entry.stat().st_mtime
                        if file_age > self.max_age_seconds:
                            os.remove(entry.path)
                            deleted_count += 1
                    except Exception as e:
                        logger.warning(f"Error removing file {entry.path}: {e}")

        # If on Linux and /root/berlin_otomatik_temizlik.sh exists, invoke it
        script_path = "/root/berlin_otomatik_temizlik.sh"
        if os.name != "nt" and os.path.exists(script_path):
            try:
                subprocess.run(["bash", script_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            except Exception as e:
                logger.warning(f"Failed to execute cleanup script {script_path}: {e}")

        return deleted_count
