from flask import Flask, request, send_file, render_template_string
import os
import re
import csv
import io
import time
import requests
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed

app = Flask(__name__)

# ── Config ───────────────────────────────────────────────────────────────────
MOBILE_OEMBED_URL = "https://i.instagram.com/api/v1/oembed/"
HEADERS = {
    "User-Agent": "Instagram 275.0.0.27.98 Android "
                  "(33/13; 420dpi; 1080x2400; samsung; SM-S911B; "
                  "dm1q; exynos2200; en_US; 458229262)"
}
RESERVED_PATHS = {
    "reel", "reels", "p", "stories", "explore", "accounts",
    "direct", "api", "about", "legal", "developer", "static",
    "emails", "session", "terms", "privacy",
}
NUM_THREADS = 10

# ── Logic ────────────────────────────────────────────────────────────────────

def find_url_column(df):
    for col in df.columns:
        sample = df[col].astype(str).head(20)
        if sample.str.contains("instagram.com", case=False, na=False).any():
            return col
    return df.columns[0]


def classify_url(url):
    url = url.strip()
    if not url or "instagram.com" not in url:
        return ("invalid", None)
    if "/reel/" in url:
        return ("reel", url)
    if "/p/" in url:
        return ("post", url)
    m = re.search(r"instagram\.com/([a-zA-Z0-9_.]+)(?:/|$)", url)
    if m:
        username = m.group(1)
        if username.lower() not in RESERVED_PATHS:
            return ("profile", username)
    return ("invalid", None)


def fetch_one(session, index, url):
    url_type, info = classify_url(url)
    if url_type == "profile":
        return (index, url, info, "profile")
    if url_type == "invalid":
        return (index, url, "", "invalid")

    for attempt in range(3):
        try:
            resp = session.get(MOBILE_OEMBED_URL, params={"url": info}, timeout=15)
            if resp.status_code == 200:
                username = resp.json().get("author_name", "")
                return (index, url, username, "ok") if username else (index, url, "", "error")
            elif resp.status_code == 429:
                time.sleep(3 * (attempt + 1))
                continue
            elif resp.status_code == 404:
                return (index, url, "", "deleted")
            elif resp.status_code == 403:
                return (index, url, "", "private")
            else:
                return (index, url, "", "error")
        except requests.RequestException:
            if attempt < 2:
                time.sleep(1)
    return (index, url, "", "error")


def process_urls(urls):
    session = requests.Session()
    session.headers.update(HEADERS)
    results = {}
    stats = {"ok": 0, "profile": 0, "private": 0, "deleted": 0, "error": 0, "invalid": 0}

    with ThreadPoolExecutor(max_workers=NUM_THREADS) as pool:
        futures = {pool.submit(fetch_one, session, i, url): i for i, url in enumerate(urls)}
        for future in as_completed(futures):
            index, url, username, status = future.result()
            results[index] = {"url": url, "username": username, "status": status}
            stats[status] = stats.get(status, 0) + 1

    ordered = [results[i] for i in range(len(urls))]
    return ordered, stats


# ── HTML Template ────────────────────────────────────────────────────────────

