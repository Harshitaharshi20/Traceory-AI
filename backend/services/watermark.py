"""Keyed transform-domain copy fingerprinting with frame-by-frame processing.

A signed token is spread across mid-frequency DCT coefficients in moving
quadrants. The detector searches all four quadrants and validates the HMAC.
This is an experimental low-visibility watermark, not a proven DRM scheme.
"""
import hmac
import json
import math
import os
import secrets
import subprocess
import tempfile
import threading
from pathlib import Path
os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
import numpy as np

WIDTH, HEIGHT, FPS = 640, 360, 24
LUMA = WIDTH * HEIGHT
FRAME_BYTES = LUMA * 3 // 2
MAX_SECONDS = 90
MAGIC = b'TR'
BITS, REPEATS, MARGIN = 144, 5, 24.0
NORMALIZE = 'scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2,setsar=1'
FORMATS = 'mov,matroska,webm,avi,mpegts'
C = np.cos((np.pi / 8) * (np.arange(8)[None, :] + 0.5) * np.arange(8)[:, None]) * 0.5
C[0] /= np.sqrt(2)
C = C.astype(np.float32)

class MediaError(Exception):
    pass

def new_id():
    return secrets.token_hex(8)

def payload(identifier, key):
    raw = MAGIC + bytes.fromhex(identifier)
    return raw + hmac.digest(key, raw, 'sha256')[:8]

def token_bits(identifier, key):
    return np.unpackbits(np.frombuffer(payload(identifier,key),dtype=np.uint8))

def decode_bits(bits, key):
    raw = np.packbits(np.asarray(bits,dtype=np.uint8)).tobytes()
    if raw[:2] == MAGIC and hmac.compare_digest(raw[10:],hmac.digest(key,raw[:10],'sha256')[:8]):
        return raw[2:10].hex()
    return None

