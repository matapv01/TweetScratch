# 🐦 TweeterScraper

Twitter data scraper sử dụng [ScrapeBadger API](https://scrapebadger.com), xuất dataset theo cấu trúc **FakeNewsNet** cho nghiên cứu phát hiện tin giả.

## 📁 Cấu trúc Dataset

```
dataset/<username>/
├── tweets/                  # <tweet_id>.json — chi tiết từng tweet
├── retweets/                # <tweet_id>.json — danh sách người retweet
├── replies/                 # <tweet_id>.json — danh sách replies
├── user_profiles/           # <user_id>.json — profile đầy đủ mỗi user
├── user_timeline_tweets/    # <user_id>.json — 200 tweets gần nhất
├── user_followers/          # <user_id>.json — {user_id, followers: [ids]}
├── user_following/          # <user_id>.json — {user_id, following: [ids]}
├── tweets_index.csv         # Bảng tổng hợp tweets (17 cột)
└── collection_summary.json  # Metadata lần cào
```

### So sánh với FakeNewsNet

| FakeNewsNet | TweeterScraper | Mô tả |
|-------------|----------------|--------|
| `tweets/` | ✅ `tweets/` | Tweet JSON theo Twitter API format |
| `retweets/` | ✅ `retweets/` | Danh sách retweeters per tweet |
| `user_profiles/` | ✅ `user_profiles/` | `<user_id>.json` với đầy đủ metadata |
| `user_timeline_tweets/` | ✅ `user_timeline_tweets/` | Tối đa 200 tweets gần nhất |
| `user_followers/` | ✅ `user_followers/` | `{user_id, followers: [ids]}` |
| `user_following/` | ✅ `user_following/` | `{user_id, following: [ids]}` |
| — | ✅ `replies/` | Replies per tweet (mở rộng) |
| — | ✅ `tweets_index.csv` | Master index (mở rộng) |

## 🚀 Cài đặt

```bash
pip install requests python-dotenv pandas
```

Tạo file `.env`:

```env
SCRAPEBADGER_API_KEY=sb_live_YOUR_KEY_HERE
```

## 📖 Cách dùng

### Cào dữ liệu

```bash
# Cào cơ bản (1 trang tweets, 2 tweets lấy engagement)
python3 twitter_scraper.py -u elonmusk --max-tweet-pages 1 --max-engagement-tweets 2

# Cào đầy đủ hơn
python3 twitter_scraper.py -u elonmusk --max-tweet-pages 50 --max-engagement-tweets 30

# Chỉ cào tweets, không lấy engagement/social graph
python3 twitter_scraper.py -u elonmusk --no-engagement --no-social-graph

# Cào user khác
python3 twitter_scraper.py -u realDonaldTrump
```

### Tham số

| Tham số | Mặc định | Mô tả |
|---------|----------|-------|
| `--username, -u` | *(bắt buộc)* | Twitter username (không có @) |
| `--output, -o` | `dataset` | Thư mục output |
| `--max-tweet-pages` | `10` | Số trang tweets tối đa |
| `--max-engagement-tweets` | `10` | Số tweets lấy engagement (replies, retweets) |
| `--no-engagement` | — | Bỏ qua lấy replies/retweets |
| `--no-social-graph` | — | Bỏ qua lấy followers/following |

### Phân tích dataset

```bash
# Tự động tìm tất cả datasets
python3 analyze_dataset.py

# Chỉ định cụ thể
python3 analyze_dataset.py --dataset dataset/elonmusk
```

## 📊 Kết quả mẫu (@elonmusk)

```
  ┌─────────────────────────────────────────────┐
  │  Dataset: @elonmusk                         │
  ├─────────────────────────────────────────────┤
  │  Tweets:                    19              │
  │  Retweet records:           79              │
  │  Reply records:            144              │
  │  User profiles:            406              │
  │  Follower records:         170              │
  │  Following records:        170              │
  │  Timeline tweets:           20              │
  ├─────────────────────────────────────────────┤
  │  TỔNG DATA POINTS:        988              │
  └─────────────────────────────────────────────┘
```

## ⚠️ Lưu ý

- **Free tier**: 5 requests/phút → scraper tự chờ 13s giữa mỗi request
- **Ước tính thời gian**: Cào lớn (~160 requests) ≈ **~35 phút**
- **Credits**: Mỗi request = 1 credit, request lỗi không tính
- **Rate limit**: Tự retry với exponential backoff khi bị 429

## 🛠 Tech Stack

- **Python 3** — Script chính
- **ScrapeBadger API** — Thu thập dữ liệu Twitter
- **Pandas** — Xử lý & xuất CSV
- **requests** — HTTP client
