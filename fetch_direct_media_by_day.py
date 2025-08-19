"""
Fetch Instagram Direct thread shared media (media_shares) for a specific day,
respecting a per-request limit of 20 and a 5-second interval between requests.

Requirements:
- Python 3.9+ (uses zoneinfo). If zone info is missing on Windows, falls back to UTC.
- requests: pip install requests

How it works:
- Paginates GET /api/v1/direct_v2/threads/{thread_id}/media?media_type=media_shares&limit=20
- Uses max_timestamp pagination (microseconds) to walk back in time until it covers the whole day.
- Filters items whose share timestamp falls on the target day (local tz configurable).
- Extracts a public permalink for the media and resolves the sharer username from sender_id.

Usage example:
  python fetch_direct_media_by_day.py \
    --thread-id 340282366841710301281156982018321100464 \
    --target-date 2025-08-18 \
    --headers-json headers.json \
    --timezone Europe/Istanbul \
    --delay-seconds 5

headers.json should be a JSON object with the required mobile headers, e.g.
{
  "Authorization": "Bearer IGT:2:...",
  "User-Agent": "Instagram 361.0.0.46.88 Android (...)",
  "x-ig-app-id": "567067343352427",
  ... other x-ig-* headers you captured ...
}
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import random
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests
except ImportError:
    print("Missing dependency: requests. Install with: pip install requests", file=sys.stderr)
    sys.exit(1)

try:
    from zoneinfo import ZoneInfo  # Python 3.9+
except Exception:
    ZoneInfo = None  # Fallback to UTC if tz database unavailable


INSTAGRAM_BASE = "https://i.instagram.com/api/v1"


# Built-in default values embedded in the script
DEFAULT_THREAD_ID = "340282366841710301281156982018321100464"

# Default headers will be loaded from token.json file
DEFAULT_HEADERS: Dict[str, str] = {}


def load_headers(headers_json_path: Optional[str] = None) -> Dict[str, str]:
    """Load headers from token.json by default, or from specified path"""
    merged: Dict[str, str] = {}
    
    # Try to load from token.json by default
    if not headers_json_path:
        headers_json_path = "token.json"
    
    try:
        with open(headers_json_path, "r", encoding="utf-8") as f:
            headers = json.load(f)
        # Normalize and merge
        normalized = {k.strip(): str(v) for k, v in headers.items()}
        merged.update(normalized)
    except FileNotFoundError:
        print(f"Warning: {headers_json_path} file not found. Please create it with your Instagram API headers.", file=sys.stderr)
        return {}
    except Exception as e:
        print(f"Error loading headers from {headers_json_path}: {e}", file=sys.stderr)
        return {}
    
    # Best-effort checks - check both uppercase and lowercase versions
    required_headers = [
        ("Authorization", "authorization"),
        ("User-Agent", "user-agent")
    ]
    
    for upper_key, lower_key in required_headers:
        # Try lowercase first (as stored in token.json), then uppercase
        val = merged.get(lower_key, merged.get(upper_key, "")).strip()
        if not val or "REPLACE_ME" in val:
            print(f"Warning: header '{lower_key}' is missing or placeholder. Requests may fail.", file=sys.stderr)
    
    return merged


def to_epoch_microseconds(dt: datetime) -> int:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1_000_000)


def from_epoch_microseconds(us: int, tz: Any) -> datetime:
    sec = us / 1_000_000.0
    dt = datetime.fromtimestamp(sec, tz=timezone.utc)
    if tz is None:
        return dt
    return dt.astimezone(tz)


def compute_day_bounds(target_date_str: str, tz_name: Optional[str]) -> Tuple[int, int, Any]:
    tz_obj = None
    if tz_name and ZoneInfo is not None:
        try:
            tz_obj = ZoneInfo(tz_name)
        except Exception:
            print(f"Warning: timezone '{tz_name}' not found. Falling back to UTC.", file=sys.stderr)
            tz_obj = timezone.utc
    else:
        tz_obj = timezone.utc

    try:
        year, month, day = map(int, target_date_str.split("-"))
        start_local = datetime(year, month, day, 0, 0, 0, tzinfo=tz_obj)
    except Exception as exc:
        raise ValueError("target-date must be in YYYY-MM-DD format") from exc

    end_local = start_local + timedelta(days=1) - timedelta(microseconds=1)
    # Convert to UTC microseconds for comparison against item.timestamp (microseconds epoch)
    start_utc_us = to_epoch_microseconds(start_local.astimezone(timezone.utc))
    end_utc_us = to_epoch_microseconds(end_local.astimezone(timezone.utc))
    return start_utc_us, end_utc_us, tz_obj


def build_permalink(media: Dict[str, Any]) -> Optional[str]:
    code = media.get("code")
    if not code:
        return None
    product_type = media.get("product_type")
    if product_type == "clips":
        return f"https://www.instagram.com/reel/{code}/"
    # Default to post URL (also works for carousel containers)
    return f"https://www.instagram.com/p/{code}/"


class UsernameResolver:
    """Resolves IG numeric user_id to username using /users/{id}/info/ with caching."""

    def __init__(self, session: requests.Session):
        self.session = session
        self.cache: Dict[str, str] = {}

    def resolve(self, user_id: str) -> Optional[str]:
        if not user_id:
            return None
        if user_id in self.cache:
            return self.cache[user_id]
        url = f"{INSTAGRAM_BASE}/users/{user_id}/info/"
        try:
            resp = self.session.get(url, timeout=30)
        except requests.RequestException:
            return None
        if resp.status_code != 200:
            return None
        try:
            data = resp.json()
            username = data.get("user", {}).get("username")
            if username:
                self.cache[user_id] = username
            return username
        except Exception:
            return None


def fetch_page(
    session: requests.Session,
    thread_id: str,
    limit: int,
    max_timestamp: Optional[int] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    params = {
        "media_type": "media_shares",
        "limit": str(limit),
    }
    if max_timestamp is not None:
        params["max_timestamp"] = str(max_timestamp)

    url = f"{INSTAGRAM_BASE}/direct_v2/threads/{thread_id}/media/"
    
    # Add additional headers for PythonAnywhere compatibility
    additional_headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Encoding": "gzip, deflate, br",
        "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "DNT": "1",
        "Pragma": "no-cache",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "X-Requested-With": "XMLHttpRequest"
    }
    
    # Update session headers temporarily
    original_headers = session.headers.copy()
    session.headers.update(additional_headers)
    
    try:
        resp = session.get(url, params=params, timeout=45)
    except requests.RequestException as exc:
        # Restore original headers
        session.headers = original_headers
        return None, f"request_error: {exc}"

    # Restore original headers
    session.headers = original_headers

    if resp.status_code == 429:
        return None, "rate_limited"
    if resp.status_code != 200:
        return None, f"http_{resp.status_code}"
    try:
        return resp.json(), None
    except Exception as exc:
        return None, f"json_error: {exc}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch shared media in an IG Direct thread for a specific day")
    parser.add_argument("--thread-id", default=DEFAULT_THREAD_ID, help=f"Direct thread ID (default: {DEFAULT_THREAD_ID})")
    parser.add_argument("--target-date", required=False, default=None, help="YYYY-MM-DD (local to --timezone). If omitted, today is used.")
    parser.add_argument("--headers-json", required=False, default=None, help="Path to headers.json with mobile headers (optional; overrides in-script defaults)")
    # Inline overrides for sensitive headers (optional)
    parser.add_argument("--authorization", dest="authorization", default=None, help="Authorization header value (e.g., 'Bearer IGT:2:...')")
    parser.add_argument("--user-agent", dest="user_agent", default=None, help="User-Agent header value")
    parser.add_argument("--android-id", dest="android_id", default=None, help="x-ig-android-id value (e.g., android-xxxx)")
    parser.add_argument("--timezone", default="Europe/Istanbul", help="IANA timezone name (default: Europe/Istanbul)")
    parser.add_argument("--delay-seconds", type=float, default=5.0, help="Delay between page requests (default: 5.0)")
    parser.add_argument("--max-pages", type=int, default=200, help="Safety cap on number of pages to fetch")
    parser.add_argument("--output-csv", default=None, help="Optional path to write CSV results")

    args = parser.parse_args()

    # Load headers from token.json by default, or from specified path
    headers = load_headers(args.headers_json)
    if not headers:
        print("Error: Could not load headers. Please check your token.json file.", file=sys.stderr)
        sys.exit(1)
    
    session = requests.Session()
    session.headers.update(headers)

    # Normalize header names to standard format
    # Instagram API expects Authorization and User-Agent (uppercase)
    if "authorization" in session.headers:
        session.headers["Authorization"] = session.headers.pop("authorization")
    if "user-agent" in session.headers:
        session.headers["User-Agent"] = session.headers.pop("user-agent")

    # Apply CLI overrides if provided
    if args.authorization:
        session.headers["Authorization"] = args.authorization
    if args.user_agent:
        session.headers["User-Agent"] = args.user_agent
    if args.android_id:
        session.headers["x-ig-android-id"] = args.android_id

    # If no target-date provided, default to today in the provided timezone
    if not args.target_date:
        tz_name = args.timezone or "Europe/Istanbul"
        try:
            tz_today = ZoneInfo(tz_name) if ZoneInfo is not None else timezone.utc
        except Exception:
            tz_today = timezone.utc
        today_local = datetime.now(tz=tz_today).date()
        args.target_date = today_local.strftime("%Y-%m-%d")

    start_us, end_us, tz_obj = compute_day_bounds(args.target_date, args.timezone)

    print(f"Target day bounds (UTC us): {start_us} - {end_us}")

    resolver = UsernameResolver(session)

    results: List[Dict[str, Any]] = []
    max_ts: Optional[int] = None
    pages_fetched = 0

    while pages_fetched < args.max_pages:
        data, err = fetch_page(session, args.thread_id, limit=20, max_timestamp=max_ts)
        if err == "rate_limited":
            backoff = 60 + random.uniform(0, 5)
            print(f"Rate limited (429). Sleeping {backoff:.1f}s...", file=sys.stderr)
            time.sleep(backoff)
            continue
        if err:
            print(f"Error fetching page: {err}", file=sys.stderr)
            break

        pages_fetched += 1
        items = data.get("items", []) if isinstance(data, dict) else []
        if not items:
            print("No items in response. Stopping.")
            break

        # Track oldest timestamp in this page to paginate
        page_timestamps: List[int] = []

        for item in items:
            try:
                ts_us = int(item.get("timestamp"))  # microseconds
            except Exception:
                continue
            page_timestamps.append(ts_us)

            if start_us <= ts_us <= end_us:
                media = item.get("media") or {}
                permalink = build_permalink(media)
                sender_id = str(item.get("sender_id") or "")
                sharer_username = resolver.resolve(sender_id) or ""
                share_time_local = from_epoch_microseconds(ts_us, tz_obj).strftime("%Y-%m-%d %H:%M:%S %Z")
                results.append(
                    {
                        "permalink": permalink or "",
                        "sharer_username": sharer_username,
                        "sender_id": sender_id,
                        "share_time_local": share_time_local,
                        "product_type": media.get("product_type", ""),
                        "media_type": media.get("media_type", ""),
                    }
                )

        if not page_timestamps:
            print("No timestamps found in page. Stopping.")
            break

        oldest_ts = min(page_timestamps)
        # If the oldest item in this page is still newer than start of day, continue paginating
        if oldest_ts > start_us:
            max_ts = oldest_ts - 1
            # Respect delay between requests (with small jitter)
            sleep_s = max(0.0, float(args.delay_seconds)) + random.uniform(0.0, 0.8)
            print(f"Fetched page {pages_fetched} (items={len(items)}). Sleeping {sleep_s:.2f}s before next page...")
            time.sleep(sleep_s)
            continue
        else:
            # We've reached items older than the target day; stop after this page.
            print(f"Reached items older than {args.target_date}. Stopping pagination.")
            break

    # Output
    if not results:
        print("No results for the specified day.")
        return

    # Deduplicate by permalink + sender (defensive)
    dedup_key = set()
    unique_results: List[Dict[str, Any]] = []
    for r in results:
        key = (r.get("permalink"), r.get("sender_id"))
        if key in dedup_key:
            continue
        dedup_key.add(key)
        unique_results.append(r)

    print(f"Found {len(unique_results)} items on {args.target_date}:")
    for r in unique_results:
        print(f"{r['share_time_local']} | {r['sharer_username']:>20} | {r['permalink']}")

    if args.output_csv:
        fieldnames = [
            "share_time_local",
            "sharer_username",
            "sender_id",
            "permalink",
            "product_type",
            "media_type",
        ]
        with open(args.output_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in unique_results:
                writer.writerow(r)
        print(f"Wrote CSV: {args.output_csv}")


if __name__ == "__main__":
    main()


