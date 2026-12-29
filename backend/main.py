"""Traceory AI authenticated video studio and asynchronous processing API."""
import asyncio
import hashlib
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import FastAPI,Depends,HTTPException,Request,Response,WebSocket,WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from config import ROOT,DATA,INCOMING,OUTPUT,UPLOAD_LIMIT,KEY,WORKERS
from database import db,init,event,now,public_job,public_copy
from auth import Credentials,user,require_intent,register,login,logout,resolve,COOKIE
from jobs import JobPool
from services.watermark import LUMA,new_id,TrajectoryCodec,decode_bits,BITS
import numpy as np

logger=logging.getLogger('traceory')

@asynccontextmanager
async def lifespan(app):
    init()
    pool=JobPool();await pool.start();app.state.pool=pool
    app.state.live=set();app.state.uploads=asyncio.Semaphore(4)
    try: yield
    finally: await pool.stop()

app=FastAPI(title='Traceory AI',version='1.0.0',lifespan=lifespan,docs_url=None,redoc_url=None)
app.mount('/assets',StaticFiles(directory=ROOT/'web'),name='assets')

@app.middleware('http')
async def headers(request,call_next):
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; media-src 'self' blob:; connect-src 'self' ws: wss:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    if request.url.path.startswith('/api'): response.headers['Cache-Control']='no-store'
    return response

@app.get('/')
def home(): return FileResponse(ROOT/'web'/'index.html')
@app.get('/docs',include_in_schema=False)
def documentation(): return FileResponse(ROOT/'web'/'docs.html')
@app.get('/health')
def health(): return {'status':'ok','workers':WORKERS,'mode':'authenticated-local'}
@app.post('/api/auth/register',status_code=201,dependencies=[Depends(require_intent)])
def signup(request:Request,response:Response,creds:Credentials): return register(request,response,creds)
@app.post('/api/auth/login',dependencies=[Depends(require_intent)])
def signin(request:Request,response:Response,creds:Credentials): return login(request,response,creds)
@app.post('/api/auth/logout',dependencies=[Depends(require_intent)])
def signout(request:Request,response:Response):
    logout(request,response);return {'status':'signed_out'}
@app.get('/api/auth/me')
def me(current=Depends(user)): return current

def owner_job(job_id,owner):
    with db() as c: row=c.execute('SELECT * FROM jobs WHERE id=? AND owner_id=?',(job_id,owner)).fetchone()
    if not row: raise HTTPException(404,'Job not found.')
    return public_job(row)

def safe_name(filename):
    return Path(filename.replace('\\','/')).name[:200].strip() or 'video'

@app.post('/api/jobs',status_code=202,dependencies=[Depends(require_intent)])
async def submit(request:Request,kind:str,filename:str,label:str='',current=Depends(user)):
    if kind not in ('embed','verify'): raise HTTPException(422,'Choose embed or verify.')
    if request.headers.get('content-type','').split(';')[0]!='application/octet-stream':
        raise HTTPException(415,'Send the raw video body as application/octet-stream.')
    size=request.headers.get('content-length')
    if size:
        try: length=int(size)
        except ValueError: raise HTTPException(400,'Invalid content-length.')
        if length>UPLOAD_LIMIT: raise HTTPException(413,'Upload exceeds 50 MiB.')
    filename=safe_name(filename);label=label.strip()[:100] or filename[:100]
    identifier=uuid.uuid4().hex;src=INCOMING/f'{identifier}.upload'
    marker=new_id() if kind=='embed' else None
    digest=hashlib.sha256();total=0;committed=False
    async with request.app.state.uploads:
        try:
            with src.open('xb') as f:
                async for chunk in request.stream():
                    total+=len(chunk)
                    if total>UPLOAD_LIMIT: raise HTTPException(413,'Upload exceeds 50 MiB.')
                    digest.update(chunk);f.write(chunk)
            if not total: raise HTTPException(400,'Empty video.')
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                active=c.execute("SELECT COUNT(*) FROM jobs WHERE owner_id=? AND status IN ('queued','running')",(current['id'],)).fetchone()[0]
                global_active=c.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
                copies=c.execute('SELECT COUNT(*) FROM copies WHERE owner_id=?',(current['id'],)).fetchone()[0]
                embeds=c.execute("SELECT COUNT(*) FROM jobs WHERE owner_id=? AND kind='embed' AND status IN ('queued','running')",(current['id'],)).fetchone()[0]
                if active>=8 or global_active>=40: raise HTTPException(429,'Processing queue is full. Try again later.')
                if kind=='embed' and copies+embeds>=100: raise HTTPException(409,'Copy registry limit reached.')
                c.execute('INSERT INTO jobs(id,owner_id,kind,filename,label,source_sha256,marker_id,status,created) VALUES (?,?,?,?,?,?,?,?,?)',
                          (identifier,current['id'],kind,filename,label,digest.hexdigest(),marker,'queued',now()))
                event(c,current['id'],'job.queued',f'{kind.capitalize()} job accepted.',identifier)
            committed=True
            request.app.state.pool.queue.put_nowait(identifier)
            return owner_job(identifier,current['id'])
        finally:
            if not committed: src.unlink(missing_ok=True)

