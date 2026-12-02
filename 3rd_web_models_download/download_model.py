#!/usr/bin/env python3
import json
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


BASE = Path(__file__).resolve().parent
CONFIG = BASE / "file.txt"
AUTH_FILE = BASE / "header_auth.txt"
COOKIE_FILE = BASE / "cookie.txt"
OUTPUT = BASE / "model.glb"


def read_config():
    text = CONFIG.read_text(encoding="utf-8")
    url_match = re.search(r'^url\s*=\s*["\']?\s*(https?://[^"\'\s]+)', text, re.M)
    if not url_match:
        raise ValueError("No URL found in file.txt")
    auth = AUTH_FILE.read_text(encoding="utf-8").strip()
    cookie = COOKIE_FILE.read_text(encoding="utf-8").strip()
    auth = re.sub(r'^authorization\s*:\s*', '', auth, flags=re.I)
    cookie = re.sub(r'^cookie\s*:\s*', '', cookie, flags=re.I)
    if not auth:
        raise ValueError("header_auth.txt is empty")
    if not cookie:
        raise ValueError("cookie.txt is empty")
    return url_match.group(1), auth, cookie


def find_model_url(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and key.lower() in {"model_glb", "modelglb", "glb", "model_url"}:
                if ".glb" in item.lower():
                    return item
            found = find_model_url(item)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = find_model_url(item)
            if found:
                return found
    elif isinstance(value, str):
        match = re.search(r'https?://[^\s"\\]+\.glb(?:\?[^\s"\\]*)?', value, re.I)
        if match:
            return match.group(0)
    return None


def main():
    stream_url, auth, cookie = read_config()
    request = Request(stream_url, headers={
        "Authorization": auth,
        "Cookie": cookie,
        "Accept": "text/event-stream, application/json",
    })
    print(f"Request URL: {stream_url}")
    try:
        with urlopen(request, timeout=60) as response:
            print("--- RESPONSE HEADERS ---")
            for key, value in response.headers.items():
                print(f"{key}: {value}")
            body = response.read()
    except HTTPError as exc:
        print(f"HTTP error: {exc.code} {exc.reason}", file=sys.stderr)
        print(exc.read().decode("utf-8", errors="replace"), file=sys.stderr)
        return 1
    except URLError as exc:
        print(f"Network error: {exc.reason}", file=sys.stderr)
        return 1

    text = body.decode("utf-8", errors="replace")
    print("--- RESPONSE ---")
    print(text)

    # SSE JSON escapes ampersands in signed URLs as literal ``\\u0026``.
    # Decode those escapes before scanning, otherwise the CDN query string is truncated.
    decoded_text = text.replace(r"\u0026", "&")
    model_url = find_model_url(decoded_text)
    if not model_url:
        for line in text.splitlines():
            payload = line.removeprefix("data:").strip()
            if not payload:
                continue
            try:
                model_url = find_model_url(json.loads(payload))
            except json.JSONDecodeError:
                pass
            if model_url:
                break
    if not model_url:
        print("No model.glb URL found in the response.", file=sys.stderr)
        return 2

    print(f"Downloading model.glb from: {model_url}")
    model_request = Request(model_url, headers={
        "Authorization": auth,
        "Cookie": cookie,
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.meshy.ai/",
    })
    try:
        model_response = urlopen(model_request, timeout=120)
    except HTTPError as exc:
        print(f"Model download HTTP error: {exc.code} {exc.reason}", file=sys.stderr)
        print("--- MODEL ERROR HEADERS ---", file=sys.stderr)
        for key, value in exc.headers.items():
            print(f"{key}: {value}", file=sys.stderr)
        error_body = exc.read(4096).decode("utf-8", errors="replace").strip()
        if error_body:
            print("--- MODEL ERROR BODY ---", file=sys.stderr)
            print(error_body, file=sys.stderr)
        return 3
    with model_response, OUTPUT.open("wb") as output:
        while chunk := model_response.read(1024 * 1024):
            output.write(chunk)
    print(f"Saved {OUTPUT} ({OUTPUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
