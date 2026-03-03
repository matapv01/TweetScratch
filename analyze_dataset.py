#!/usr/bin/env python3
"""
Phân tích thống kê dataset Twitter đã cào (FakeNewsNet-style).
Chạy: python3 analyze_dataset.py [--dataset dataset/elonmusk]
"""

import os
import sys
import json
import argparse
from pathlib import Path
from collections import Counter
from datetime import datetime

import pandas as pd


def count_json_files(folder: Path) -> int:
    if not folder.exists():
        return 0
    return len(list(folder.glob("*.json")))


def load_all_json(folder: Path) -> list:
    items = []
    if not folder.exists():
        return items
    for f in sorted(folder.glob("*.json")):
        try:
            with open(f, "r", encoding="utf-8") as fh:
                items.append(json.load(fh))
        except Exception:
            pass
    return items


def print_section(title: str, width: int = 60):
    print(f"\n{'='*width}")
    print(f"  {title}")
    print(f"{'='*width}")


def analyze(dataset_path: str):
    base = Path(dataset_path)
    if not base.exists():
        print(f"❌ Không tìm thấy thư mục: {dataset_path}")
        sys.exit(1)

    username = base.name

    # ── 1. Tổng quan ─────────────────────────────────────────────
    print_section(f"📊 PHÂN TÍCH DATASET: @{username}")

    dirs = {
        "tweets": base / "tweets",
        "retweets": base / "retweets",
        "replies": base / "replies",
        "user_profiles": base / "user_profiles",
        "user_timeline_tweets": base / "user_timeline_tweets",
        "user_followers": base / "user_followers",
        "user_following": base / "user_following",
    }

    total_files = sum(count_json_files(d) for d in dirs.values())
    csv_path = base / "tweets_index.csv"
    has_csv = csv_path.exists()

    print(f"\n📁 Thư mục gốc: {base}")
    print(f"📄 Tổng số file JSON: {total_files}")
    print(f"📄 File CSV index: {'✅ Có' if has_csv else '❌ Không'}")

    print(f"\n{'Thư mục':<25} {'Số file':>10}")
    print("-" * 37)
    for name, path in dirs.items():
        count = count_json_files(path)
        print(f"  {name:<23} {count:>8}")

    # ── 2. Thông tin User chính ──────────────────────────────────
    print_section("👤 THÔNG TIN USER CHÍNH")

    profile_path = base / "user_profiles"
    # Tìm profile chính (user có nhiều followers nhất hoặc từ summary)
    summary_path = base / "collection_summary.json"
    main_user_id = None
    if summary_path.exists():
        with open(summary_path) as f:
            summary = json.load(f)
            main_user_id = str(summary.get("target_user_id", ""))
            profile = summary.get("profile", {})
    
    if main_user_id:
        pfile = profile_path / f"{main_user_id}.json"
        if pfile.exists():
            with open(pfile) as f:
                profile = json.load(f)
    
    if profile:
        print(f"  Tên:              {profile.get('name', 'N/A')}")
        print(f"  Username:         @{profile.get('username', 'N/A')}")
        print(f"  User ID:          {profile.get('id', 'N/A')}")
        print(f"  Followers:        {profile.get('followers_count', 0):,}")
        print(f"  Following:        {profile.get('following_count', 0):,}")
        print(f"  Tổng tweets:      {profile.get('tweet_count', 0):,}")
        print(f"  Likes đã cho:     {profile.get('favourites_count', 0):,}")
        print(f"  Media count:      {profile.get('media_count', 0):,}")
        print(f"  Listed count:     {profile.get('listed_count', 0):,}")
        print(f"  Verified:         {profile.get('verified', 'N/A')}")
        print(f"  Blue verified:    {profile.get('is_blue_verified', 'N/A')}")
        print(f"  Tạo tài khoản:   {profile.get('created_at', 'N/A')}")

    # ── 3. Phân tích Tweets ──────────────────────────────────────
    print_section("🐦 PHÂN TÍCH TWEETS")

    if has_csv:
        df = pd.read_csv(csv_path)
        print(f"\n  Tổng số tweets trong index: {len(df)}")

        # Loại tweet
        if "is_retweet" in df.columns:
            rt_count = df["is_retweet"].sum()
            reply_count = df["is_reply"].sum() if "is_reply" in df.columns else 0
            quote_count = df["is_quote"].sum() if "is_quote" in df.columns else 0
            original = len(df) - rt_count - reply_count - quote_count
            print(f"\n  📌 Phân loại tweets:")
            print(f"     Original tweets:   {int(original)}")
            print(f"     Retweets:          {int(rt_count)}")
            print(f"     Replies:           {int(reply_count)}")
            print(f"     Quote tweets:      {int(quote_count)}")

        # Media
        if "has_media" in df.columns:
            media_count = df["has_media"].sum()
            print(f"     Có media:          {int(media_count)}")

        # Ngôn ngữ
        if "language" in df.columns:
            print(f"\n  🌐 Top ngôn ngữ:")
            lang_counts = df["language"].value_counts().head(5)
            for lang, count in lang_counts.items():
                pct = count / len(df) * 100
                print(f"     {lang:<10} {count:>5} ({pct:.1f}%)")

        # Engagement stats
        print(f"\n  📈 Thống kê engagement:")
        eng_cols = {
            "like_count": "Likes",
            "retweet_count": "Retweets",
            "reply_count": "Replies",
            "quote_count": "Quotes",
            "bookmark_count": "Bookmarks",
            "view_count": "Views",
        }
        print(f"     {'Metric':<12} {'Total':>14} {'Trung bình':>12} {'Max':>12} {'Min':>8}")
        print(f"     {'-'*58}")
        for col, label in eng_cols.items():
            if col in df.columns:
                series = pd.to_numeric(df[col], errors="coerce").fillna(0)
                total = int(series.sum())
                avg = series.mean()
                mx = int(series.max())
                mn = int(series.min())
                print(f"     {label:<12} {total:>14,} {avg:>12,.1f} {mx:>12,} {mn:>8,}")

        # Top 5 tweets theo engagement
        if "like_count" in df.columns:
            print(f"\n  🔥 Top 5 tweets theo likes:")
            df["like_count_num"] = pd.to_numeric(df["like_count"], errors="coerce").fillna(0)
            top = df.nlargest(5, "like_count_num")
            for i, (_, row) in enumerate(top.iterrows(), 1):
                text = str(row.get("text", ""))[:70].replace("\n", " ")
                likes = int(row["like_count_num"])
                rts = int(pd.to_numeric(row.get("retweet_count", 0), errors="coerce") or 0)
                print(f"     {i}. [{likes:,} ❤️  {rts:,} 🔄] {text}...")

        # Timeline
        if "created_at" in df.columns:
            print(f"\n  📅 Phạm vi thời gian:")
            dates = df["created_at"].dropna()
            if len(dates) > 0:
                print(f"     Đầu tiên: {dates.iloc[-1] if len(dates) > 0 else 'N/A'}")
                print(f"     Cuối cùng: {dates.iloc[0] if len(dates) > 0 else 'N/A'}")
    else:
        # Phân tích từ JSON files
        tweets = load_all_json(dirs["tweets"])
        print(f"  Tổng số tweet files: {len(tweets)}")

    # ── 4. Phân tích Engagement ──────────────────────────────────
    print_section("💬 PHÂN TÍCH ENGAGEMENT (RETWEETS & REPLIES)")

    retweet_files = list(dirs["retweets"].glob("*.json")) if dirs["retweets"].exists() else []
    reply_files = list(dirs["replies"].glob("*.json")) if dirs["replies"].exists() else []

    print(f"\n  Tweets có dữ liệu retweets: {len(retweet_files)}")
    print(f"  Tweets có dữ liệu replies:  {len(reply_files)}")

    total_retweeters = 0
    for f in retweet_files:
        with open(f) as fh:
            data = json.load(fh)
            count = len(data) if isinstance(data, list) else 0
            total_retweeters += count
            tid = f.stem
            print(f"     Tweet {tid}: {count} retweeters")

    total_replies = 0
    for f in reply_files:
        with open(f) as fh:
            data = json.load(fh)
            count = len(data) if isinstance(data, list) else 0
            total_replies += count
            tid = f.stem
            print(f"     Tweet {tid}: {count} replies")

    print(f"\n  Tổng retweeters đã thu thập: {total_retweeters}")
    print(f"  Tổng replies đã thu thập:    {total_replies}")

    # ── 5. Phân tích User Profiles ────────────────────────────────
    print_section("👥 PHÂN TÍCH USER PROFILES")

    profiles = load_all_json(dirs["user_profiles"])
    print(f"\n  Tổng user profiles: {len(profiles)}")

    if profiles:
        verified_count = sum(1 for p in profiles if p.get("verified") or p.get("is_blue_verified"))
        total_followers = sum(p.get("followers_count", 0) for p in profiles)
        avg_followers = total_followers / len(profiles) if profiles else 0

        print(f"  Verified/Blue users: {verified_count}")
        print(f"  Tổng followers (tất cả users): {total_followers:,}")
        print(f"  Trung bình followers/user: {avg_followers:,.1f}")

        # Top 5 users theo followers
        sorted_profiles = sorted(profiles, key=lambda p: p.get("followers_count", 0), reverse=True)
        print(f"\n  🏆 Top 5 users theo followers:")
        for i, p in enumerate(sorted_profiles[:5], 1):
            name = p.get("name", "N/A")
            uname = p.get("username", "N/A")
            fcount = p.get("followers_count", 0)
            print(f"     {i}. @{uname} ({name}) — {fcount:,} followers")

        # Phân bố account age
        print(f"\n  📊 Phân bố verified status:")
        blue_count = sum(1 for p in profiles if p.get("is_blue_verified"))
        legacy_verified = sum(1 for p in profiles if p.get("verified"))
        neither = len(profiles) - blue_count
        print(f"     Blue verified:    {blue_count} ({blue_count/len(profiles)*100:.1f}%)")
        print(f"     Legacy verified:  {legacy_verified} ({legacy_verified/len(profiles)*100:.1f}%)")
        print(f"     Không verified:   {neither} ({neither/len(profiles)*100:.1f}%)")

    # ── 6. Social Graph ──────────────────────────────────────────
    print_section("🕸️  SOCIAL GRAPH (FOLLOWERS & FOLLOWING)")

    follower_files = list(dirs["user_followers"].glob("*.json")) if dirs["user_followers"].exists() else []
    following_files = list(dirs["user_following"].glob("*.json")) if dirs["user_following"].exists() else []

    print(f"\n  Users có dữ liệu followers: {len(follower_files)}")
    print(f"  Users có dữ liệu following: {len(following_files)}")

    for f in follower_files:
        with open(f) as fh:
            data = json.load(fh)
            uid = data.get("user_id", f.stem)
            flist = data.get("followers", [])
            print(f"     User {uid}: {len(flist)} followers thu thập")

    for f in following_files:
        with open(f) as fh:
            data = json.load(fh)
            uid = data.get("user_id", f.stem)
            flist = data.get("following", [])
            print(f"     User {uid}: {len(flist)} following thu thập")

    # ── 7. Timeline Tweets ────────────────────────────────────────
    print_section("📜 USER TIMELINE TWEETS")

    timeline_files = list(dirs["user_timeline_tweets"].glob("*.json")) if dirs["user_timeline_tweets"].exists() else []
    print(f"\n  Users có timeline tweets: {len(timeline_files)}")
    for f in timeline_files:
        with open(f) as fh:
            data = json.load(fh)
            count = len(data) if isinstance(data, list) else 0
            print(f"     User {f.stem}: {count} timeline tweets")

    # ── 8. Tổng kết ──────────────────────────────────────────────
    print_section("📋 TỔNG KẾT DATASET")

    total_data_points = (
        count_json_files(dirs["tweets"])
        + total_retweeters
        + total_replies
        + len(profiles)
        + sum(
            len(json.load(open(f)).get("followers", []))
            for f in follower_files
        )
        + sum(
            len(json.load(open(f)).get("following", []))
            for f in following_files
        )
    )

    print(f"""
  ┌─────────────────────────────────────────────┐
  │  Dataset: @{username:<33}│
  ├─────────────────────────────────────────────┤
  │  Tweets:              {count_json_files(dirs['tweets']):>8}              │
  │  Retweet records:     {total_retweeters:>8}              │
  │  Reply records:       {total_replies:>8}              │
  │  User profiles:       {len(profiles):>8}              │
  │  Follower records:    {sum(len(json.load(open(f)).get('followers',[])) for f in follower_files):>8}              │
  │  Following records:   {sum(len(json.load(open(f)).get('following',[])) for f in following_files):>8}              │
  │  Timeline tweets:     {sum(len(json.load(open(f))) for f in timeline_files if json.load(open(f))):>8}              │
  ├─────────────────────────────────────────────┤
  │  TỔNG DATA POINTS:   {total_data_points:>8}              │
  └─────────────────────────────────────────────┘
""")


def main():
    parser = argparse.ArgumentParser(description="Phân tích dataset Twitter đã cào")
    parser.add_argument(
        "--dataset", "-d",
        default=None,
        help="Đường dẫn tới thư mục dataset (vd: dataset/elonmusk)"
    )
    args = parser.parse_args()

    # Auto-detect dataset
    if args.dataset:
        analyze(args.dataset)
    else:
        dataset_root = Path("dataset")
        if dataset_root.exists():
            subdirs = [d for d in dataset_root.iterdir() if d.is_dir()]
            if subdirs:
                for d in subdirs:
                    analyze(str(d))
            else:
                print("❌ Không tìm thấy dataset nào trong thư mục 'dataset/'")
        else:
            print("❌ Không tìm thấy thư mục 'dataset/'. Dùng --dataset để chỉ định.")


if __name__ == "__main__":
    main()