@app.get('/api/jobs')
def job_list(current=Depends(user)):
    with db() as c: return [public_job(r) for r in c.execute('SELECT * FROM jobs WHERE owner_id=? ORDER BY created DESC LIMIT 100',(current['id'],))]
@app.get('/api/jobs/{job_id}')
def job_detail(job_id:str,current=Depends(user)): return owner_job(job_id,current['id'])

@app.get('/api/copies')
def copies(current=Depends(user)):
    with db() as c: return [public_copy(r) for r in c.execute('SELECT * FROM copies WHERE owner_id=? ORDER BY created DESC LIMIT 100',(current['id'],))]
@app.get('/api/copies/{copy_id}/video')
def video(copy_id:str,current=Depends(user)):
    if len(copy_id)!=16 or any(ch not in '0123456789abcdef' for ch in copy_id): raise HTTPException(404,'Copy not found.')
    with db() as c: row=c.execute('SELECT id FROM copies WHERE id=? AND owner_id=? AND has_video=1',(copy_id,current['id'])).fetchone()
    path=OUTPUT/f'{copy_id}.mp4'
    if not row or not path.is_file(): raise HTTPException(404,'Copy not found.')
    return FileResponse(path,media_type='video/mp4',filename=f'traceory-{copy_id}.mp4',content_disposition_type='inline')

@app.delete('/api/copies/{copy_id}',dependencies=[Depends(require_intent)])
def remove_copy(copy_id:str,current=Depends(user)):
    if len(copy_id)!=16 or any(ch not in '0123456789abcdef' for ch in copy_id): raise HTTPException(404,'Copy not found.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM copies WHERE id=? AND owner_id=?',(copy_id,current['id'])).fetchone()
        if not row: raise HTTPException(404,'Copy not found.')
        if row['status'] in ('pending','streaming'): raise HTTPException(409,'Stop or cancel the live session first.')
        if row['has_video']: (OUTPUT/f'{copy_id}.mp4').unlink(missing_ok=True)
        c.execute('DELETE FROM copies WHERE id=?',(copy_id,))
        event(c,current['id'],'copy.removed','Copy registry record removed.')
    return {'status':'removed'}

@app.get('/api/events')
def events(current=Depends(user)):
    with db() as c: return [dict(r) for r in c.execute('SELECT id,job_id,event_type,created,message FROM events WHERE owner_id=? ORDER BY id DESC LIMIT 50',(current['id'],))]
@app.get('/api/stats')
def stats(current=Depends(user)):
    with db() as c:
        job_rows=c.execute('SELECT kind,status,result FROM jobs WHERE owner_id=?',(current['id'],)).fetchall()
        cp=c.execute("SELECT COUNT(*) FROM copies WHERE owner_id=? AND status IN ('ready','complete')",(current['id'],)).fetchone()[0]
    return {'copies':cp,'queued':sum(r['status']=='queued' for r in job_rows),'running':sum(r['status']=='running' for r in job_rows),
            'checks':sum(r['kind']=='verify' and r['status']=='succeeded' for r in job_rows),
            'verified':sum(r['kind']=='verify' and r['status']=='succeeded' and json.loads(r['result'])['status']=='verified' for r in job_rows),
            'failed':sum(r['status']=='failed' for r in job_rows),'worker_capacity':WORKERS}

class LiveRequest(BaseModel):
    label:str=Field(min_length=1,max_length=100)

