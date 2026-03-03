#!/usr/bin/env python3
"""
Twitter Scraper using ScrapeBadger API
Outputs dataset in FakeNewsNet-compatible structure.

FakeNewsNet structure:
├── tweets/                    # Individual tweet JSON files (<tweet_id>.json)
├── retweets/                  # Retweets per tweet (<tweet_id>.json = array of retweeters)
├── replies/                   # Replies per tweet (<tweet_id>.json = array of replies)
├── user_profiles/             # User profile JSONs (<user_id>.json)
├── user_timeline_tweets/      # Up to 200 recent tweets per user (<user_id>.json)
├── user_followers/            # Follower IDs per user (<user_id>.json)
├── user_following/            # Following IDs per user (<user_id>.json)
└── tweets_index.csv           # Master index: tweet_id, text, user_id, created_at, ...
"""

import os
import sys
import json
import time
import argparse
import logging
from pathlib import Path
from datetime import datetime

import requests
import pandas as pd
from dotenv import load_dotenv

# ─── Configuration ────────────────────────────────────────────────────────────

load_dotenv()

# Hỗ trợ nhiều API keys (phân tách bằng dấu phẩy trong .env)
# Ví dụ: SCRAPEBADGER_API_KEYS=sb_live_key1,sb_live_key2,sb_live_key3
# Hoặc dùng key đơn: SCRAPEBADGER_API_KEY=sb_live_key1
_raw_keys = os.getenv("SCRAPEBADGER_API_KEYS", "") or os.getenv("SCRAPEBADGER_API_KEY", "")
API_KEYS = [k.strip() for k in _raw_keys.split(",") if k.strip()]

BASE_URL = "https://scrapebadger.com/v1/twitter"

# Free tier: 5 req/min → 12s between requests (with margin)
REQUEST_DELAY = 13  # seconds between API calls
MAX_RETRIES = 3
RETRY_BACKOFF = 30  # seconds base for exponential backoff
KEY_COOLDOWN = 60   # seconds to cooldown a key after rate limit

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("scraper")


# ─── ScrapeBadger API Client ─────────────────────────────────────────────────

