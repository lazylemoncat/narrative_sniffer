import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Set

from openpyxl import Workbook, load_workbook

from src.utils.x_scrapy import Tweet, XTimelineScraper

LOGGER = logging.getLogger(__name__)
ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"
STATE_DIR = ROOT_DIR / "state"
TOKEN_STATE_FILE = STATE_DIR / "tokens.json"
PROCESSED_FILE = STATE_DIR / "processed_tweets.json"
EXCEL_FILE = DATA_DIR / "tweets.xlsx"
ALARM_FILE = ROOT_DIR / "alarm.txt"
KOL_FILE = ROOT_DIR / "kol_list.txt"
TOKEN_PATTERN = re.compile(r"\$[A-Z0-9]{2,10}")
SHEET_CLEAN_PATTERN = re.compile(r"[\\\/*?:\[\]]")


@dataclass
class Alarm:
    token: str
    authors: List[str]
    first_seen: datetime
    triggered_at: datetime

    def format_message(self) -> str:
        authors_text = ", ".join(sorted(self.authors))
        first_seen_text = self.first_seen.strftime("%Y-%m-%d %H:%M:%S %Z")
        triggered_text = self.triggered_at.strftime("%Y-%m-%d %H:%M:%S %Z")
        return (
            "New Narrative Signal Detected!\n"
            f"Token: {self.token}\n"
            f"Mentioned by: {authors_text}\n"
            f"First mention: {first_seen_text}\n"
            f"Triggered at: {triggered_text}\n"
        )