@app.post('/api/live',status_code=201,dependencies=[Depends(require_intent)])
def create_live(payload:LiveRequest,current=Depends(user)):
    marker=new_id()
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute("UPDATE copies SET status='failed' WHERE owner_id=? AND status='pending' AND created<?",(current['id'],(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()))
        count=c.execute('SELECT COUNT(*) FROM copies WHERE owner_id=?',(current['id'],)).fetchone()[0]
        pending=c.execute("SELECT COUNT(*) FROM copies WHERE owner_id=? AND status IN ('pending','streaming')",(current['id'],)).fetchone()[0]
        if count>=100 or pending>=3: raise HTTPException(409,'Live session limit reached.')
        c.execute("INSERT INTO copies(id,owner_id,label,filename,mode,created,status) VALUES (?,?,?,?,?,?,?)",
                  (marker,current['id'],payload.label.strip() or 'Live stream','Browser stream','live',now(),'pending'))
        event(c,current['id'],'live.created','Live signature registered.')
    return {'copy_id':marker,'ws_path':f'/ws/live/{marker}','width':640,'height':360,'max_seconds':90}

@app.post('/api/live/{copy_id}/cancel',dependencies=[Depends(require_intent)])
def cancel_live(copy_id:str,current=Depends(user)):
    with db() as c:
        row=c.execute("UPDATE copies SET status='failed' WHERE id=? AND owner_id=? AND mode='live' AND status='pending'",(copy_id,current['id']))
        if not row.rowcount: raise HTTPException(404,'Pending session not found.')
    return {'status':'cancelled'}

@app.websocket('/ws/live/{copy_id}')
async def live(ws:WebSocket,copy_id:str):
    origin=ws.headers.get('origin')
    if not origin or urlsplit(origin).netloc!=ws.headers.get('host'):
        await ws.close(code=1008);return
    current=resolve(ws.cookies.get(COOKIE))
    if not current or len(ws.app.state.live)>=2 or current['id'] in ws.app.state.live:
        await ws.close(code=1008);return
    with db() as c:
        row=c.execute("UPDATE copies SET status='streaming' WHERE id=? AND owner_id=? AND mode='live' AND status='pending'",(copy_id,current['id']))
        if row.rowcount!=1: await ws.close(code=1008);return
        event(c,current['id'],'live.started','Live frame processing started.')
    ws.app.state.live.add(current['id']);count=0;start=time.monotonic();codec=TrajectoryCodec(KEY)
    try:
        await ws.accept()
        while time.monotonic()-start<90 and count<1080:
            remaining=90-(time.monotonic()-start)
            if remaining<=0: break
            try: raw=await asyncio.wait_for(ws.receive_bytes(),timeout=min(12,remaining))
            except asyncio.TimeoutError: break
            if len(raw)!=LUMA:
                await ws.close(code=1003);return
            if count>15 and count/max(time.monotonic()-start,.001)>24:
                await ws.close(code=1008);return
            marked=await asyncio.to_thread(codec.embed_luma,raw,copy_id,(count//6)%4)
            await ws.send_bytes(marked);count+=1
        await ws.close(code=1000)
    except WebSocketDisconnect: pass
    except Exception: logger.exception('Live session failed')
    finally:
        ws.app.state.live.discard(current['id'])
        with db() as c:
            c.execute('UPDATE copies SET status=?,metrics=? WHERE id=?',('complete' if count else 'failed',json.dumps({'frames_processed':count,'duration':round(time.monotonic()-start,2)}),copy_id))
            event(c,current['id'],'live.finished',f'{count} frames processed.')


@app.post('/api/live/verify',status_code=201,dependencies=[Depends(require_intent)])
def create_live_verification(payload:LiveRequest,current=Depends(user)):
    job_id=uuid.uuid4().hex
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute("UPDATE jobs SET status='failed',completed=?,error='Live connection never started.' WHERE owner_id=? AND mode='live' AND status='queued' AND created<?",
                  (now(),current['id'],(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()))
        active=c.execute("SELECT COUNT(*) FROM jobs WHERE owner_id=? AND status IN ('queued','running')",(current['id'],)).fetchone()[0]
        if active>=8: raise HTTPException(429,'Too many active jobs.')
        c.execute("INSERT INTO jobs(id,owner_id,kind,filename,label,source_sha256,status,mode,created) VALUES (?,?,?,?,?,?,?,?,?)",
                  (job_id,current['id'],'verify','Browser live stream',payload.label.strip() or 'Live inspection','','queued','live',now()))
        event(c,current['id'],'live.verify.queued','Live verification session created.',job_id)
    return {'job_id':job_id,'ws_path':f'/ws/verify/{job_id}','width':640,'height':360,'max_seconds':90}

@app.post('/api/live/verify/{job_id}/cancel',dependencies=[Depends(require_intent)])
def cancel_live_verification(job_id:str,current=Depends(user)):
    with db() as c:
        changed=c.execute("UPDATE jobs SET status='failed',completed=?,error='Live session cancelled.' WHERE id=? AND owner_id=? AND mode='live' AND status='queued'",(now(),job_id,current['id']))
        if not changed.rowcount: raise HTTPException(404,'Pending live verification not found.')
    return {'status':'cancelled'}

def registered_matches(owner,hits,recovered=None,evidence=0):
    ids=set(hits)
    if recovered: ids.add(recovered)
    items=[]
    with db() as c:
        for mid in sorted(ids):
            row=c.execute("SELECT id,label,filename,mode FROM copies WHERE id=? AND owner_id=? AND status IN ('ready','complete')",(mid,owner)).fetchone()
            if row: items.append({**dict(row),'frames_matched':hits.get(mid,0),'aggregate_frames':evidence if mid==recovered else 0})
    return items

@app.websocket('/ws/verify/{job_id}')
async def live_verify(ws:WebSocket,job_id:str):
    origin=ws.headers.get('origin');current=resolve(ws.cookies.get(COOKIE))
    if not origin or urlsplit(origin).netloc!=ws.headers.get('host') or not current or len(ws.app.state.live)>=2 or current['id'] in ws.app.state.live:
        await ws.close(code=1008);return
    with db() as c:
        claimed=c.execute("UPDATE jobs SET status='running',started=?,progress=1 WHERE id=? AND owner_id=? AND mode='live' AND status='queued'",
                          (now(),job_id,current['id']))
        if claimed.rowcount!=1: await ws.close(code=1008);return
        event(c,current['id'],'live.verify.started','Live verification worker connected.',job_id)
    ws.app.state.live.add(current['id'])
    codec=TrajectoryCodec(KEY);start=time.monotonic();count=0;hits={};aggregate=np.zeros(BITS,dtype=np.float32);evidence=0
    results=[];failure=None
    try:
        await ws.accept()
        while time.monotonic()-start<90 and count<1080:
            remaining=90-(time.monotonic()-start)
            if remaining<=0: break
            try: raw=await asyncio.wait_for(ws.receive_bytes(),timeout=min(12,remaining))
            except asyncio.TimeoutError: break
            if len(raw)!=LUMA:
                failure='Invalid frame size.';await ws.close(code=1003);break
            if count>15 and count/max(time.monotonic()-start,.001)>24:
                failure='Frame rate limit exceeded.';await ws.close(code=1008);break
            observations=await asyncio.to_thread(codec.inspect,raw)
            found={x[0] for x in observations if x[0]}
            for mid in found: hits[mid]=hits.get(mid,0)+1
            if not found:
                best=max(observations,key=lambda x:x[1])
                if best[1]>=14: aggregate+=best[2];evidence+=1
            recovered=decode_bits((aggregate>0).astype(np.uint8),KEY) if not hits and evidence>=3 else None
            count+=1
            results=registered_matches(current['id'],hits,recovered,evidence)
            await ws.send_json({'status':'verified' if results else 'not_detected','frames_sampled':count,'matches':results})
            if count%10==0:
                with db() as c: c.execute('UPDATE jobs SET progress=? WHERE id=?',(min(99,int((time.monotonic()-start)/90*100)),job_id))
        if not failure: await ws.close(code=1000)
    except WebSocketDisconnect: pass
    except Exception:
        logger.exception('Live verification failed');failure='Live verification processing failed.'
    finally:
        ws.app.state.live.discard(current['id'])
        with db() as c:
            if count and not failure:
                result={'status':'verified' if results else 'not_detected','frames_sampled':count,'matches':results,
                        'note':'Signature match links a registered copy, not ownership or personal responsibility.'}
                c.execute("UPDATE jobs SET status='succeeded',progress=100,completed=?,result=? WHERE id=?",(now(),json.dumps(result),job_id))
                event(c,current['id'],'live.verify.succeeded',f'{count} live frames inspected.',job_id)
            else:
                c.execute("UPDATE jobs SET status='failed',completed=?,error=? WHERE id=?",(now(),failure or 'No frames were inspected.',job_id))
                event(c,current['id'],'live.verify.failed',failure or 'No frames inspected.',job_id)