class APIKeyRotator:
    """
    Quản lý xoay vòng API keys tự động.
    Khi một key bị rate limit (429), hết credits (402), hoặc session error (503),
    tự động chuyển sang key tiếp theo. Khi tất cả key đều bị limit,
    chờ key sớm nhất hết cooldown.
    """

    def __init__(self, api_keys: list[str]):
        if not api_keys:
            raise ValueError("Cần ít nhất 1 API key! Kiểm tra file .env")
        self.keys = api_keys
        self.current_index = 0
        # Thời gian mỗi key được phép dùng lại (0 = sẵn sàng)
        self.cooldown_until: dict[int, float] = {i: 0 for i in range(len(self.keys))}
        # Tracking
        self.rotation_count = 0
        self.disabled_keys: set[int] = set()  # Keys bị hết credits vĩnh viễn

        log.info(f"🔑 Loaded {len(self.keys)} API key(s)")
        for i, k in enumerate(self.keys):
            masked = k[:8] + "..." + k[-4:] if len(k) > 12 else k[:4] + "..."
            log.info(f"   Key {i+1}: {masked}")

    @property
    def current_key(self) -> str:
        return self.keys[self.current_index]

    @property
    def active_key_count(self) -> int:
        return len(self.keys) - len(self.disabled_keys)

    def mark_rate_limited(self, cooldown_seconds: float = KEY_COOLDOWN):
        """Đánh dấu key hiện tại bị rate limit, tự động xoay sang key khác."""
        idx = self.current_index
        self.cooldown_until[idx] = time.time() + cooldown_seconds
        masked = self.keys[idx][:8] + "..."
        log.warning(f"🔑 Key {idx+1} ({masked}) bị rate limit, cooldown {cooldown_seconds:.0f}s")
        self._rotate()

    def mark_out_of_credits(self):
        """Đánh dấu key hết credits vĩnh viễn (402), xoay sang key khác."""
        idx = self.current_index
        self.disabled_keys.add(idx)
        self.cooldown_until[idx] = float("inf")
        masked = self.keys[idx][:8] + "..."
        log.error(f"🔑 Key {idx+1} ({masked}) hết credits! Disabled vĩnh viễn.")
        if self.active_key_count == 0:
            log.error("❌ TẤT CẢ API KEYS ĐÃ HẾT CREDITS! Không thể tiếp tục.")
            return False
        self._rotate()
        return True

    def mark_session_error(self, cooldown_seconds: float = KEY_COOLDOWN * 2):
        """Đánh dấu key bị lỗi session (503), xoay sang key khác."""
        idx = self.current_index
        self.cooldown_until[idx] = time.time() + cooldown_seconds
        masked = self.keys[idx][:8] + "..."
        log.warning(f"🔑 Key {idx+1} ({masked}) lỗi session, cooldown {cooldown_seconds:.0f}s")
        self._rotate()

    def _rotate(self):
        """Xoay sang key tiếp theo còn khả dụng."""
        if self.active_key_count == 0:
            return

        now = time.time()
        original = self.current_index
        tried = 0

        while tried < len(self.keys):
            self.current_index = (self.current_index + 1) % len(self.keys)
            tried += 1

            # Bỏ qua key đã disabled
            if self.current_index in self.disabled_keys:
                continue

            # Key sẵn sàng dùng
            if self.cooldown_until[self.current_index] <= now:
                self.rotation_count += 1
                masked = self.keys[self.current_index][:8] + "..."
                log.info(f"🔄 Xoay sang Key {self.current_index+1} ({masked})")
                return

        # Tất cả key đều đang cooldown → chờ key sớm nhất
        available = {
            i: cd for i, cd in self.cooldown_until.items()
            if i not in self.disabled_keys and cd != float("inf")
        }
        if available:
            earliest_idx = min(available, key=available.get)
            wait_time = max(0, available[earliest_idx] - now)
            log.warning(f"⏳ Tất cả keys đang cooldown. Chờ {wait_time:.0f}s cho Key {earliest_idx+1}...")
            time.sleep(wait_time + 1)
            self.current_index = earliest_idx
            self.rotation_count += 1
            log.info(f"🔄 Tiếp tục với Key {earliest_idx+1}")
        else:
            # Không còn key nào
            log.error("❌ Không còn key khả dụng!")

    def get_status(self) -> str:
        """Trả về trạng thái tất cả keys."""
        now = time.time()
        lines = [f"🔑 Key Status ({self.active_key_count}/{len(self.keys)} active, {self.rotation_count} rotations):"]
        for i, key in enumerate(self.keys):
            masked = key[:8] + "..."
            if i in self.disabled_keys:
                status = "❌ HẾT CREDITS"
            elif self.cooldown_until[i] <= now:
                status = "✅ Sẵn sàng"
            else:
                remaining = self.cooldown_until[i] - now
                status = f"⏳ Cooldown ({remaining:.0f}s)"
            current = " ← đang dùng" if i == self.current_index else ""
            lines.append(f"   Key {i+1} ({masked}): {status}{current}")
        return "\n".join(lines)