class TrajectoryCodec:
    """A four-position, keyed spatial trajectory. Frame phase cycles every 12 frames."""
    def __init__(self,key):
        self.key=key
        self.locations=[]
        for phase in range(4):
            yy,xx=np.mgrid[(phase//2)*22:(phase//2)*22+22,(phase%2)*40:(phase%2)*40+40]
            seed=int.from_bytes(hmac.digest(key,b'traceory-blocks-v1'+bytes([phase]),'sha256')[:8],'big')
            pick=np.random.default_rng(seed).choice(xx.size,BITS*REPEATS,replace=False)
            self.locations.append((yy.ravel()[pick],xx.ravel()[pick]))

    @staticmethod
    def blocks(frame):
        return frame.reshape(HEIGHT//8,8,WIDTH//8,8).transpose(0,2,1,3)

    def embed_luma(self,luma,identifier,phase):
        image=np.frombuffer(luma,dtype=np.uint8).reshape(HEIGHT,WIDTH).copy()
        blocks=self.blocks(image)
        y,x=self.locations[phase%4]
        samples=blocks[y,x].astype(np.float32)-128
        coefs=C@samples@C.T
        # Encode a bit as the sign of a mid-frequency coefficient difference.
        # Change both coefficients equally to avoid introducing a DC bias.
        bits=np.tile(token_bits(identifier,self.key),REPEATS)
        direction=2*bits.astype(np.float32)-1
        diff=coefs[:,2,3]-coefs[:,3,2]
        change=direction*np.maximum(0,MARGIN-direction*diff)/2
        coefs[:,2,3]+=change
        coefs[:,3,2]-=change
        corrected=np.clip(np.rint(C.T@coefs@C+128),0,255).astype(np.uint8)
        blocks[y,x]=corrected
        return image.tobytes()

    def observations(self,luma):
        image=np.frombuffer(luma,dtype=np.uint8).reshape(HEIGHT,WIDTH)
        blocks=self.blocks(image)
        obs=[]
        for y,x in self.locations:
            coefs=C@(blocks[y,x].astype(np.float32)-128)@C.T
            # Majority vote across keyed redundant blocks; use clipped strength for ties/aggregation.
            diffs=(coefs[:,2,3]-coefs[:,3,2]).reshape(REPEATS,BITS)
            votes=np.sign(diffs).sum(axis=0)
            obs.append(votes)
        return obs

    def inspect(self,luma):
        result=[]
        magic=np.unpackbits(np.frombuffer(MAGIC,dtype=np.uint8))
        for votes in self.observations(luma):
            bits=(votes>0).astype(np.uint8)
            result.append((decode_bits(bits,self.key),int(np.sum(bits[:16]==magic)),votes))
        return result

def run(args,timeout=20):
    try:
        return subprocess.run(args,check=True,capture_output=True,timeout=timeout).stdout
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired,FileNotFoundError) as exc:
        raise MediaError('Cannot process this video. Supported formats: MP4, MOV, WebM, MKV, AVI and MPEG-TS.') from exc

def probe(path):
    raw=run(['ffprobe','-v','error','-protocol_whitelist','file,pipe','-format_whitelist',FORMATS,
             '-show_streams','-show_format','-of','json',str(path)])
    try:
        info=json.loads(raw)
        video=next(s for s in info['streams'] if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic'))
        duration=float(info['format']['duration']); w,h=int(video['width']),int(video['height'])
        if not math.isfinite(duration) or not 0.25 <= duration <= MAX_SECONDS or not 0<w<=1920 or not 0<h<=1080:
            raise MediaError(f'Video must be 0.25–{MAX_SECONDS} seconds and at most 1920×1080.')
        return {'duration':duration,'width':w,'height':h,'audio':any(s['codec_type']=='audio' for s in info['streams'])}
    except (KeyError,StopIteration,TypeError,ValueError) as exc:
        raise MediaError('A supported video with known duration is required.') from exc

def decoder(source,fps):
    return ['ffmpeg','-nostdin','-v','error','-threads','1','-protocol_whitelist','file,pipe',
            '-format_whitelist',FORMATS,'-i',str(source),'-map','0:v:0','-t',str(MAX_SECONDS),
            '-filter_threads','1','-vf',NORMALIZE+f',fps={fps},format=yuv420p',
            '-f','rawvideo','-pix_fmt','yuv420p','-threads','1','pipe:1']

def read_frame(pipe,size):
    data=bytearray()
    while len(data)<size:
        chunk=pipe.read(size-len(data))
        if not chunk:
            break
        data.extend(chunk)
    if not data: return None
    if len(data)!=size: raise MediaError('Truncated decoded video frame.')
    return bytes(data)

def terminate(process):
    if process is not None and process.poll() is None:
        process.kill()
    if process is not None:
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired: pass

def embed(source,dest,identifier,key,progress=lambda p:None):
    info=probe(source); codec=TrajectoryCodec(key)
    encargs=['ffmpeg','-nostdin','-v','error','-y','-f','rawvideo','-pix_fmt','yuv420p',
             '-s',f'{WIDTH}x{HEIGHT}','-r',str(FPS),'-i','pipe:0',
             '-threads','1','-protocol_whitelist','file,pipe','-format_whitelist',FORMATS,'-i',str(source),
             '-map','0:v:0','-map','1:a:0?','-c:v','libx264','-threads','2','-preset','fast','-crf','17',
             '-c:a','aac',*(['-af','apad'] if info['audio'] else []),'-shortest','-movflags','+faststart',str(dest)]
    dec=enc=timer=None
    count=0; squared=0.0; deadline=False
    def expire():
        nonlocal deadline
        deadline=True
        terminate(dec); terminate(enc)
    with tempfile.TemporaryFile() as errors:
        try:
            dec=subprocess.Popen(decoder(source,FPS),stdout=subprocess.PIPE,stderr=errors)
            enc=subprocess.Popen(encargs,stdin=subprocess.PIPE,stderr=errors)
            timer=threading.Timer(240,expire); timer.daemon=True; timer.start()
            while count < MAX_SECONDS*FPS:
                frame=read_frame(dec.stdout,FRAME_BYTES)
                if frame is None: break
                marked=codec.embed_luma(frame[:LUMA],identifier,(count//12)%4)
                d=np.frombuffer(marked,np.uint8).astype(np.float32)-np.frombuffer(frame[:LUMA],np.uint8)
                squared+=float(np.dot(d,d))
                enc.stdin.write(marked+frame[LUMA:])
                count+=1
                if count%12==0: progress(min(95,int(count/(info['duration']*FPS)*90)))
            enc.stdin.close()
            if dec.wait(timeout=10)!=0 or enc.wait(timeout=30)!=0 or not count or deadline:
                raise MediaError('Video encoding failed or exceeded the processing limit.')
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise MediaError('Video processing failed or timed out.') from exc
        finally:
            if timer: timer.cancel()
            terminate(dec); terminate(enc)
            if dec and dec.stdout: dec.stdout.close()
            if enc and enc.stdin and not enc.stdin.closed: enc.stdin.close()
    mse=squared/(count*LUMA)
    return {'frames_processed':count,'duration':count/FPS,'width':WIDTH,'height':HEIGHT,
            'embedding_luma_psnr_db':None if not mse else round(10*math.log10(255**2/mse),2)}

def verify(source,key,progress=lambda p:None):
    info=probe(source); codec=TrajectoryCodec(key)
    hits={};count=0;aggregate=np.zeros(BITS,dtype=np.float32); evidence=0;dec=timer=None
    def expire(): terminate(dec)
    with tempfile.TemporaryFile() as errors:
        try:
            dec=subprocess.Popen(decoder(source,4),stdout=subprocess.PIPE,stderr=errors)
            timer=threading.Timer(120,expire);timer.daemon=True;timer.start()
            while count < MAX_SECONDS*4:
                frame=read_frame(dec.stdout,FRAME_BYTES)
                if frame is None: break
                observations=codec.inspect(frame[:LUMA])
                found={item[0] for item in observations if item[0]}
                for identifier in found: hits[identifier]=hits.get(identifier,0)+1
                if not found:
                    best=max(observations,key=lambda v:v[1])
                    if best[1]>=14:
                        aggregate+=best[2];evidence+=1
                count+=1
                if count%4==0: progress(min(95,int(count/(info['duration']*4)*90)))
            if dec.wait(timeout=10)!=0 or not count: raise MediaError('Video decode failed or exceeded processing limit.')
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise MediaError('Video decoding failed or timed out.') from exc
        finally:
            if timer: timer.cancel()
            terminate(dec)
            if dec and dec.stdout: dec.stdout.close()
    # Aggregate authenticated evidence from multiple temporal samples only if no direct match exists.
    recovered=decode_bits((aggregate>0).astype(np.uint8),key) if evidence>=3 and not hits else None
    return {'frames_sampled':count,'matches':hits,'aggregate_match':recovered,'aggregate_frames':evidence if recovered else 0}
