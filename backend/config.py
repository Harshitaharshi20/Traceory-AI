import os
from pathlib import Path

ROOT=Path(__file__).resolve().parent
DATA=Path(os.getenv('TRACEORY_DATA',str(ROOT/'data'))).resolve()
INCOMING=DATA/'incoming'
OUTPUT=DATA/'videos'
for p in (DATA,INCOMING,OUTPUT): p.mkdir(parents=True,exist_ok=True)
DB=DATA/'traceory-v1.sqlite3'
UPLOAD_LIMIT=50*1024*1024
WORKERS=max(1,min(4,int(os.getenv('TRACEORY_WORKERS','2'))))
SECURE_COOKIE=os.getenv('TRACEORY_SECURE_COOKIE','0')=='1'
KEY_PATH=DATA/'watermark-v1.key'
try:
    fd=os.open(KEY_PATH,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,'wb') as f: f.write(os.urandom(32))
except FileExistsError: pass
KEY=KEY_PATH.read_bytes()
if len(KEY)!=32: raise RuntimeError('Invalid watermark key.')