class ScrapeBadgerClient:
    """Wrapper around ScrapeBadger API with rate limiting, retry, and key rotation."""

    def __init__(self, api_keys: list[str], base_url: str = BASE_URL):
        self.key_rotator = APIKeyRotator(api_keys)
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self._last_request_time = 0
        self.request_count = 0

    def _rate_limit_wait(self):
        """Ensure minimum delay between requests."""
        elapsed = time.time() - self._last_request_time
        if elapsed < REQUEST_DELAY:
            wait = REQUEST_DELAY - elapsed
            log.debug(f"Rate limit: waiting {wait:.1f}s")
            time.sleep(wait)

    def get(self, endpoint: str, params: dict = None) -> dict | list | None:
        """Make a GET request with rate limiting, retry, and automatic key rotation."""
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        for attempt in range(1, MAX_RETRIES + 1):
            # Check if any keys are still available
            if self.key_rotator.active_key_count == 0:
                log.error("❌ Không còn API key khả dụng! Dừng.")
                return None

            self._rate_limit_wait()
            try:
                current_key = self.key_rotator.current_key
                self.session.headers.update({"x-api-key": current_key})
                key_num = self.key_rotator.current_index + 1

                log.info(f"GET {endpoint} (attempt {attempt}, key {key_num}) [total: {self.request_count + 1}]")
                resp = self.session.get(url, params=params, timeout=30)
                self._last_request_time = time.time()
                self.request_count += 1

                if resp.status_code == 200:
                    return resp.json()

                elif resp.status_code == 429:
                    # Rate limit → xoay key
                    log.warning(f"Rate limited (429) trên Key {key_num}")
                    self.key_rotator.mark_rate_limited(KEY_COOLDOWN)
                    continue  # Retry ngay với key mới

                elif resp.status_code == 402:
                    # Hết credits → disable key, xoay key
                    can_continue = self.key_rotator.mark_out_of_credits()
                    if not can_continue:
                        return None
                    continue  # Retry với key mới

                elif resp.status_code == 503:
                    # Session error → xoay key
                    log.warning(f"Session error (503) trên Key {key_num}: {resp.text[:100]}")
                    self.key_rotator.mark_session_error(KEY_COOLDOWN)
                    continue

                else:
                    log.warning(f"HTTP {resp.status_code}: {resp.text[:200]}")
                    if attempt < MAX_RETRIES:
                        time.sleep(RETRY_BACKOFF)
                    continue

            except requests.exceptions.RequestException as e:
                log.error(f"Request error: {e}")
                if attempt < MAX_RETRIES:
                    time.sleep(RETRY_BACKOFF)
                continue

        log.error(f"Failed after {MAX_RETRIES} attempts: {endpoint}")
        return None

    def get_paginated(self, endpoint: str, max_pages: int = 5, params: dict = None) -> list:
        """Fetch all pages from a paginated endpoint."""
        all_items = []
        cursor = None
        params = params or {}

        for page in range(max_pages):
            if cursor:
                params["cursor"] = cursor

            data = self.get(endpoint, params=params)
            if data is None:
                break

            # Handle different response formats
            if isinstance(data, list):
                all_items.extend(data)
                break  # No pagination for list responses without cursor
            elif isinstance(data, dict):
                # Extract items from data
                items = data.get("data", data.get("results", data.get("tweets", data.get("users", []))))
                if isinstance(items, list):
                    all_items.extend(items)
                elif items:
                    all_items.append(items)

                # Check for next page
                cursor = data.get("next_cursor")
                if not cursor:
                    log.info(f"No more pages (fetched {page + 1} pages, {len(all_items)} items)")
                    break
                log.info(f"Page {page + 1} done, {len(all_items)} items so far, next cursor: {cursor[:20]}...")
            else:
                break

        return all_items


# ─── Data Collection Functions ────────────────────────────────────────────────

def fetch_user_profile(client: ScrapeBadgerClient, username: str) -> dict | None:
    """Fetch user profile by username."""
    log.info(f"=== Fetching profile for @{username} ===")
    return client.get(f"/users/{username}/by_username")


def fetch_user_tweets(client: ScrapeBadgerClient, username: str, max_pages: int = 10) -> list:
    """Fetch user's latest tweets with pagination."""
    log.info(f"=== Fetching tweets for @{username} (max {max_pages} pages) ===")
    return client.get_paginated(f"/users/{username}/latest_tweets", max_pages=max_pages)


def fetch_tweet_detail(client: ScrapeBadgerClient, tweet_id: str) -> dict | None:
    """Fetch detailed tweet info."""
    return client.get(f"/tweets/tweet/{tweet_id}")


def fetch_tweet_retweeters(client: ScrapeBadgerClient, tweet_id: str, max_pages: int = 3) -> list:
    """Fetch users who retweeted a tweet."""
    return client.get_paginated(f"/tweets/tweet/{tweet_id}/retweeters", max_pages=max_pages)


def fetch_tweet_replies(client: ScrapeBadgerClient, tweet_id: str, max_pages: int = 3) -> list:
    """Fetch replies to a tweet."""
    return client.get_paginated(f"/tweets/tweet/{tweet_id}/replies", max_pages=max_pages)


