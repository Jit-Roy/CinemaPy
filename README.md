<div align="center">

<img src="assets/icons/app_icon.png" alt="CinemaPy Logo" width="160" />

<br />

<img src="assets/icons/cinemapy_title.svg" alt="CinemaPy" width="248" />

[![Platform](https://custom-icon-badges.demolab.com/badge/Platform-Windows%2010%20%7C%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/Jit-Roy/The-Stories-I-Carry)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/UI-PySide6-41CD52?style=for-the-badge&logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![TMDB](https://img.shields.io/badge/Metadata-TMDB%20API-01B4E4?style=for-the-badge&logo=themoviedatabase&logoColor=white)](https://www.themoviedb.org/)
[![CDP](https://img.shields.io/badge/Sniffer-Stdlib%20CDP-4285F4?style=for-the-badge&logo=googlechrome&logoColor=white)](https://chromedevtools.github.io/devtools-protocol/)
[![yt-dlp](https://img.shields.io/badge/Streams-yt--dlp-E62117?style=for-the-badge&logo=youtube&logoColor=white)](https://github.com/yt-dlp/yt-dlp)
[![FFmpeg](https://img.shields.io/badge/Media-FFmpeg-007808?style=for-the-badge&logo=ffmpeg&logoColor=white)](https://ffmpeg.org/)
[![PyInstaller](https://img.shields.io/badge/Build-PyInstaller-FFCC00?style=for-the-badge&logo=python&logoColor=black)](https://pyinstaller.org/)
[![License](https://img.shields.io/badge/License-MIT-222222?style=for-the-badge&logo=opensourceinitiative&logoColor=white)](LICENSE)
[![GitHub](https://img.shields.io/badge/GitHub-CinemaPy-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/Jit-Roy/The-Stories-I-Carry)

</div>

**CinemaPy** is a Windows desktop movie and TV tracker built with Python and PySide6. Save movies and shows to your synced TMDB Collection and Wishlist, explore curated studios, decades, cast filmographies, and recommendations, analyze watch stats, and download streams directly through native Chrome DevTools sniffing with bundled FFmpeg merging.

---

## The Aesthetics 

<div align="center">
  <h3>The Discover Page</h3>
  <p>Immaculate vibes only. Find your next hyperfixation right here. Serving pure algorithmic slay.</p>
  <img src="docs/Discover.png" alt="Discover Page" width="90%">
  <br><br>

  <h3>Deep Lore</h3>
  <p>The tea on every movie. Cast, crew, and stats looking immaculate. Straight heat, no cap.</p>
  <img src="docs/Movie_Details.png" alt="Movie Details" width="90%">
  <br><br>

  <h3>Your Cinematic Universe</h3>
  <p>Main character energy activated. Your entire movie library looking absolutely goated. Fr fr.</p>
  <img src="docs/Movies.png" alt="Movies Page" width="90%">
  <br><br>

  <h3>Binge-Watching Era</h3>
  <p>Living rent-free in your head? Track it here. Time to lock in and touch grass never.</p>
  <img src="docs/Tv_Series.png" alt="TV Series Page" width="90%">
  <br><br>

  <h3>The Vault</h3>
  <p>Gatekeeping is out, flexing your curated taste is in. Your custom collections looking absolutely elite.</p>
  <img src="docs/Collection.png" alt="Collection Page" width="90%">
  <br><br>

  <h3>The Backlog</h3>
  <p>Everything you swore you'd watch but keep putting off. We see you trying to manifest more free time.</p>
  <img src="docs/Wishlist.png" alt="Wishlist Page" width="90%">
  <br><br>

  <h3>Stat Check</h3>
  <p>Are you a certified cinephile or just chronically online? The data literally doesn't lie. Period.</p>
  <img src="docs/Analytics.png" alt="Analytics Page" width="90%">
  <br><br>

  <h3>The Stash</h3>
  <p>Offline mode activated. Hoarding your favorite cinema for when the Wi-Fi acts up. Unbothered, moisturized, watching movies.</p>
  <img src="docs/Downloads.png" alt="Downloads Page" width="90%">
  <br><br>

  <h3>The Control Room</h3>
  <p>Customize your vibe and drop that API key. We love a clean, tailored aesthetic. It’s giving ✨ organized ✨.</p>
  <img src="docs/Settings.png" alt="Settings Page" width="90%">
</div>

---

## Running Locally

<span style="color:red">**Note:** *Tested for Windows 11. Pre-built release installers bundle FFmpeg automatically (`ffmpeg.exe`); when running from source, ensure Google Chrome is installed and [FFmpeg](https://ffmpeg.org/) is on PATH (or in `bin/`).*</span>

To run the application from source, make sure you have Python installed, then follow these steps:

1. Install the required dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the main application file:
   ```bash
   python main.py
   ```

---

## Configuration & Data Storage

CinemaPy uses TMDB both for media discovery and for syncing your personal lists online — no local movie database is required.

### 1. Get Movies & Details (TMDB API Key)
Launch the application, open the **Settings** tab, and save your TMDB API Key under Step 1. This enables browsing movies, TV series, posters, cast/crew details, and search.

### 2. Save Movies & Sync Lists (TMDB / Google Account)
Under Step 2 in **Settings**, click **Connect TMDB / Google Account** to approve access in your browser. Once connected, your **Collection** (Favorites), **Wishlist** (Watchlist), and **Analytics** sync directly with your TMDB account.

### Local AppData Cache
All configuration and bounded caches live under `%LOCALAPPDATA%\CinemaPy\`:
- `settings.json`: TMDB API key, connected account session, theme preference, and download directory.
- `meta_cache.json`: 7-day TTL metadata cache for movie/TV details, genres, languages, and countries.
- `images/`: Bounded poster and backdrop image cache (LRU-pruned to stay within ~250 MB / 1,500 files).
- `chrome_debug_profile/`: Dedicated Chrome DevTools profile used when sniffing streams for downloads.

---

## Building Release & Installer

To bundle the standalone Windows release (`dist/CinemaPy/`, including `ffmpeg.exe`):
```bash
pyinstaller CinemaPy.spec --noconfirm
```
Then compile [`installer/CinemaPy.iss`](installer/CinemaPy.iss) with Inno Setup to produce the Windows installer in `installer/output/`.

---

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.