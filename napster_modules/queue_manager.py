import time
import threading
from typing import Dict, List, Optional

class QueueManager:
    """
    Thread-safe User & Chat playback/download queue management.
    Supports playlist queuing, skip, previous, pause/resume state,
    volume tracking, and history.
    """
    def __init__(self):
        self._queues: Dict[int, List[Dict]] = {}
        self._current: Dict[int, Optional[Dict]] = {}
        self._history: Dict[int, List[Dict]] = {}
        self._paused: Dict[int, bool] = {}
        self._volume: Dict[int, int] = {} # 0-100
        self._lock = threading.Lock()

    def add_to_queue(self, chat_id: int, track_info: Dict) -> int:
        with self._lock:
            if chat_id not in self._queues:
                self._queues[chat_id] = []
            track_info["added_at"] = time.time()
            self._queues[chat_id].append(track_info)
            if chat_id not in self._volume:
                self._volume[chat_id] = 100
            return len(self._queues[chat_id])

    def get_queue(self, chat_id: int) -> List[Dict]:
        with self._lock:
            return list(self._queues.get(chat_id, []))

    def pop_next(self, chat_id: int) -> Optional[Dict]:
        with self._lock:
            queue = self._queues.get(chat_id, [])
            if not queue:
                self._current[chat_id] = None
                return None
            next_track = queue.pop(0)
            if self._current.get(chat_id):
                if chat_id not in self._history:
                    self._history[chat_id] = []
                self._history[chat_id].append(self._current[chat_id])
            self._current[chat_id] = next_track
            self._paused[chat_id] = False
            return next_track

    def pop_previous(self, chat_id: int) -> Optional[Dict]:
        with self._lock:
            history = self._history.get(chat_id, [])
            if not history:
                return None
            prev_track = history.pop()
            # If currently playing, put current back to start of queue
            cur = self._current.get(chat_id)
            if cur:
                if chat_id not in self._queues:
                    self._queues[chat_id] = []
                self._queues[chat_id].insert(0, cur)
            self._current[chat_id] = prev_track
            self._paused[chat_id] = False
            return prev_track

    def get_current(self, chat_id: int) -> Optional[Dict]:
        with self._lock:
            return self._current.get(chat_id)

    def pause(self, chat_id: int) -> bool:
        with self._lock:
            if self._current.get(chat_id):
                self._paused[chat_id] = True
                return True
            return False

    def resume(self, chat_id: int) -> bool:
        with self._lock:
            if self._current.get(chat_id):
                self._paused[chat_id] = False
                return True
            return False

    def is_paused(self, chat_id: int) -> bool:
        with self._lock:
            return self._paused.get(chat_id, False)

    def set_volume(self, chat_id: int, volume: int) -> int:
        with self._lock:
            vol = max(0, min(100, volume))
            self._volume[chat_id] = vol
            return vol

    def get_volume(self, chat_id: int) -> int:
        with self._lock:
            return self._volume.get(chat_id, 100)

    def clear_queue(self, chat_id: int):
        with self._lock:
            self._queues[chat_id] = []
            self._current[chat_id] = None
            self._paused[chat_id] = False

    def remove_at(self, chat_id: int, index: int) -> Optional[Dict]:
        with self._lock:
            queue = self._queues.get(chat_id, [])
            if 0 <= index < len(queue):
                return queue.pop(index)
            return None