def fetch_tweet_likers(client: ScrapeBadgerClient, tweet_id: str, max_pages: int = 2) -> list:
    """Fetch users who liked a tweet."""
    return client.get_paginated(f"/tweets/tweet/{tweet_id}/favoriters", max_pages=max_pages)


def fetch_user_followers(client: ScrapeBadgerClient, username: str, max_pages: int = 3) -> list:
    """Fetch follower list for a user."""
    log.info(f"=== Fetching followers for @{username} ===")
    return client.get_paginated(f"/users/{username}/followers", max_pages=max_pages)


def fetch_user_following(client: ScrapeBadgerClient, username: str, max_pages: int = 3) -> list:
    """Fetch following list for a user."""
    log.info(f"=== Fetching following for @{username} ===")
    return client.get_paginated(f"/users/{username}/followings", max_pages=max_pages)


def fetch_follower_ids(client: ScrapeBadgerClient, username: str, max_pages: int = 3) -> list:
    """Fetch follower IDs (more efficient)."""
    log.info(f"=== Fetching follower IDs for @{username} ===")
    return client.get_paginated(f"/users/{username}/follower_ids", max_pages=max_pages)


def fetch_following_ids(client: ScrapeBadgerClient, username: str, max_pages: int = 3) -> list:
    """Fetch following IDs (more efficient)."""
    log.info(f"=== Fetching following IDs for @{username} ===")
    return client.get_paginated(f"/users/{username}/following_ids", max_pages=max_pages)


# ─── Dataset Builder ──────────────────────────────────────────────────────────

