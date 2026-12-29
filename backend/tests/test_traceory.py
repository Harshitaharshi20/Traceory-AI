"""Integration verification using real FFmpeg media; no network or credentials."""
import os
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

TEMP=tempfile.TemporaryDirectory()
os.environ['TRACEORY_DATA']=TEMP.name
os.environ['TRACEORY_WORKERS']='2'
from main import app
from config import KEY, INCOMING, OUTPUT
from services.watermark import TrajectoryCodec, LUMA, new_id, run, decoder, read_frame, FRAME_BYTES
from database import db, now, event
from auth import password_hash,match

INTENT={'X-Traceory-Request':'1'}
RAW={**INTENT,'Content-Type':'application/octet-stream'}

def submit(client,kind,data,name='source.mp4',label='Test copy'):
    return client.post('/api/jobs',params={'kind':kind,'filename':name,'label':label},headers=RAW,content=data)

def wait(client,job_id,timeout=100):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        r=client.get('/api/jobs/'+job_id)
        assert r.status_code==200,r.text
        item=r.json()
        if item['status'] in ('succeeded','failed'): return item
        time.sleep(.08)
    raise AssertionError('Job timed out.')

def account(client,name):
    response=client.post('/api/auth/register',headers=INTENT,json={'username':name,'password':'test-password-102'})
    assert response.status_code==201,response.text
    return response.json()

class TraceoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=Path(TEMP.name)
        cls.source=cls.root/'synthetic.mp4'
        run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=640x360:rate=24',
             '-f','lavfi','-i','sine=frequency=440:sample_rate=44100','-t','4',
             '-c:v','libx264','-threads','1','-c:a','aac',str(cls.source)])
        cls.video=cls.source.read_bytes()

    def test_codec_raw_temporal_positions_and_wrong_key(self):
        rng=np.random.default_rng(12);base=rng.integers(48,205,LUMA,dtype=np.uint8).tobytes()
        codec=TrajectoryCodec(KEY);other=TrajectoryCodec(b'x'*32);marker=new_id()
        for phase in range(4):
            marked=codec.embed_luma(base,marker,phase)
            self.assertEqual(codec.inspect(marked)[phase][0],marker)
            self.assertNotIn(marker,[x[0] for x in other.inspect(marked)])
            diff=np.frombuffer(marked,np.uint8).astype(float)-np.frombuffer(base,np.uint8)
            self.assertGreater(10*np.log10(255**2/np.mean(diff**2)),30)

    def test_auth_intent_logout_and_password_storage(self):
        with TestClient(app) as client:
            self.assertEqual(client.get('/health').json()['workers'],2)
            self.assertIn('Video integrity studio',client.get('/').text)
            self.assertEqual(client.get('/api/jobs').status_code,401)
            self.assertEqual(client.post('/api/auth/register',json={'username':'auth-user','password':'test-password-102'}).status_code,403)
            u=account(client,'auth-user')
            with db() as c: stored=c.execute('SELECT password FROM users WHERE id=?',(u['id'],)).fetchone()[0]
            self.assertNotIn('test-password-102',stored);self.assertTrue(match('test-password-102',stored))
            self.assertEqual(client.post('/api/auth/logout',headers=INTENT).status_code,200)
            self.assertEqual(client.get('/api/auth/me').status_code,401)
            self.assertEqual(client.post('/api/auth/login',headers=INTENT,json={'username':'auth-user','password':'bad-password1'}).status_code,401)
            self.assertEqual(client.post('/api/auth/login',headers=INTENT,json={'username':'auth-user','password':'test-password-102'}).status_code,200)

    def test_parallel_jobs_verify_reencode_and_isolation(self):
        with TestClient(app) as client:
            account(client,'pipeline-user')
            with ThreadPoolExecutor(max_workers=2) as ex:
                responses=list(ex.map(lambda n:submit(client,'embed',self.video,name=f'copy-{n}.mp4',label=f'Partner {n}'),range(2)))
            self.assertTrue(all(r.status_code==202 for r in responses),[r.text for r in responses])
            jobs=[wait(client,r.json()['id']) for r in responses]
            for job in jobs: self.assertEqual(job['status'],'succeeded',job)
            self.assertLess(max(j['started'] for j in jobs),min(j['completed'] for j in jobs),'Workers did not overlap')
            first,second=[j['result']['copy_id'] for j in jobs]
            self.assertNotEqual(first,second)
            for job in jobs:
                self.assertGreater(job['result']['metrics']['embedding_luma_psnr_db'],35)
                self.assertGreaterEqual(job['result']['metrics']['frames_processed'],90)
            protected=client.get(f'/api/copies/{first}/video')
            self.assertEqual(protected.status_code,200)
            disk=self.root/'marked.mp4';disk.write_bytes(protected.content)
            info=run(['ffprobe','-v','error','-show_streams','-of','json',str(disk)])
            self.assertIn(b'"codec_type": "audio"',info)
            marked=submit(client,'verify',protected.content,'marked.mp4')
            plain=submit(client,'verify',self.video,'plain.mp4')
            verified=wait(client,marked.json()['id']);unmarked=wait(client,plain.json()['id'])
            self.assertEqual(verified['result']['matches'][0]['id'],first,verified)
            self.assertEqual(unmarked['result']['status'],'not_detected',unmarked)
            reencoded=self.root/'reencoded.mp4'
            run(['ffmpeg','-v','error','-y','-i',str(disk),'-c:v','libx264','-threads','1','-crf','23','-c:a','copy',str(reencoded)])
            result=wait(client,submit(client,'verify',reencoded.read_bytes(),'compressed.mp4').json()['id'])
            self.assertEqual(result['result']['matches'][0]['id'],first,result)
            stats=client.get('/api/stats').json()
            self.assertEqual((stats['copies'],stats['checks'],stats['verified']),(2,3,2))
            self.assertTrue(any(e['event_type']=='job.running' for e in client.get('/api/events').json()))
            # Second account may inspect its own uploads, but cannot enumerate the other account's signatures or output.
            token=client.cookies.get('traceory_session')
            account(client,'other-user')
            self.assertEqual(client.get(f'/api/copies/{first}/video').status_code,404)
            self.assertEqual(client.get('/api/jobs/'+jobs[0]['id']).status_code,404)
            self.assertEqual(client.get('/api/copies').json(),[])
            self.assertEqual(client.delete('/api/copies/'+first,headers=INTENT).status_code,404)
            foreign=wait(client,submit(client,'verify',protected.content,'foreign.mp4').json()['id'])
            self.assertEqual(foreign['result']['status'],'not_detected')
            self.assertEqual(foreign['result']['matches'],[])
            client.cookies.set('traceory_session',token,domain='testserver.local',path='/')
            self.assertIn(first,[r['id'] for r in client.get('/api/copies').json()])
            self.assertFalse(list(INCOMING.glob('*.upload')))
            self.assertEqual(client.delete('/api/copies/'+second,headers=INTENT).status_code,200)
            self.assertEqual(client.get('/api/copies/'+second+'/video').status_code,404)
            self.assertFalse((OUTPUT/f'{second}.mp4').exists())

    def test_invalid_media_and_video_access(self):
        with TestClient(app) as client:
            account(client,'invalid-user')
            self.assertEqual(submit(client,'embed',b'').status_code,400)
            self.assertEqual(submit(client,'invalid',b'abc').status_code,422)
            self.assertEqual(client.post('/api/jobs?kind=embed&filename=test.mp4',headers={**RAW,'Content-Length':str(60*1024*1024)},content=b'abc').status_code,413)
            response=submit(client,'embed',b'not a video','bad.txt')
            failed=wait(client,response.json()['id'])
            self.assertEqual(failed['status'],'failed')
            self.assertEqual(client.get('/api/copies/../../video').status_code,404)

    def test_durable_recovery_of_interrupted_job(self):
        with TestClient(app) as client:
            account(client,'recovery-user')
            user=client.get('/api/auth/me').json();token=client.cookies.get('traceory_session')
        identifier=uuid.uuid4().hex; marker=new_id()
        (INCOMING/f'{identifier}.upload').write_bytes(self.video)
        with db() as c:
            c.execute("INSERT INTO jobs(id,owner_id,kind,filename,label,source_sha256,marker_id,status,progress,created) VALUES (?,?,?,?,?,?,?,?,?,?)",(identifier,user['id'],'embed','restart.mp4','Recovery','test',marker,'running',42,now()))
        with TestClient(app) as client:
            client.cookies.set('traceory_session',token)
            result=wait(client,identifier)
            self.assertEqual(result['status'],'succeeded',result)
            self.assertEqual(result['result']['copy_id'],marker)

    def test_authenticated_live_frame_and_signature_mapping(self):
        with TestClient(app) as client:
            account(client,'live-user')
            response=client.post('/api/live',headers=INTENT,json={'label':'Interview live demo'})
            self.assertEqual(response.status_code,201,response.text)
            stream=response.json()
            # Turn generated raw video frames into real WebSocket inputs.
            raw=run(['ffmpeg','-v','error','-i',str(self.source),'-frames:v','1','-pix_fmt','gray','-f','rawvideo','-threads','1','pipe:1'])
            self.assertEqual(len(raw),LUMA)
            with self.assertRaises(WebSocketDisconnect):
                with client.websocket_connect(stream['ws_path'],headers={'origin':'https://untrusted.invalid'}): pass
            encoded_frames=[]
            with client.websocket_connect(stream['ws_path'],headers={'origin':'http://testserver'}) as ws:
                for phase in range(4):
                    for _ in range(6):
                        ws.send_bytes(raw);marked=ws.receive_bytes()
                        self.assertEqual(len(marked),LUMA)
                        self.assertEqual(TrajectoryCodec(KEY).inspect(marked)[phase][0],stream['copy_id'])
                        encoded_frames.append(marked)
                        time.sleep(.045)
            copy=next(x for x in client.get('/api/copies').json() if x['id']==stream['copy_id'])
            self.assertEqual(copy['status'],'complete')
            self.assertEqual(copy['metrics']['frames_processed'],24)
            self.assertFalse(copy['has_video'])
            recording=self.root/'live-recording.mp4'
            subprocess.run(['ffmpeg','-v','error','-y','-f','rawvideo','-pixel_format','gray','-video_size','640x360',
                            '-framerate','12','-i','pipe:0','-c:v','libx264','-threads','1','-crf','17','-pix_fmt','yuv420p',str(recording)],
                           input=b''.join(encoded_frames),check=True)
            verified=wait(client,submit(client,'verify',recording.read_bytes(),'live-recording.mp4').json()['id'])
            self.assertEqual(verified['status'],'succeeded',verified)
            self.assertEqual(verified['result']['matches'][0]['id'],stream['copy_id'],verified)
            # Real-time inspection over a separate authenticated WebSocket, persisted as a job.
            response=client.post('/api/live/verify',headers=INTENT,json={'label':'Candidate live stream'})
            self.assertEqual(response.status_code,201,response.text)
            inspection=response.json()
            with client.websocket_connect(inspection['ws_path'],headers={'origin':'http://testserver'}) as ws:
                ws.send_bytes(raw);negative=ws.receive_json()
                self.assertEqual(negative['status'],'not_detected')
                ws.send_bytes(encoded_frames[0]);positive=ws.receive_json()
                self.assertEqual(positive['status'],'verified')
                self.assertEqual(positive['matches'][0]['id'],stream['copy_id'])
            detailed=wait(client,inspection['job_id'])
            self.assertEqual(detailed['status'],'succeeded')
            self.assertEqual(detailed['mode'],'live')
            self.assertEqual(detailed['result']['matches'][0]['id'],stream['copy_id'])
    def test_short_audio_preserves_full_video(self):
        source=self.root/'short-audio.mp4'
        run(['ffmpeg','-v','error','-y','-i',str(self.source),'-f','lavfi','-i','sine=frequency=440:duration=1','-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac',str(source)])
        with TestClient(app) as client:
            account(client,'short-audio-user')
            response=submit(client,'embed',source.read_bytes(),name='short-audio.mp4')
            self.assertEqual(response.status_code,202,response.text)
            job=wait(client,response.json()['id'])
            self.assertEqual(job['status'],'succeeded',job)
            self.assertGreaterEqual(job['result']['metrics']['frames_processed'],90)
            copy_id=job['result']['copy_id']
            protected=client.get(f'/api/copies/{copy_id}/video')
            self.assertEqual(protected.status_code,200)
            disk=self.root/'short-audio-marked.mp4'; disk.write_bytes(protected.content)
            duration=float(run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=duration','-of','csv=p=0',str(disk)]))
            self.assertGreater(duration,3.9)
            self.assertLess(duration,4.1)
            result=wait(client,submit(client,'verify',protected.content,name='marked.mp4').json()['id'])
            self.assertEqual(result['status'],'succeeded',result)
            self.assertEqual(result['result']['matches'][0]['id'],copy_id,result)

if __name__=='__main__': unittest.main()
