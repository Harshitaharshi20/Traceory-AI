"""Visible, signed, moving marker for authorized offline video verification."""
import hashlib
import hmac
import json
import math
import secrets
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

WIDTH, HEIGHT = 640, 360
COLS, ROWS, CELL, BORDER = 16, 9, 6, 2
MW, MH = COLS * CELL + 2 * BORDER, ROWS * CELL + 2 * BORDER
XS = (12, (WIDTH - MW) // 2, WIDTH - MW - 12)
Y = HEIGHT - MH - 12
MAGIC = b'TR'
MAX_SECONDS = 60


class MediaError(Exception):
    pass


def run(args, timeout=90):
    try:
        return subprocess.run(args, check=True, capture_output=True, timeout=timeout).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as exc:
        raise MediaError("Video could not be processed. Check format and FFmpeg installation.") from exc


def probe(path):
    raw = run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], 15)
    try:
        info = json.loads(raw)
        video = next(s for s in info['streams'] if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic'))
        duration = float(info['format']['duration'])
        w, h = int(video['width']), int(video['height'])
        if not math.isfinite(duration) or not 0 < duration <= MAX_SECONDS or not 0 < w <= 1920 or not 0 < h <= 1080:
            raise MediaError('Supported videos: up to 60 seconds and 1920×1080 resolution.')
        return duration
    except (KeyError, StopIteration, ValueError, TypeError) as exc:
        raise MediaError('A supported video with a known duration is required.') from exc


def payload(session_id, key):
    raw = MAGIC + bytes.fromhex(session_id)
    return raw + hmac.digest(key, raw, 'sha256')[:8]


def make_marker(session_id, key, dest):
    bits = ''.join(f'{byte:08b}' for byte in payload(session_id, key))
    im = Image.new('RGB', (MW, MH), 'white')
    draw = ImageDraw.Draw(im)
    for i, bit in enumerate(bits):
        x, y = BORDER + (i % COLS) * CELL, BORDER + (i // COLS) * CELL
        draw.rectangle((x, y, x + CELL - 1, y + CELL - 1), fill='white' if bit == '1' else 'black')
    im.save(dest)


NORMALIZE = 'scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2,setsar=1'


def embed(source, dest, session_id, key):
    probe(source)
    marker = dest.with_suffix('.png')
    make_marker(session_id, key, marker)
    try:
        x = "if(lt(mod(t,6),2),12,if(lt(mod(t,6),4),(W-w)/2,W-w-12))"
        filt = f"[0:v:0]{NORMALIZE}[base];[base][1:v]overlay=x='{x}':y=H-h-12:eval=frame[v]"
        run(['ffmpeg','-nostdin','-v','error','-y','-threads','2','-i',str(source),'-i',str(marker),
             '-filter_complex_threads','1','-filter_complex',filt,'-map','[v]','-map','0:a:0?',
             '-t',str(MAX_SECONDS),'-c:v','libx264','-threads','2','-preset','fast','-crf','20',
             '-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(dest)])
    finally:
        marker.unlink(missing_ok=True)


def parse_marker(frame, x, key):
    bits = []
    for i in range(COLS*ROWS):
        px = x + BORDER + (i % COLS)*CELL + CELL//2
        py = Y + BORDER + (i // COLS)*CELL + CELL//2
        v = frame[py*WIDTH+px]
        bits.append('1' if v >= 128 else '0')
    raw = bytes(int(''.join(bits[i:i+8]), 2) for i in range(0, len(bits),8))
    if raw[:2] == MAGIC and hmac.compare_digest(raw[10:], hmac.digest(key, raw[:10], 'sha256')[:8]):
        return raw[2:10].hex()
    return None


def verify(source, key):
    probe(source)
    # Sample 2 frames/second; no claim of robustness beyond the supported geometry.
    frames = run(['ffmpeg','-nostdin','-v','error','-threads','2','-i',str(source),'-map','0:v:0',
                  '-t',str(MAX_SECONDS),'-vf',NORMALIZE+',fps=2,format=gray','-frames:v','120',
                  '-f','rawvideo','-pix_fmt','gray','-threads','1','pipe:1'])
    size = WIDTH*HEIGHT
    hits = {}
    for start in range(0, len(frames)-size+1, size):
        frame = frames[start:start+size]
        for x in XS:
            found = parse_marker(frame,x,key)
            if found:
                hits[found] = hits.get(found,0)+1
                break
    return {'frames_sampled':len(frames)//size, 'matches':hits}


def new_id():
    return secrets.token_hex(8)
