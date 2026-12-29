"""Reproducible synthetic-only quality and compression benchmark."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from services.watermark import embed,verify,new_id,run,NORMALIZE

def psnr(source,marked):
    cmd=['ffmpeg','-hide_banner','-nostdin','-i',str(source),'-i',str(marked),
         '-filter_complex_threads','1','-filter_complex',
         f'[0:v]{NORMALIZE},fps=24[a];[1:v]{NORMALIZE},fps=24[b];[a][b]psnr',
         '-f','null','-']
    compare=subprocess.run(cmd,check=True,capture_output=True,timeout=90)
    found=re.search(r'average:([0-9.]+|inf)',compare.stderr.decode())
    return round(float(found[1]),2) if found and found[1]!='inf' else None

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=Path('benchmark-results.json'))
    args=parser.parse_args()
    rows=[]
    with tempfile.TemporaryDirectory() as work:
        p=Path(work)
        for name,source in [('motion','testsrc2=size=640x360:rate=24'),('color_bars','smptebars=size=640x360:rate=24'),('complex_motion','mandelbrot=size=640x360:rate=24')]:
            clip=p/(name+'.mp4');out=p/(name+'-marked.mp4')
            run(['ffmpeg','-v','error','-y','-f','lavfi','-i',source,'-t','3','-c:v','libx264','-threads','1',str(clip)])
            marker=new_id();key=b'benchmark-only-key-not-production'
            start=time.perf_counter();metrics=embed(clip,out,marker,key);elapsed=time.perf_counter()-start
            variants={}
            for q in (23,28):
                dest=p/f'{name}-crf{q}.mp4'
                run(['ffmpeg','-v','error','-y','-i',str(out),'-c:v','libx264','-threads','1','-crf',str(q),str(dest)])
                r=verify(dest,key);variants[f'h264_crf_{q}']={'frames_sampled':r['frames_sampled'],'matching_frames':r['matches'].get(marker,0),'authenticated_aggregate':r['aggregate_match']==marker}
            marked=verify(out,key);plain=verify(clip,key)
            row={'source':name,'duration_seconds':3,'embedding_seconds':round(elapsed,3),'processing_fps':round(metrics['frames_processed']/elapsed,2),
                 'luma_psnr_db_before_encoding':metrics['embedding_luma_psnr_db'],'decoded_output_psnr_db':psnr(clip,out),
                 'direct_sampled':marked['frames_sampled'],'direct_matching':marked['matches'].get(marker,0),
                 'plain_matches':len(plain['matches']),'compression':variants}
            rows.append(row);print(json.dumps(row),flush=True)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps({'scope':'three synthetic clips; not a validated accuracy or imperceptibility study','results':rows},indent=2)+'\n')
if __name__=='__main__':main()
