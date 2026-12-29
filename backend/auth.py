import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
import uuid
from fastapi import HTTPException,Request,Response
from pydantic import BaseModel,Field
from config import SECURE_COOKIE
from database import db,now

COOKIE='traceory_session'
SESSION_SECONDS=8*60*60
ITERATIONS=310000
_attempts={}
_lock=threading.Lock()

class Credentials(BaseModel):
    username:str=Field(min_length=3,max_length=40)
    password:str=Field(min_length=10,max_length=128)

def valid_name(name):
    name=name.strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}',name):
        raise HTTPException(422,'Use 3–40 letters, numbers, dots, underscores or hyphens.')
    return name

def password_hash(password,salt=None):
    salt=secrets.token_bytes(16) if salt is None else salt
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,ITERATIONS)
    return salt.hex()+':'+digest.hex()

def match(password,stored):
    try: return hmac.compare_digest(password_hash(password,bytes.fromhex(stored.split(':')[0])),stored)
    except ValueError: return False

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def issue(response,user_id):
    token=secrets.token_urlsafe(32)
    with db() as c:
        c.execute('DELETE FROM sessions WHERE expires<=?',(int(time.time()),))
        c.execute('INSERT INTO sessions VALUES (?,?,?)',(digest(token),user_id,int(time.time())+SESSION_SECONDS))
    response.set_cookie(COOKIE,token,max_age=SESSION_SECONDS,httponly=True,samesite='strict',secure=SECURE_COOKIE,path='/')

def resolve(token):
    if not token or len(token)>128: return None
    with db() as c:
        row=c.execute('SELECT users.id,users.username FROM users JOIN sessions ON users.id=sessions.owner_id WHERE token_hash=? AND expires>?',
                      (digest(token),int(time.time()))).fetchone()
    return dict(row) if row else None

def user(request:Request):
    current=resolve(request.cookies.get(COOKIE))
    if not current: raise HTTPException(401,'Sign in to continue.')
    return current

def require_intent(request:Request):
    # A custom header is unobtainable from cross-site HTML forms; no CORS access is granted.
    if request.headers.get('X-Traceory-Request')!='1':
        raise HTTPException(403,'Missing request intent header.')

def throttle(request,name):
    now_s=time.monotonic(); key=(request.client.host if request.client else 'unknown',name)
    with _lock:
        for k,(_,until) in list(_attempts.items()):
            if until<=now_s: _attempts.pop(k,None)
        n,until=_attempts.get(key,(0,now_s+60))
        if n>=8: raise HTTPException(429,'Too many authentication attempts. Wait one minute.')
        _attempts[key]=(n+1,until)
        if len(_attempts)>2000: _attempts.pop(next(iter(_attempts)))

def register(request,response,creds):
    name=valid_name(creds.username);throttle(request,name)
    identifier=uuid.uuid4().hex
    try:
        with db() as c:
            c.execute('INSERT INTO users VALUES (?,?,?,?)',(identifier,name,password_hash(creds.password),now()))
    except sqlite3.IntegrityError as exc: raise HTTPException(409,'Username is already registered.') from exc
    issue(response,identifier)
    return {'id':identifier,'username':name}

def login(request,response,creds):
    name=valid_name(creds.username);throttle(request,name)
    with db() as c: row=c.execute('SELECT * FROM users WHERE username=?',(name,)).fetchone()
    if not match(creds.password,row['password'] if row else '00'*16+':'+'00'*32) or not row:
        raise HTTPException(401,'Incorrect username or password.')
    issue(response,row['id'])
    return {'id':row['id'],'username':name}

def logout(request,response):
    token=request.cookies.get(COOKIE)
    if token:
        with db() as c: c.execute('DELETE FROM sessions WHERE token_hash=?',(digest(token),))
    response.delete_cookie(COOKIE,path='/')