HTML_PAGE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Instagram Username Extractor</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        
        body {
            font-family: 'Inter', -apple-system, sans-serif;
            background: #0a0a0f;
            color: #e4e4e7;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
        }

        .container {
            width: 100%;
            max-width: 580px;
            padding: 20px;
        }

        .card {
            background: linear-gradient(145deg, rgba(24,24,35,0.9), rgba(15,15,25,0.95));
            border: 1px solid rgba(139,92,246,0.15);
            border-radius: 20px;
            padding: 40px;
            backdrop-filter: blur(20px);
            box-shadow: 0 0 80px rgba(139,92,246,0.06);
        }

        .logo {
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 8px;
        }

        .logo-icon {
            width: 44px;
            height: 44px;
            background: linear-gradient(135deg, #8b5cf6, #ec4899, #f97316);
            border-radius: 12px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 22px;
        }

        .logo h1 {
            font-size: 22px;
            font-weight: 700;
            background: linear-gradient(135deg, #c4b5fd, #f0abfc);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }

        .subtitle {
            color: #71717a;
            font-size: 14px;
            margin-bottom: 32px;
            line-height: 1.5;
        }

        .upload-zone {
            border: 2px dashed rgba(139,92,246,0.25);
            border-radius: 16px;
            padding: 40px 20px;
            text-align: center;
            cursor: pointer;
            transition: all 0.3s ease;
            background: rgba(139,92,246,0.03);
            position: relative;
        }

        .upload-zone:hover, .upload-zone.drag-over {
            border-color: rgba(139,92,246,0.5);
            background: rgba(139,92,246,0.08);
            transform: translateY(-2px);
        }

        .upload-zone input[type="file"] {
            position: absolute;
            inset: 0;
            opacity: 0;
            cursor: pointer;
        }

        .upload-icon {
            font-size: 40px;
            margin-bottom: 12px;
        }

        .upload-text {
            font-size: 15px;
            font-weight: 500;
            color: #a1a1aa;
        }

        .upload-hint {
            font-size: 12px;
            color: #52525b;
            margin-top: 8px;
        }

        .file-name {
            margin-top: 16px;
            padding: 10px 16px;
            background: rgba(139,92,246,0.1);
            border-radius: 8px;
            font-size: 13px;
            color: #c4b5fd;
            display: none;
        }

        .btn {
            width: 100%;
            padding: 14px;
            border: none;
            border-radius: 12px;
            font-family: 'Inter', sans-serif;
            font-size: 15px;
            font-weight: 600;
            cursor: pointer;
            margin-top: 20px;
            transition: all 0.3s ease;
        }

        .btn-primary {
            background: linear-gradient(135deg, #8b5cf6, #7c3aed);
            color: white;
            box-shadow: 0 4px 20px rgba(139,92,246,0.3);
        }

        .btn-primary:hover {
            transform: translateY(-1px);
            box-shadow: 0 6px 30px rgba(139,92,246,0.4);
        }

        .btn-primary:disabled {
            opacity: 0.5;
            cursor: not-allowed;
            transform: none;
        }

        .progress-section {
            display: none;
            margin-top: 24px;
        }

        .progress-bar-bg {
            width: 100%;
            height: 6px;
            background: rgba(139,92,246,0.1);
            border-radius: 3px;
            overflow: hidden;
        }

        .progress-bar {
            height: 100%;
            background: linear-gradient(90deg, #8b5cf6, #ec4899);
            border-radius: 3px;
            width: 0%;
            transition: width 0.3s ease;
        }

        .progress-text {
            font-size: 13px;
            color: #71717a;
            margin-top: 10px;
            text-align: center;
        }

        .results {
            display: none;
            margin-top: 24px;
            padding: 20px;
            background: rgba(34,197,94,0.06);
            border: 1px solid rgba(34,197,94,0.15);
            border-radius: 12px;
        }

        .results h3 {
            font-size: 15px;
            font-weight: 600;
            color: #4ade80;
            margin-bottom: 12px;
        }

        .stat-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 8px;
            margin-bottom: 16px;
        }

        .stat {
            padding: 8px 12px;
            background: rgba(255,255,255,0.03);
            border-radius: 8px;
            font-size: 13px;
        }

        .stat-label { color: #71717a; }
        .stat-value { color: #e4e4e7; font-weight: 600; }

        .btn-download {
            background: linear-gradient(135deg, #22c55e, #16a34a);
            color: white;
            box-shadow: 0 4px 20px rgba(34,197,94,0.3);
        }

        .btn-download:hover {
            box-shadow: 0 6px 30px rgba(34,197,94,0.4);
        }

        .error-msg {
            display: none;
            margin-top: 16px;
            padding: 12px 16px;
            background: rgba(239,68,68,0.08);
            border: 1px solid rgba(239,68,68,0.2);
            border-radius: 10px;
            color: #fca5a5;
            font-size: 13px;
        }

        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.5; }
        }
        .loading { animation: pulse 1.5s ease-in-out infinite; }
    </style>
</head>
<body>
    <div class="container">
        <div class="card">
            <div class="logo">
                <div class="logo-icon">📸</div>
                <h1>Username Extractor</h1>
            </div>
            <p class="subtitle">Upload an Excel file with Instagram links → get usernames in seconds.</p>

            <form id="uploadForm" enctype="multipart/form-data">
                <div class="upload-zone" id="dropZone">
                    <div class="upload-icon">📁</div>
                    <div class="upload-text">Drop your file here or click to browse</div>
                    <div class="upload-hint">Supports .xlsx, .xls, .csv, .tsv, .ods</div>
                    <input type="file" name="file" id="fileInput" accept=".xlsx,.xls,.csv,.tsv,.ods,.xlsb">
                </div>
                <div class="file-name" id="fileName"></div>
                <button type="submit" class="btn btn-primary" id="submitBtn" disabled>
                    ⚡ Extract Usernames
                </button>
            </form>

            <div class="error-msg" id="errorMsg"></div>

            <div class="progress-section" id="progressSection">
                <div class="progress-bar-bg">
                    <div class="progress-bar" id="progressBar"></div>
                </div>
                <div class="progress-text loading" id="progressText">Processing...</div>
            </div>

            <div class="results" id="results">
                <h3>✅ Extraction Complete</h3>
                <div class="stat-grid">
                    <div class="stat"><span class="stat-label">Total Links</span><br><span class="stat-value" id="statTotal">—</span></div>
                    <div class="stat"><span class="stat-label">Resolved</span><br><span class="stat-value" id="statResolved">—</span></div>
                    <div class="stat"><span class="stat-label">Errors</span><br><span class="stat-value" id="statErrors">—</span></div>
                    <div class="stat"><span class="stat-label">Time</span><br><span class="stat-value" id="statTime">—</span></div>
                </div>
                <a id="downloadLink" class="btn btn-download" style="display:inline-block;text-align:center;text-decoration:none;">
                    📥 Download CSV
                </a>
            </div>
        </div>
    </div>

    <script>
        const dropZone = document.getElementById('dropZone');
        const fileInput = document.getElementById('fileInput');
        const fileName = document.getElementById('fileName');
        const submitBtn = document.getElementById('submitBtn');
        const form = document.getElementById('uploadForm');
        const progressSection = document.getElementById('progressSection');
        const progressBar = document.getElementById('progressBar');
        const progressText = document.getElementById('progressText');
        const results = document.getElementById('results');
        const errorMsg = document.getElementById('errorMsg');

        fileInput.addEventListener('change', () => {
            if (fileInput.files.length) {
                fileName.textContent = '📄 ' + fileInput.files[0].name;
                fileName.style.display = 'block';
                submitBtn.disabled = false;
            }
        });

        ['dragover', 'dragenter'].forEach(e => {
            dropZone.addEventListener(e, (ev) => { ev.preventDefault(); dropZone.classList.add('drag-over'); });
        });
        ['dragleave', 'drop'].forEach(e => {
            dropZone.addEventListener(e, () => { dropZone.classList.remove('drag-over'); });
        });

        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            errorMsg.style.display = 'none';
            results.style.display = 'none';

            const formData = new FormData();
            formData.append('file', fileInput.files[0]);

            submitBtn.disabled = true;
            submitBtn.textContent = '⏳ Processing...';
            progressSection.style.display = 'block';
            progressBar.style.width = '30%';
            progressText.textContent = 'Uploading and extracting usernames...';

            const startTime = Date.now();

            // Simulate progress
            let prog = 30;
            const interval = setInterval(() => {
                prog = Math.min(prog + Math.random() * 8, 90);
                progressBar.style.width = prog + '%';
            }, 500);

            try {
                const resp = await fetch('/extract', { method: 'POST', body: formData });
                clearInterval(interval);

                if (!resp.ok) {
                    const err = await resp.json();
                    throw new Error(err.error || 'Server error');
                }

                const data = await resp.json();
                const elapsed = ((Date.now() - startTime) / 1000).toFixed(1);

                progressBar.style.width = '100%';
                progressText.textContent = 'Done!';
                progressText.classList.remove('loading');

                document.getElementById('statTotal').textContent = data.total;
                document.getElementById('statResolved').textContent = data.resolved;
                document.getElementById('statErrors').textContent = data.errors;
                document.getElementById('statTime').textContent = elapsed + 's';

                document.getElementById('downloadLink').href = '/download/' + data.filename;
                results.style.display = 'block';

            } catch (err) {
                clearInterval(interval);
                progressSection.style.display = 'none';
                errorMsg.textContent = '❌ ' + err.message;
                errorMsg.style.display = 'block';
            }

            submitBtn.disabled = false;
            submitBtn.textContent = '⚡ Extract Usernames';
        });
    </script>
</body>
</html>
"""

# ── Routes ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template_string(HTML_PAGE)


@app.route("/extract", methods=["POST"])
def extract():
    if "file" not in request.files:
        return {"error": "No file uploaded"}, 400

    file = request.files["file"]
    if not file.filename:
        return {"error": "No file selected"}, 400

    # Read any spreadsheet format
    ext = os.path.splitext(file.filename)[1].lower()
    try:
        if ext == ".csv":
            df = pd.read_csv(file)
        elif ext == ".tsv":
            df = pd.read_csv(file, sep="\t")
        elif ext in (".xlsx", ".xls", ".xlsb", ".ods"):
            df = pd.read_excel(file)
        else:
            # Try Excel first, fall back to CSV
            try:
                df = pd.read_excel(file)
            except Exception:
                file.seek(0)
                df = pd.read_csv(file)
    except Exception as e:
        return {"error": f"Could not read file: {str(e)}. Supported formats: .xlsx, .xls, .csv, .tsv, .ods"}, 400

    if df.empty:
        return {"error": "File has no data rows"}, 400

    url_col = find_url_column(df)
    raw_urls = df[url_col].astype(str).tolist()

    # Filter out empty/blank rows
    urls = [u for u in raw_urls if u.strip() and u.strip().lower() != "nan" and "instagram.com" in u]
    skipped = len(raw_urls) - len(urls)

    if not urls:
        return {"error": "No Instagram links found in the file"}, 400

    # Process
    start = time.time()
    ordered, stats = process_urls(urls)
    elapsed = time.time() - start

    # Build CSV — only include successfully resolved usernames
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["username"])
    resolved_count = 0
    for row in ordered:
        if row["username"] and row["status"] in ("ok", "profile"):
            writer.writerow([row["username"]])
            resolved_count += 1

    # Save to temp file
    base_name = os.path.splitext(file.filename)[0]
    out_filename = f"{base_name}_usernames.csv"
    out_path = os.path.join("/tmp", out_filename)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        f.write(output.getvalue())

    errors = len(urls) - resolved_count

    return {
        "total": len(urls),
        "resolved": resolved_count,
        "errors": errors,
        "skipped_empty": skipped,
        "time": round(elapsed, 1),
        "filename": out_filename,
    }


@app.route("/download/<filename>")
def download(filename):
    path = os.path.join("/tmp", filename)
    if not os.path.exists(path):
        return {"error": "File not found"}, 404
    return send_file(path, as_attachment=True, download_name=filename)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
