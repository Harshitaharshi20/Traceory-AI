"""Durable SQLite job ledger with a bounded asynchronous worker pool."""
import asyncio
import json
import logging
from config import INCOMING,OUTPUT,KEY,WORKERS
from database import db,event,now
from services.watermark import embed,verify,MediaError

log=logging.getLogger('traceory.jobs')

def queued_jobs():
    with db() as c:
        # Single service instance. Recover interrupted workers after process restart.
        c.execute("UPDATE jobs SET status='queued',progress=0,started=NULL WHERE status='running' AND mode='file'")
        rows=c.execute("SELECT id FROM jobs WHERE status='queued' AND mode='file' ORDER BY created").fetchall()
        return [r['id'] for r in rows]

def process(job_id):
    with db() as c:
        claimed=c.execute("UPDATE jobs SET status='running',started=?,progress=1 WHERE id=? AND status='queued'",(now(),job_id))
        if claimed.rowcount!=1: return
        job=c.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        event(c,job['owner_id'],'job.running','Worker claimed job.',job_id)
    src=INCOMING/f'{job_id}.upload'
    dest=OUTPUT/f"{job['marker_id']}.mp4" if job['kind']=='embed' else None
    def progress(value):
        with db() as c:
            c.execute('UPDATE jobs SET progress=MAX(progress,?) WHERE id=?',(value,job_id))
    try:
        if not src.is_file(): raise MediaError('Input is missing; submit the video again.')
        if job['kind']=='embed':
            metrics=embed(src,dest,job['marker_id'],KEY,progress)
            result={'copy_id':job['marker_id'],'metrics':metrics,'download_url':f"/api/copies/{job['marker_id']}/video"}
            with db() as c:
                c.execute('INSERT INTO copies(id,owner_id,label,filename,mode,source_sha256,created,metrics,has_video,status) VALUES (?,?,?,?,?,?,?,?,?,?)',
                          (job['marker_id'],job['owner_id'],job['label'],job['filename'],'file',job['source_sha256'],now(),json.dumps(metrics),1,'ready'))
                finish(c,job,result)
        else:
            raw=verify(src,KEY,progress); matches=[]
            identifiers=set(raw['matches'])
            if raw['aggregate_match']: identifiers.add(raw['aggregate_match'])
            with db() as c:
                for identifier in sorted(identifiers):
                    row=c.execute("SELECT id,label,filename,mode FROM copies WHERE id=? AND owner_id=? AND status IN ('ready','complete')",(identifier,job['owner_id'])).fetchone()
                    if row:
                        matches.append({**dict(row),'frames_matched':raw['matches'].get(identifier,0),
                                        'aggregate_frames':raw['aggregate_frames'] if identifier==raw['aggregate_match'] else 0})
                result={'status':'verified' if matches else 'not_detected','frames_sampled':raw['frames_sampled'],'matches':matches,
                        'note':'Signature match links a registered copy; it is not proof of ownership or a person’s responsibility.'}
                finish(c,job,result)
    except Exception as exc:
        if dest: dest.unlink(missing_ok=True)
        message=str(exc) if isinstance(exc,MediaError) else 'Processing failed. Check server logs and retry.'
        if not isinstance(exc,MediaError): log.exception('Job %s failed',job_id)
        with db() as c:
            c.execute("UPDATE jobs SET status='failed',completed=?,error=? WHERE id=?",(now(),message,job_id))
            event(c,job['owner_id'],'job.failed',message,job_id)
    finally:
        src.unlink(missing_ok=True)

def finish(c,job,result):
    c.execute("UPDATE jobs SET status='succeeded',progress=100,completed=?,result=? WHERE id=?",(now(),json.dumps(result),job['id']))
    event(c,job['owner_id'],'job.succeeded','Protection complete.' if job['kind']=='embed' else 'Verification complete.',job['id'])

class JobPool:
    def __init__(self):
        self.queue=asyncio.Queue()
        self.tasks=[]
    async def start(self):
        for job_id in queued_jobs(): self.queue.put_nowait(job_id)
        self.tasks=[asyncio.create_task(self.worker()) for _ in range(WORKERS)]
    async def worker(self):
        while True:
            job_id=await self.queue.get()
            try:
                if job_id is None: return
                await asyncio.to_thread(process,job_id)
            except Exception: log.exception('Worker error for %s',job_id)
            finally: self.queue.task_done()
    async def stop(self):
        # Finish in-flight jobs, then stop. Queued jobs survive hard interruption in DB.
        for _ in self.tasks: self.queue.put_nowait(None)
        await asyncio.gather(*self.tasks)