class FakeNewsNetDatasetBuilder:
    """
    Builds a dataset in FakeNewsNet-compatible folder structure.
    
    Structure:
    dataset/<username>/
    ├── tweets/                     # <tweet_id>.json per tweet
    ├── retweets/                   # <tweet_id>.json = list of retweeter users
    ├── replies/                    # <tweet_id>.json = list of reply tweets
    ├── user_profiles/              # <user_id>.json per user encountered
    ├── user_timeline_tweets/       # <user_id>.json = array of recent tweets
    ├── user_followers/             # <user_id>.json = {"user_id": ..., "followers": [...]}
    ├── user_following/             # <user_id>.json = {"user_id": ..., "following": [...]}
    └── tweets_index.csv            # Master index with all tweet metadata
    """

    def __init__(self, output_dir: str, username: str):
        self.base_dir = Path(output_dir) / username
        self.dirs = {
            "tweets": self.base_dir / "tweets",
            "retweets": self.base_dir / "retweets",
            "replies": self.base_dir / "replies",
            "user_profiles": self.base_dir / "user_profiles",
            "user_timeline_tweets": self.base_dir / "user_timeline_tweets",
            "user_followers": self.base_dir / "user_followers",
            "user_following": self.base_dir / "user_following",
        }
        self._create_dirs()
        self.seen_user_ids = set()

    def _create_dirs(self):
        for d in self.dirs.values():
            d.mkdir(parents=True, exist_ok=True)

    def _save_json(self, folder: str, filename: str, data):
        path = self.dirs[folder] / filename
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return path

    def save_user_profile(self, profile: dict) -> str:
        """Save a user profile JSON file. Returns user_id."""
        user_id = str(profile.get("id", profile.get("user_id", "unknown")))
        self._save_json("user_profiles", f"{user_id}.json", profile)
        self.seen_user_ids.add(user_id)
        log.info(f"  Saved user profile: {user_id} (@{profile.get('username', '?')})")
        return user_id

    def save_tweet(self, tweet: dict) -> str:
        """Save individual tweet JSON. Returns tweet_id."""
        tweet_id = str(tweet.get("id", tweet.get("tweet_id", "unknown")))
        self._save_json("tweets", f"{tweet_id}.json", tweet)
        return tweet_id

    def save_retweets(self, tweet_id: str, retweeters: list):
        """Save retweeters list for a tweet."""
        self._save_json("retweets", f"{tweet_id}.json", retweeters)
        # Also save each retweeter as user profile
        for user in retweeters:
            if isinstance(user, dict) and "id" in user:
                uid = str(user["id"])
                if uid not in self.seen_user_ids:
                    self.save_user_profile(user)

    def save_replies(self, tweet_id: str, replies: list):
        """Save replies for a tweet."""
        self._save_json("replies", f"{tweet_id}.json", replies)
        # Also save replier profiles
        for reply in replies:
            if isinstance(reply, dict):
                author = reply.get("author", reply.get("user", {}))
                if isinstance(author, dict) and "id" in author:
                    uid = str(author["id"])
                    if uid not in self.seen_user_ids:
                        self.save_user_profile(author)

    def save_user_timeline(self, user_id: str, tweets: list):
        """Save user timeline tweets (up to 200 recent)."""
        self._save_json("user_timeline_tweets", f"{user_id}.json", tweets[:200])
        log.info(f"  Saved timeline tweets for user {user_id}: {len(tweets[:200])} tweets")

    def save_user_followers(self, user_id: str, followers: list):
        """Save followers in FakeNewsNet format: {user_id, followers: [ids]}."""
        # Extract just IDs if full objects
        follower_ids = []
        for f in followers:
            if isinstance(f, dict):
                follower_ids.append(str(f.get("id", f.get("user_id", f))))
                # Save follower profile too
                if "id" in f:
                    uid = str(f["id"])
                    if uid not in self.seen_user_ids:
                        self.save_user_profile(f)
            else:
                follower_ids.append(str(f))

        data = {"user_id": user_id, "followers": follower_ids}
        self._save_json("user_followers", f"{user_id}.json", data)
        log.info(f"  Saved {len(follower_ids)} followers for user {user_id}")

    def save_user_following(self, user_id: str, following: list):
        """Save following in FakeNewsNet format: {user_id, following: [ids]}."""
        following_ids = []
        for f in following:
            if isinstance(f, dict):
                following_ids.append(str(f.get("id", f.get("user_id", f))))
                if "id" in f:
                    uid = str(f["id"])
                    if uid not in self.seen_user_ids:
                        self.save_user_profile(f)
            else:
                following_ids.append(str(f))

        data = {"user_id": user_id, "following": following_ids}
        self._save_json("user_following", f"{user_id}.json", data)
        log.info(f"  Saved {len(following_ids)} following for user {user_id}")

    def build_tweets_index(self, tweets: list) -> pd.DataFrame:
        """Build master CSV index of all tweets (like FakeNewsNet CSV)."""
        rows = []
        for t in tweets:
            row = {
                "tweet_id": t.get("id", t.get("tweet_id")),
                "user_id": _extract_user_id(t),
                "username": _extract_username(t),
                "text": t.get("text", t.get("full_text", "")),
                "created_at": t.get("created_at", ""),
                "retweet_count": t.get("retweet_count", 0),
                "like_count": t.get("favorite_count", t.get("like_count", 0)),
                "reply_count": t.get("reply_count", 0),
                "quote_count": t.get("quote_count", 0),
                "bookmark_count": t.get("bookmark_count", 0),
                "view_count": t.get("view_count", t.get("views", 0)),
                "language": t.get("lang", t.get("language", "")),
                "is_retweet": t.get("is_retweet", False),
                "is_reply": bool(t.get("in_reply_to_status_id") or t.get("in_reply_to_tweet_id")),
                "is_quote": bool(t.get("is_quote_status") or t.get("quoted_tweet")),
                "has_media": bool(t.get("media", t.get("attachments", []))),
                "source": t.get("source", ""),
            }
            rows.append(row)

        df = pd.DataFrame(rows)
        csv_path = self.base_dir / "tweets_index.csv"
        df.to_csv(csv_path, index=False)
        log.info(f"  Saved tweets_index.csv with {len(df)} tweets")
        return df

    def save_summary(self, profile: dict, stats: dict):
        """Save a summary JSON with collection metadata."""
        summary = {
            "target_user": profile.get("username"),
            "target_user_id": profile.get("id"),
            "collected_at": datetime.utcnow().isoformat() + "Z",
            "stats": stats,
            "profile": profile,
        }
        path = self.base_dir / "collection_summary.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        log.info(f"  Saved collection_summary.json")