class TokenMonitor:
    def __init__(self, state_path: Path, *, lookback_days: int = 7, min_authors: int = 3) -> None:
        self.state_path = state_path
        self.lookback = timedelta(days=lookback_days)
        self.min_authors = min_authors
        self.state = self._load_state()
        self.current_mentions: Dict[str, Set[str]] = {}
        self.mention_times: Dict[str, List[datetime]] = {}

    def record(self, token: str, author: str, timestamp: datetime) -> None:
        token_key = token.upper()
        authors = self.current_mentions.setdefault(token_key, set())
        authors.add(author)
        times = self.mention_times.setdefault(token_key, [])
        times.append(timestamp)

    def evaluate(self, now: datetime) -> List[Alarm]:
        alarms: List[Alarm] = []
        cutoff = now - self.lookback

        for token, authors in self.current_mentions.items():
            last_seen_raw = self.state.get(token)
            last_seen = self._parse_iso(last_seen_raw) if last_seen_raw else None
            is_new = last_seen is None or last_seen < cutoff
            if is_new and len(authors) >= self.min_authors:
                times = self.mention_times.get(token, [now])
                first_seen = min(times)
                alarms.append(
                    Alarm(
                        token=token,
                        authors=sorted(authors),
                        first_seen=first_seen,
                        triggered_at=now,
                    )
                )
            self.state[token] = now.isoformat()

        self.current_mentions.clear()
        self.mention_times.clear()
        self._save_state()
        return alarms

    def _load_state(self) -> Dict[str, str]:
        if not self.state_path.exists():
            return {}
        try:
            with self.state_path.open("r", encoding="utf-8") as fp:
                data = json.load(fp)
                return {str(k).upper(): str(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
        except json.JSONDecodeError:
            LOGGER.warning("Token state file is corrupted. Resetting %s", self.state_path)
            return {}

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        with self.state_path.open("w", encoding="utf-8") as fp:
            json.dump(self.state, fp, ensure_ascii=False, indent=2)

    @staticmethod
    def _parse_iso(value: str) -> datetime:
        sanitized = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(sanitized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)


class ExcelTweetStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, handle: str, texts: Iterable[str]) -> None:
        rows = [text for text in texts if text]
        if not rows:
            return

        workbook = self._load_workbook()
        sheet_name = self._normalize_sheet_name(handle)
        if sheet_name in workbook.sheetnames:
            sheet = workbook[sheet_name]
        else:
            sheet = workbook.create_sheet(title=sheet_name)
            sheet.append(["tweet_text"])

        for text in rows:
            sheet.append([text])

        workbook.save(self.path)

    def _load_workbook(self):
        if self.path.exists():
            return load_workbook(self.path)
        workbook = Workbook()
        default_sheet = workbook.active
        workbook.remove(default_sheet)
        return workbook

    def _normalize_sheet_name(self, handle: str) -> str:
        clean = SHEET_CLEAN_PATTERN.sub("_", handle.strip())
        return (clean or "tweets")[:31]


class TweetListener:
    def __init__(
        self,
        *,
        scraper: XTimelineScraper,
        tweet_store: ExcelTweetStore,
        token_monitor: TokenMonitor,
        kol_file: Path,
        processed_state: Path,
        alarm_file: Path,
        interval_seconds: int = 3600,
        processed_limit: int = 500,
    ) -> None:
        self.scraper = scraper
        self.tweet_store = tweet_store
        self.token_monitor = token_monitor
        self.kol_file = kol_file
        self.processed_state = processed_state
        self.alarm_file = alarm_file
        self.interval_seconds = interval_seconds
        self.processed_limit = processed_limit
        self.processed = self._load_processed()

    async def run(self) -> None:
        while True:
            cycle_start = datetime.now(timezone.utc)
            try:
                await self.process_once()
            except Exception as error:
                LOGGER.exception("Listener cycle failed: %s", error)
            elapsed = (datetime.now(timezone.utc) - cycle_start).total_seconds()
            sleep_for = max(0.0, self.interval_seconds - elapsed)
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)

    async def process_once(self) -> List[Alarm]:
        handles = self._load_handles()
        if not handles:
            LOGGER.warning("No KOL handles found in %s", self.kol_file)
            return []

        tasks = [self.scraper.fetch_user_tweets(handle) for handle in handles]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for handle, result in zip(handles, results):
            if isinstance(result, Exception):
                LOGGER.error("Failed to fetch tweets for %s: %s", handle, result)
                continue
            new_tweets = self._filter_new(handle, result)
            if not new_tweets:
                continue

            ordered = sorted(new_tweets, key=lambda tweet: tweet.created_at)
            texts = [tweet.content for tweet in ordered]
            self.tweet_store.append(handle, texts)

            mention_name = f"@{handle}"
            for tweet in ordered:
                for token in self._extract_tokens(tweet.content):
                    self.token_monitor.record(token, mention_name, tweet.created_at)

        alarms = self.token_monitor.evaluate(datetime.now(timezone.utc))
        if alarms:
            self._write_alarms(alarms)
        self._save_processed()
        return alarms

    def _load_handles(self) -> List[str]:
        if not self.kol_file.exists():
            LOGGER.error("kol_list file not found at %s", self.kol_file)
            return []
        handles: List[str] = []
        with self.kol_file.open("r", encoding="utf-8") as fp:
            for line in fp:
                clean = line.strip()
                if not clean or clean.startswith("#"):
                    continue
                handles.append(clean.lstrip("@"))
        return handles

    def _extract_tokens(self, text: str) -> Set[str]:
        matches = TOKEN_PATTERN.findall(text.upper())
        return {match for match in matches}

    def _filter_new(self, handle: str, tweets: List[Tweet]) -> List[Tweet]:
        seen = self.processed.setdefault(handle, [])
        fresh: List[Tweet] = []
        for tweet in tweets:
            if not tweet.id or tweet.id in seen:
                continue
            fresh.append(tweet)
            seen.append(tweet.id)
        if len(seen) > self.processed_limit:
            self.processed[handle] = seen[-self.processed_limit :]
        return fresh

    def _load_processed(self) -> Dict[str, List[str]]:
        if not self.processed_state.exists():
            return {}
        try:
            with self.processed_state.open("r", encoding="utf-8") as fp:
                data = json.load(fp)
                return {str(k): list(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, list)}
        except json.JSONDecodeError:
            LOGGER.warning("Processed tweet state is corrupted. Resetting %s", self.processed_state)
            return {}

    def _save_processed(self) -> None:
        self.processed_state.parent.mkdir(parents=True, exist_ok=True)
        with self.processed_state.open("w", encoding="utf-8") as fp:
            json.dump(self.processed, fp, ensure_ascii=False, indent=2)

    def _write_alarms(self, alarms: List[Alarm]) -> None:
        self.alarm_file.parent.mkdir(parents=True, exist_ok=True)
        with self.alarm_file.open("a", encoding="utf-8") as fp:
            for alarm in alarms:
                fp.write(alarm.format_message())
                fp.write("\n")


async def run_listener(*, interval_seconds: int = 3600) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    async with XTimelineScraper(headless=True) as scraper:
        listener = TweetListener(
            scraper=scraper,
            tweet_store=ExcelTweetStore(EXCEL_FILE),
            token_monitor=TokenMonitor(TOKEN_STATE_FILE),
            kol_file=KOL_FILE,
            processed_state=PROCESSED_FILE,
            alarm_file=ALARM_FILE,
            interval_seconds=interval_seconds,
        )
        await listener.run()