def _extract_user_id(tweet: dict) -> str:
    """Extract user_id from various tweet formats."""
    if "author_id" in tweet:
        return str(tweet["author_id"])
    author = tweet.get("author", tweet.get("user", {}))
    if isinstance(author, dict):
        return str(author.get("id", ""))
    return str(author) if author else ""


def _extract_username(tweet: dict) -> str:
    """Extract username from various tweet formats."""
    author = tweet.get("author", tweet.get("user", {}))
    if isinstance(author, dict):
        return author.get("username", author.get("screen_name", ""))
    return ""


# ─── Main Scraping Pipeline ──────────────────────────────────────────────────

def scrape_user(
    username: str,
    output_dir: str = "dataset",
    max_tweet_pages: int = 10,
    max_tweets_for_engagement: int = 10,
    fetch_engagement: bool = True,
    fetch_social_graph: bool = True,
):
    """
    Full scraping pipeline for a Twitter user.
    
    Args:
        username: Twitter handle (without @)
        output_dir: Root output directory
        max_tweet_pages: Max pages of tweets to fetch
        max_tweets_for_engagement: Max tweets to fetch engagement data for
        fetch_engagement: Whether to fetch replies/retweets/likes per tweet
        fetch_social_graph: Whether to fetch followers/following
    """
    if not API_KEYS:
        log.error("API key chưa được cấu hình! Thêm vào .env:")
        log.error("  SCRAPEBADGER_API_KEY=sb_live_xxx")
        log.error("  hoặc nhiều keys: SCRAPEBADGER_API_KEYS=key1,key2,key3")
        sys.exit(1)

    client = ScrapeBadgerClient(API_KEYS)
    builder = FakeNewsNetDatasetBuilder(output_dir, username)
    stats = {
        "tweets_collected": 0,
        "tweets_with_engagement": 0,
        "user_profiles_collected": 0,
        "total_api_requests": 0,
    }

    # ── Step 1: User Profile ──────────────────────────────────────────────
    log.info("=" * 60)
    log.info(f"STEP 1: Fetching user profile for @{username}")
    log.info("=" * 60)

    profile = fetch_user_profile(client, username)
    if not profile:
        log.error(f"Could not fetch profile for @{username}. Aborting.")
        return

    user_id = builder.save_user_profile(profile)
    log.info(f"  User: {profile.get('name')} (@{profile.get('username')})")
    log.info(f"  Followers: {profile.get('followers_count', 'N/A')}")
    log.info(f"  Tweets: {profile.get('tweet_count', 'N/A')}")
    log.info(f"  Verified: {profile.get('verified', 'N/A')}")

    # ── Step 2: User Tweets (= timeline tweets) ──────────────────────────
    log.info("")
    log.info("=" * 60)
    log.info(f"STEP 2: Fetching tweets for @{username}")
    log.info("=" * 60)

    tweets = fetch_user_tweets(client, username, max_pages=max_tweet_pages)
    log.info(f"  Fetched {len(tweets)} tweets total")

    # Save individual tweet JSONs (FakeNewsNet tweets/ folder)
    tweet_ids = []
    for tweet in tweets:
        tid = builder.save_tweet(tweet)
        tweet_ids.append(tid)
        stats["tweets_collected"] += 1

    # Save as user timeline tweets too (FakeNewsNet user_timeline_tweets/)
    builder.save_user_timeline(user_id, tweets)

    # Build master index CSV
    builder.build_tweets_index(tweets)

    # ── Step 3: Engagement Data per Tweet ─────────────────────────────────
    if fetch_engagement and tweets:
        log.info("")
        log.info("=" * 60)
        log.info(f"STEP 3: Fetching engagement data (top {max_tweets_for_engagement} tweets)")
        log.info("=" * 60)

        # Sort by engagement (retweet + like count) to get most impactful tweets
        def engagement_score(t):
            return (t.get("retweet_count", 0) or 0) + (t.get("favorite_count", t.get("like_count", 0)) or 0)

        sorted_tweets = sorted(tweets, key=engagement_score, reverse=True)
        top_tweets = sorted_tweets[:max_tweets_for_engagement]

        for i, tweet in enumerate(top_tweets, 1):
            tid = str(tweet.get("id", tweet.get("tweet_id", "")))
            text_preview = (tweet.get("text", "")[:60] + "...") if tweet.get("text") else "N/A"
            log.info(f"\n  [{i}/{len(top_tweets)}] Tweet {tid}: {text_preview}")

            # Fetch retweeters
            log.info(f"    Fetching retweeters...")
            retweeters = fetch_tweet_retweeters(client, tid, max_pages=2)
            builder.save_retweets(tid, retweeters)
            log.info(f"    → {len(retweeters)} retweeters")

            # Fetch replies
            log.info(f"    Fetching replies...")
            replies = fetch_tweet_replies(client, tid, max_pages=2)
            builder.save_replies(tid, replies)
            log.info(f"    → {len(replies)} replies")

            stats["tweets_with_engagement"] += 1

    # ── Step 4: Social Graph (followers/following) ────────────────────────
    if fetch_social_graph:
        log.info("")
        log.info("=" * 60)
        log.info(f"STEP 4: Fetching social graph for @{username}")
        log.info("=" * 60)

        # Followers
        log.info("  Fetching followers...")
        followers = fetch_user_followers(client, username, max_pages=3)
        builder.save_user_followers(user_id, followers)

        # Following
        log.info("  Fetching following...")
        following = fetch_user_following(client, username, max_pages=3)
        builder.save_user_following(user_id, following)

    # ── Final Stats ───────────────────────────────────────────────────────
    stats["user_profiles_collected"] = len(builder.seen_user_ids)
    stats["total_api_requests"] = client.request_count
    stats["key_rotations"] = client.key_rotator.rotation_count
    stats["api_keys_used"] = len(API_KEYS)
    stats["api_keys_active"] = client.key_rotator.active_key_count

    builder.save_summary(profile, stats)

    log.info("")
    log.info("=" * 60)
    log.info("SCRAPING COMPLETE!")
    log.info("=" * 60)
    log.info(f"  Output directory: {builder.base_dir}")
    log.info(f"  Tweets collected: {stats['tweets_collected']}")
    log.info(f"  Tweets with engagement data: {stats['tweets_with_engagement']}")
    log.info(f"  User profiles collected: {stats['user_profiles_collected']}")
    log.info(f"  Total API requests: {stats['total_api_requests']}")
    log.info(f"  Key rotations: {stats['key_rotations']}")
    log.info("")
    log.info(client.key_rotator.get_status())
    log.info("")
    log.info("Dataset structure (FakeNewsNet-compatible):")
    log.info(f"  {builder.base_dir}/")
    for name, path in builder.dirs.items():
        count = len(list(path.glob("*.json")))
        log.info(f"  ├── {name}/ ({count} files)")
    log.info(f"  └── tweets_index.csv")

    return stats


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Scrape Twitter data using ScrapeBadger API (FakeNewsNet-style output)"
    )
    parser.add_argument(
        "--username", "-u",
        required=True,
        help="Twitter username to scrape (without @)"
    )
    parser.add_argument(
        "--output", "-o",
        default="dataset",
        help="Output directory (default: dataset)"
    )
    parser.add_argument(
        "--max-tweet-pages",
        type=int,
        default=10,
        help="Max pages of tweets to fetch (default: 10)"
    )
    parser.add_argument(
        "--max-engagement-tweets",
        type=int,
        default=10,
        help="Max tweets to fetch engagement data for (default: 10)"
    )
    parser.add_argument(
        "--no-engagement",
        action="store_true",
        help="Skip fetching engagement data (replies, retweets)"
    )
    parser.add_argument(
        "--no-social-graph",
        action="store_true",
        help="Skip fetching followers/following"
    )

    args = parser.parse_args()

    scrape_user(
        username=args.username,
        output_dir=args.output,
        max_tweet_pages=args.max_tweet_pages,
        max_tweets_for_engagement=args.max_engagement_tweets,
        fetch_engagement=not args.no_engagement,
        fetch_social_graph=not args.no_social_graph,
    )


if __name__ == "__main__":
    main()
